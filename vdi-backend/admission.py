import os
import re
import sqlite3
from pathlib import Path

DEFAULT_DB_PATH = str(Path(__file__).resolve().parent / "vdi_lab.db")

POOL_LIMITS = {
    "max_instances": 2,
    "max_vcpus": 2,
    "max_memory_mb": 6144,
}

PROFILES = {
    "1vcpu-2gb": {"vcpus": 1, "memory_mb": 2048},
    "2vcpu-4gb": {"vcpus": 2, "memory_mb": 4096},
}

ACTIVE_STATUSES = ("reserved", "queued", "provisioning", "starting", "ready", "stopped")


def get_db_path() -> str:
    return os.environ.get("VDI_DB_PATH", DEFAULT_DB_PATH)


def build_vm_name(operation_id: str) -> str:
    clean = re.sub(r"[^a-zA-Z0-9_-]", "", operation_id.strip())[:16].strip("-_")
    if not clean:
        clean = "inst01"
    return f"vdi-pool-{clean}"


def ensure_schema(conn: sqlite3.Connection) -> None:
    conn.execute("""
        CREATE TABLE IF NOT EXISTS reservations (
            operation_id TEXT PRIMARY KEY,
            owner TEXT NOT NULL,
            image_version TEXT NOT NULL,
            profile TEXT NOT NULL,
            vcpus INTEGER NOT NULL,
            memory_mb INTEGER NOT NULL,
            status TEXT NOT NULL,
            vm_name TEXT,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS instances (
            vm_name TEXT PRIMARY KEY,
            operation_id TEXT NOT NULL UNIQUE,
            owner TEXT NOT NULL,
            image_version TEXT NOT NULL,
            profile TEXT NOT NULL,
            vcpus INTEGER NOT NULL,
            memory_mb INTEGER NOT NULL,
            vm_uuid TEXT,
            ip_address TEXT,
            state TEXT NOT NULL,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS audit_log (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            operation_id TEXT,
            vm_name TEXT,
            actor TEXT,
            action TEXT,
            detail TEXT,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )
    """)


def log_audit(
    conn: sqlite3.Connection,
    operation_id: str | None,
    vm_name: str | None,
    actor: str,
    action: str,
    detail: str,
) -> None:
    conn.execute(
        """
        INSERT INTO audit_log (operation_id, vm_name, actor, action, detail)
        VALUES (?, ?, ?, ?, ?)
        """,
        (operation_id, vm_name, actor, action, detail),
    )


