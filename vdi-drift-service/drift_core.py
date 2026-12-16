import hashlib
import json
import sqlite3
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
DB_PATH = BASE_DIR / "drift.db"
TARGETS_DIR = BASE_DIR / "targets"
EVIDENCE_DIR = BASE_DIR / "evidence"

ALLOWED_TARGETS = {
    "lab_config": TARGETS_DIR / "lab_config.conf",
    "security_policy": TARGETS_DIR / "security_policy.conf",
}


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def ensure_db(conn: sqlite3.Connection) -> None:
    conn.execute("""
        CREATE TABLE IF NOT EXISTS baseline_items (
            target_name TEXT PRIMARY KEY,
            target_path TEXT NOT NULL,
            sha256 TEXT NOT NULL,
            size_bytes INTEGER NOT NULL,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS drift_events (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            target_name TEXT NOT NULL,
            status TEXT NOT NULL,
            expected_hash TEXT,
            actual_hash TEXT,
            detail TEXT NOT NULL,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )
    """)


def create_baseline(actor: str = "system") -> list[dict]:
    EVIDENCE_DIR.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH, timeout=10)
    conn.row_factory = sqlite3.Row
    cur = conn.cursor()
    saved = []

    try:
        ensure_db(conn)
        cur.execute("BEGIN IMMEDIATE")

        for name, path in ALLOWED_TARGETS.items():
            resolved = path.resolve()
            if not resolved.exists() or not resolved.is_file():
                raise FileNotFoundError(f"Alvo de baseline ausente: {name} ({resolved})")

            raw = resolved.read_bytes()
            digest = sha256_bytes(raw)
            size = len(raw)

            cur.execute(
                """
                INSERT INTO baseline_items (target_name, target_path, sha256, size_bytes)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(target_name) DO UPDATE SET
                    target_path = excluded.target_path,
                    sha256 = excluded.sha256,
                    size_bytes = excluded.size_bytes,
                    updated_at = CURRENT_TIMESTAMP
                """,
                (name, str(resolved), digest, size),
            )
            cur.execute(
                """
                INSERT INTO drift_events (target_name, status, expected_hash, actual_hash, detail)
                VALUES (?, 'baseline_recorded', ?, ?, ?)
                """,
                (name, digest, digest, f"Baseline registrada por {actor} ({size} bytes)."),
            )
            saved.append({"target": name, "sha256": digest[:12] + "...", "size_bytes": size})

        conn.commit()
        return saved
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


if __name__ == "__main__":
    result = create_baseline(actor="pedro")
    print(json.dumps({"baseline_created": result}, indent=2, ensure_ascii=False))


def check_drift(actor: str = "system") -> list[dict]:
    conn = sqlite3.connect(DB_PATH, timeout=10)
    conn.row_factory = sqlite3.Row
    cur = conn.cursor()
    results = []

    try:
        ensure_db(conn)
        cur.execute("BEGIN IMMEDIATE")

        rows = cur.execute("SELECT * FROM baseline_items ORDER BY target_name").fetchall()
        for row in rows:
            name = row["target_name"]
            path = Path(row["target_path"]).resolve()
            expected_hash = row["sha256"]

            if not path.exists() or not path.is_file():
                status = "missing"
                actual_hash = None
                detail = f"Alvo ausente ({path}) durante checagem por {actor}."
            else:
                actual_hash = sha256_bytes(path.read_bytes())
                if actual_hash == expected_hash:
                    status = "ok"
                    detail = f"Integro (checagem por {actor})."
                else:
                    status = "drift_detected"
                    detail = f"Desvio detectado por {actor}: hash atual difere da baseline."

            cur.execute(
                """
                INSERT INTO drift_events (target_name, status, expected_hash, actual_hash, detail)
                VALUES (?, ?, ?, ?, ?)
                """,
                (name, status, expected_hash, actual_hash, detail),
            )
            results.append(
                {
                    "target": name,
                    "status": status,
                    "expected": expected_hash[:12] + "...",
                    "actual": (actual_hash[:12] + "...") if actual_hash else None,
                }
            )

        conn.commit()
        return results
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()

import shutil
import tarfile
import tempfile
from datetime import datetime, timezone


