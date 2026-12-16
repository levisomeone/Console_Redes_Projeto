import ipaddress
import re
import sqlite3
from admission import build_vm_name, ensure_schema, get_db_path, log_audit

UUID_RE = re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")


class PermissionDeniedError(PermissionError):
    pass


def _validate_uuid(vm_uuid: str) -> str:
    val = (vm_uuid or "").strip()
    if not UUID_RE.match(val):
        raise ValueError(f"vm_uuid invalido: '{vm_uuid}'.")
    return val


def _validate_ip(ip_address: str | None) -> str | None:
    if ip_address is None:
        return None
    val = ip_address.strip()
    if not val:
        return None
    ipaddress.ip_address(val)
    return val


def authorize_owner(
    conn: sqlite3.Connection,
    vm_name: str,
    actor: str,
    action: str = "operate",
    is_admin: bool = False,
) -> dict:
    req_actor = (actor or "").strip()
    if not req_actor:
        raise ValueError("actor e obrigatorio para autorizacao.")

    cur = conn.cursor()
    cur.execute("SELECT * FROM instances WHERE vm_name = ?", (vm_name,))
    inst = cur.fetchone()
    if not inst:
        raise ValueError(f"Instancia '{vm_name}' nao encontrada.")

    if inst["owner"] != req_actor and not is_admin:
        log_audit(
            conn,
            inst["operation_id"],
            vm_name,
            req_actor,
            "auth_denied",
            f"Ator '{req_actor}' tentou '{action}' em instancia de '{inst['owner']}'.",
        )
        conn.commit()
        raise PermissionDeniedError(
            f"Acesso negado: '{req_actor}' nao e o proprietario de '{vm_name}' (dono: '{inst['owner']}')."
        )

    return dict(inst)