def admit_request(operation_id: str, owner: str, image_version: str, profile: str) -> dict:
    op_id = (operation_id or "").strip()
    user = (owner or "").strip()
    img = (image_version or "").strip()
    prof = (profile or "").strip()

    if not op_id or not user or not img:
        raise ValueError("operation_id, owner e image_version sao obrigatorios.")
    if prof not in PROFILES:
        raise ValueError(f"Perfil invalido: '{prof}'. Perfis validos: {list(PROFILES.keys())}")

    spec = PROFILES[prof]
    req_vcpus = int(spec["vcpus"])
    req_mem = int(spec["memory_mb"])
    if req_vcpus <= 0 or req_mem <= 0:
        raise ValueError("vcpus e memory_mb devem ser maiores que zero.")

    vm_name = build_vm_name(op_id)

    conn = sqlite3.connect(get_db_path(), timeout=10)
    conn.row_factory = sqlite3.Row
    cur = conn.cursor()

    try:
        ensure_schema(conn)
        cur.execute("BEGIN IMMEDIATE")

        # 1. Idempotencia por operation_id
        cur.execute("SELECT * FROM reservations WHERE operation_id = ?", (op_id,))
        existing = cur.fetchone()
        if existing:
            log_audit(
                conn,
                op_id,
                existing["vm_name"],
                user,
                "idempotent_replay",
                f"Requisicao repetida reaproveitada com status '{existing['status']}'.",
            )
            conn.commit()
            return {
                "idempotent_replay": True,
                "accepted": existing["status"] != "rejected",
                "reservation": dict(existing),
            }

        # 2. Verifica cota do proprietario (se tabela user_quotas existir)
        has_quotas = cur.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='user_quotas'"
        ).fetchone()

        if has_quotas:
            cur.execute("SELECT * FROM user_quotas WHERE owner = ?", (user,))
            quota = cur.fetchone()
            if not quota:
                cur.execute(
                    """
                    INSERT INTO reservations
                        (operation_id, owner, image_version, profile, vcpus, memory_mb, status, vm_name)
                    VALUES (?, ?, ?, ?, ?, ?, 'rejected', NULL)
                    """,
                    (op_id, user, img, prof, req_vcpus, req_mem),
                )
                log_audit(
                    conn,
                    op_id,
                    None,
                    user,
                    "admission_rejected",
                    "Usuario sem cota cadastrada em user_quotas.",
                )
                conn.commit()
                return {"idempotent_replay": False, "accepted": False, "reason": "usuario_sem_cota"}

            max_inst_user = int(quota["max_instances"])
            max_vcpu_user = int(quota["max_vcpus"])
            max_mem_user = int(quota["max_memory_mb"])
        else:
            max_inst_user = int(POOL_LIMITS["max_instances"])
            max_vcpu_user = int(POOL_LIMITS["max_vcpus"])
            max_mem_user = int(POOL_LIMITS["max_memory_mb"])

        placeholders = ",".join("?" for _ in ACTIVE_STATUSES)

        cur.execute(
            f"""
            SELECT
                COUNT(*) AS cnt,
                COALESCE(SUM(vcpus), 0) AS vcpus,
                COALESCE(SUM(memory_mb), 0) AS mem
            FROM reservations
            WHERE owner = ? AND status IN ({placeholders})
            """,
            (user, *ACTIVE_STATUSES),
        )
        user_used = cur.fetchone()

        if (
            int(user_used["cnt"]) + 1 > max_inst_user
            or int(user_used["vcpus"]) + req_vcpus > max_vcpu_user
            or int(user_used["mem"]) + req_mem > max_mem_user
        ):
            cur.execute(
                """
                INSERT INTO reservations
                    (operation_id, owner, image_version, profile, vcpus, memory_mb, status, vm_name)
                VALUES (?, ?, ?, ?, ?, ?, 'rejected', NULL)
                """,
                (op_id, user, img, prof, req_vcpus, req_mem),
            )
            log_audit(
                conn,
                op_id,
                None,
                user,
                "quota_exceeded",
                f"Cota excedida para '{user}' no perfil '{prof}'.",
            )
            conn.commit()
            return {"idempotent_replay": False, "accepted": False, "reason": "cota_excedida"}

        # 3. Capacidade global do pool
        cur.execute(
            f"""
            SELECT
                COUNT(*) AS cnt,
                COALESCE(SUM(vcpus), 0) AS vcpus,
                COALESCE(SUM(memory_mb), 0) AS mem
            FROM reservations
            WHERE status IN ({placeholders})
            """,
            ACTIVE_STATUSES,
        )
        pool_used = cur.fetchone()

        if (
            int(pool_used["cnt"]) + 1 > int(POOL_LIMITS["max_instances"])
            or int(pool_used["vcpus"]) + req_vcpus > int(POOL_LIMITS["max_vcpus"])
            or int(pool_used["mem"]) + req_mem > int(POOL_LIMITS["max_memory_mb"])
        ):
            cur.execute(
                """
                INSERT INTO reservations
                    (operation_id, owner, image_version, profile, vcpus, memory_mb, status, vm_name)
                VALUES (?, ?, ?, ?, ?, ?, 'rejected', NULL)
                """,
                (op_id, user, img, prof, req_vcpus, req_mem),
            )
            log_audit(
                conn,
                op_id,
                None,
                user,
                "capacity_exceeded",
                f"Capacidade global insuficiente para perfil '{prof}'.",
            )
            conn.commit()
            return {"idempotent_replay": False, "accepted": False, "reason": "capacidade_insuficiente"}

        # 4. Reserva confirmada
        cur.execute(
            """
            INSERT INTO reservations
                (operation_id, owner, image_version, profile, vcpus, memory_mb, status, vm_name)
            VALUES (?, ?, ?, ?, ?, ?, 'reserved', ?)
            """,
            (op_id, user, img, prof, req_vcpus, req_mem, vm_name),
        )
        log_audit(
            conn,
            op_id,
            vm_name,
            user,
            "reservation_confirmed",
            f"Reserva confirmada ({prof}, {req_vcpus} vCPU, {req_mem} MB).",
        )
        conn.commit()

        cur.execute("SELECT * FROM reservations WHERE operation_id = ?", (op_id,))
        row = dict(cur.fetchone())
        return {"idempotent_replay": False, "accepted": True, "reservation": row}

    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


if __name__ == "__main__":
    print("1a chamada:", admit_request("op-0001-aaaa", "aluno1", "base-vdi-pronta", "1vcpu-2gb"))
    print("Repeticao (idempotente):", admit_request("op-0001-aaaa", "aluno1", "base-vdi-pronta", "1vcpu-2gb"))
    print("2a chamada mesmo aluno (cota):", admit_request("op-0002-bbbb", "aluno1", "base-vdi-pronta", "1vcpu-2gb"))