def build_evidence_bundle(actor: str = "system") -> dict:
    EVIDENCE_DIR.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH, timeout=10)
    conn.row_factory = sqlite3.Row

    try:
        ensure_db(conn)
        baseline_rows = [dict(r) for r in conn.execute("SELECT * FROM baseline_items ORDER BY target_name").fetchall()]
        event_rows = [
            dict(r)
            for r in conn.execute("SELECT * FROM drift_events ORDER BY id DESC LIMIT 30").fetchall()
        ]
    finally:
        conn.close()

    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    bundle_name = f"evidence_{stamp}.tar.gz"
    bundle_path = EVIDENCE_DIR / bundle_name

    with tempfile.TemporaryDirectory() as tmp:
        stage = Path(tmp) / f"evidence_{stamp}"
        targets_stage = stage / "targets"
        targets_stage.mkdir(parents=True, exist_ok=True)

        file_hashes: dict[str, str] = {}

        for item in baseline_rows:
            src = Path(item["target_path"]).resolve()
            if src.exists() and src.is_file():
                rel_name = f"targets/{src.name}"
                dst = targets_stage / src.name
                data = src.read_bytes()
                dst.write_bytes(data)
                file_hashes[rel_name] = sha256_bytes(data)

        events_payload = {
            "generated_at_utc": datetime.now(timezone.utc).isoformat(),
            "actor": actor,
            "baseline_items": baseline_rows,
            "recent_events": event_rows,
        }
        events_bytes = json.dumps(events_payload, indent=2, ensure_ascii=False).encode("utf-8")
        (stage / "drift_report.json").write_bytes(events_bytes)
        file_hashes["drift_report.json"] = sha256_bytes(events_bytes)

        manifest = {
            "generated_at_utc": datetime.now(timezone.utc).isoformat(),
            "actor": actor,
            "files": file_hashes,
        }
        (stage / "manifest.json").write_bytes(
            json.dumps(manifest, indent=2, ensure_ascii=False).encode("utf-8")
        )

        with tarfile.open(bundle_path, "w:gz") as tar:
            tar.add(stage, arcname=stage.name)

    archive_sha256 = sha256_bytes(bundle_path.read_bytes())

    conn = sqlite3.connect(DB_PATH, timeout=10)
    try:
        ensure_db(conn)
        conn.execute("BEGIN IMMEDIATE")
        conn.execute(
            """
            INSERT INTO drift_events (target_name, status, expected_hash, actual_hash, detail)
            VALUES ('evidence_bundle', 'packaged', ?, ?, ?)
            """,
            (
                archive_sha256,
                archive_sha256,
                f"Pacote {bundle_name} gerado por {actor} ({len(file_hashes)} artefatos).",
            ),
        )
        conn.commit()
    finally:
        conn.close()

    return {
        "bundle_name": bundle_name,
        "bundle_path": str(bundle_path),
        "archive_sha256": archive_sha256,
        "artifacts_count": len(file_hashes),
    }


def verify_evidence_bundle(archive_path: str) -> dict:
    path = Path(archive_path).resolve()
    if not path.exists() or not path.is_file():
        return {"valid": False, "reason": "arquivo_nao_encontrado", "mismatches": []}

    with tempfile.TemporaryDirectory() as tmp:
        tmp_dir = Path(tmp)
        try:
            with tarfile.open(path, "r:gz") as tar:
                tar.extractall(path=tmp_dir, filter="data")
        except Exception as exc:
            return {"valid": False, "reason": f"falha_extracao: {exc}", "mismatches": []}

        manifests = list(tmp_dir.rglob("manifest.json"))
        if not manifests:
            return {"valid": False, "reason": "manifest_ausente", "mismatches": []}

        root = manifests[0].parent
        manifest = json.loads(manifests[0].read_text(encoding="utf-8"))
        expected_files: dict[str, str] = manifest.get("files", {})
        mismatches = []

        for rel_path, expected_hash in expected_files.items():
            target_file = root / rel_path
            if not target_file.exists() or not target_file.is_file():
                mismatches.append({"file": rel_path, "reason": "ausente"})
                continue
            actual_hash = sha256_bytes(target_file.read_bytes())
            if actual_hash != expected_hash:
                mismatches.append(
                    {
                        "file": rel_path,
                        "reason": "hash_divergente",
                        "expected": expected_hash[:12] + "...",
                        "actual": actual_hash[:12] + "...",
                    }
                )

        return {
            "valid": len(mismatches) == 0,
            "bundle_name": path.name,
            "checked_files": len(expected_files),
            "mismatches": mismatches,
        }