def prepare_provisioning(operation_id: str, actor: str | None = None) -> dict:
    op_id = (operation_id or "").strip()
    if not op_id:
        raise ValueError("operation_id e obrigatorio.")

    conn = sqlite3.connect(get_db_path(), timeout=10)
    conn.row_factory = sqlite3.Row
    cur = conn.cursor()

    try:
        ensure_schema(conn)
        cur.execute("BEGIN IMMEDIATE")

        cur.execute("SELECT * FROM reservations WHERE operation_id = ?", (op_id,))
        res = cur.fetchone()
        if not res:
            raise ValueError(f"Reserva '{op_id}' nao encontrada.")

        effective_actor = (actor or res["owner"]).strip()
        if res["owner"] != effective_actor:
            log_audit(
                conn,
                op_id,
                res["vm_name"],
                effective_actor,
                "auth_denied",
                f"Ator '{effective_actor}' tentou provisionar reserva de '{res['owner']}'.",
            )
            conn.commit()
            raise PermissionDeniedError(f"'{effective_actor}' nao tem permissao sobre a reserva '{op_id}'.")

        if res["status"] not in ("reserved", "queued"):
            raise RuntimeError(
                f"Reserva '{op_id}' em estado invalido para provisionar: '{res['status']}'."
            )

        vm_name = res["vm_name"] or build_vm_name(op_id)

        cur.execute(
            "UPDATE reservations SET status = 'provisioning', vm_name = ? WHERE operation_id = ?",
            (vm_name, op_id),
        )
        cur.execute(
            """
            INSERT INTO instances
                (vm_name, operation_id, owner, image_version, profile, vcpus, memory_mb, state)
            VALUES (?, ?, ?, ?, ?, ?, ?, 'provisioning')
            ON CONFLICT(vm_name) DO UPDATE SET
                operation_id = excluded.operation_id,
                owner = excluded.owner,
                image_version = excluded.image_version,
                profile = excluded.profile,
                vcpus = excluded.vcpus,
                memory_mb = excluded.memory_mb,
                state = 'provisioning',
                updated_at = CURRENT_TIMESTAMP
            """,
            (
                vm_name,
                op_id,
                res["owner"],
                res["image_version"],
                res["profile"],
                res["vcpus"],
                res["memory_mb"],
            ),
        )
        log_audit(
            conn,
            op_id,
            vm_name,
            effective_actor,
            "provisioning_started",
            f"Provisionamento preparado para '{vm_name}'.",
        )
        conn.commit()

        cur.execute("SELECT * FROM instances WHERE vm_name = ?", (vm_name,))
        return dict(cur.fetchone())
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def record_vm_started(vm_name: str, vm_uuid: str, ip_address: str | None = None, actor: str | None = None) -> dict:
    name = (vm_name or "").strip()
    valid_uuid = _validate_uuid(vm_uuid)
    valid_ip = _validate_ip(ip_address)

    conn = sqlite3.connect(get_db_path(), timeout=10)
    conn.row_factory = sqlite3.Row
    cur = conn.cursor()

    try:
        ensure_schema(conn)
        cur.execute("BEGIN IMMEDIATE")

        inst = cur.execute("SELECT * FROM instances WHERE vm_name = ?", (name,)).fetchone()
        if not inst:
            raise ValueError(f"Instancia '{name}' nao encontrada.")

        effective_actor = (actor or inst["owner"]).strip()
        if inst["owner"] != effective_actor:
            log_audit(
                conn,
                inst["operation_id"],
                name,
                effective_actor,
                "auth_denied",
                f"Ator '{effective_actor}' tentou atualizar arranque de '{name}'.",
            )
            conn.commit()
            raise PermissionDeniedError(f"'{effective_actor}' nao e proprietario de '{name}'.")

        cur.execute(
            """
            UPDATE instances
            SET vm_uuid = ?, ip_address = COALESCE(?, ip_address), state = 'starting', updated_at = CURRENT_TIMESTAMP
            WHERE vm_name = ?
            """,
            (valid_uuid, valid_ip, name),
        )
        cur.execute(
            """
            UPDATE reservations
            SET status = 'starting'
            WHERE operation_id = ?
            """,
            (inst["operation_id"],),
        )
        log_audit(
            conn,
            inst["operation_id"],
            name,
            effective_actor,
            "vm_starting",
            f"VM iniciada (uuid={valid_uuid}, ip={valid_ip or inst['ip_address']}).",
        )
        conn.commit()

        cur.execute("SELECT * FROM instances WHERE vm_name = ?", (name,))
        return dict(cur.fetchone())
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def mark_vm_ready(vm_name: str, ip_address: str | None = None, actor: str | None = None) -> dict:
    name = (vm_name or "").strip()
    valid_ip = _validate_ip(ip_address)

    conn = sqlite3.connect(get_db_path(), timeout=10)
    conn.row_factory = sqlite3.Row
    cur = conn.cursor()

    try:
        ensure_schema(conn)
        cur.execute("BEGIN IMMEDIATE")

        inst = cur.execute("SELECT * FROM instances WHERE vm_name = ?", (name,)).fetchone()
        if not inst:
            raise ValueError(f"Instancia '{name}' nao encontrada.")

        effective_actor = (actor or inst["owner"]).strip()
        if inst["owner"] != effective_actor:
            log_audit(
                conn,
                inst["operation_id"],
                name,
                effective_actor,
                "auth_denied",
                f"Ator '{effective_actor}' tentou marcar '{name}' como ready.",
            )
            conn.commit()
            raise PermissionDeniedError(f"'{effective_actor}' nao e proprietario de '{name}'.")

        cur.execute(
            """
            UPDATE instances
            SET ip_address = COALESCE(?, ip_address), state = 'ready', updated_at = CURRENT_TIMESTAMP
            WHERE vm_name = ?
            """,
            (valid_ip, name),
        )
        cur.execute(
            "UPDATE reservations SET status = 'ready' WHERE operation_id = ?",
            (inst["operation_id"],),
        )
        log_audit(
            conn,
            inst["operation_id"],
            name,
            effective_actor,
            "vm_ready",
            f"Instancia pronta para acesso remoto (ip={valid_ip or inst['ip_address']}).",
        )
        conn.commit()

        cur.execute("SELECT * FROM instances WHERE vm_name = ?", (name,))
        return dict(cur.fetchone())
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def mark_provisioning_failed(
    operation_id: str,
    reason: str,
    actor: str = "system",
    release_reservation: bool = True,
) -> dict:
    op_id = (operation_id or "").strip()
    if not op_id:
        raise ValueError("operation_id e obrigatorio.")

    conn = sqlite3.connect(get_db_path(), timeout=10)
    conn.row_factory = sqlite3.Row
    cur = conn.cursor()

    try:
        ensure_schema(conn)
        cur.execute("BEGIN IMMEDIATE")

        res = cur.execute("SELECT * FROM reservations WHERE operation_id = ?", (op_id,)).fetchone()
        if not res:
            raise ValueError(f"Reserva '{op_id}' nao encontrada.")

        vm_name = res["vm_name"] or build_vm_name(op_id)
        new_res_status = "released" if release_reservation else "failed"

        cur.execute(
            "UPDATE reservations SET status = ? WHERE operation_id = ?",
            (new_res_status, op_id),
        )
        cur.execute(
            """
            UPDATE instances
            SET state = 'failed', updated_at = CURRENT_TIMESTAMP
            WHERE operation_id = ? OR vm_name = ?
            """,
            (op_id, vm_name),
        )
        log_audit(
            conn,
            op_id,
            vm_name,
            (actor or "system").strip() or "system",
            "provisioning_failed",
            f"Falha: {reason.strip() or 'erro_nao_especificado'} | reserva={new_res_status}",
        )
        conn.commit()

        return {
            "operation_id": op_id,
            "vm_name": vm_name,
            "reservation_status": new_res_status,
            "instance_state": "failed",
        }
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def mark_instance_deleted(vm_name: str, actor: str, is_admin: bool = False) -> dict:
    name = (vm_name or "").strip()
    conn = sqlite3.connect(get_db_path(), timeout=10)
    conn.row_factory = sqlite3.Row
    cur = conn.cursor()

    try:
        ensure_schema(conn)
        cur.execute("BEGIN IMMEDIATE")

        inst = authorize_owner(conn, name, actor, action="delete", is_admin=is_admin)
        op_id = inst["operation_id"]

        cur.execute(
            "UPDATE instances SET state = 'deleted', updated_at = CURRENT_TIMESTAMP WHERE vm_name = ?",
            (name,),
        )
        cur.execute(
            "UPDATE reservations SET status = 'released' WHERE operation_id = ?",
            (op_id,),
        )
        detail = (
            f"Instancia de '{inst['owner']}' marcada como deleted por administrador '{actor.strip()}'."
            if is_admin and inst["owner"] != actor.strip()
            else "Instancia marcada como deleted e reserva liberada."
        )
        log_audit(
            conn,
            op_id,
            name,
            actor.strip(),
            "instance_deleted",
            detail,
        )
        conn.commit()
        return {"vm_name": name, "operation_id": op_id, "state": "deleted", "reservation_status": "released"}
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def reconcile_state(running_vm_names: set[str], actor: str = "system") -> list[dict]:
    running_set = {n.strip() for n in running_vm_names if n and n.strip()}
    conn = sqlite3.connect(get_db_path(), timeout=10)
    conn.row_factory = sqlite3.Row
    cur = conn.cursor()
    changes = []

    try:
        ensure_schema(conn)
        cur.execute("BEGIN IMMEDIATE")

        rows = cur.execute(
            "SELECT * FROM instances WHERE state IN ('provisioning', 'starting', 'ready', 'stopped')"
        ).fetchall()

        for r in rows:
            vm_name = r["vm_name"]
            is_running = vm_name in running_set

            if r["state"] in ("starting", "ready") and not is_running:
                cur.execute(
                    "UPDATE instances SET state = 'stopped', updated_at = CURRENT_TIMESTAMP WHERE vm_name = ?",
                    (vm_name,),
                )
                cur.execute(
                    "UPDATE reservations SET status = 'stopped' WHERE operation_id = ?",
                    (r["operation_id"],),
                )
                detail = "Reconciliado para 'stopped': VM nao consta em running_vm_names."
                log_audit(conn, r["operation_id"], vm_name, actor, "reconciled", detail)
                changes.append({"vm_name": vm_name, "new_state": "stopped", "detail": detail})

            elif r["state"] == "stopped" and is_running:
                cur.execute(
                    "UPDATE instances SET state = 'ready', updated_at = CURRENT_TIMESTAMP WHERE vm_name = ?",
                    (vm_name,),
                )
                cur.execute(
                    "UPDATE reservations SET status = 'ready' WHERE operation_id = ?",
                    (r["operation_id"],),
                )
                detail = "Reconciliado para 'ready': VM esta ativa em running_vm_names."
                log_audit(conn, r["operation_id"], vm_name, actor, "reconciled", detail)
                changes.append({"vm_name": vm_name, "new_state": "ready", "detail": detail})

        conn.commit()
        return changes
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


if __name__ == "__main__":
    print("Reconciliacao:", reconcile_state({"Debianuse", "Ubuntuuser"}))