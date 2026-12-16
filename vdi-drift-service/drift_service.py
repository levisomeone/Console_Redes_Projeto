import json
import sqlite3
from pathlib import Path
from drift_core import (
    BASE_DIR,
    DB_PATH,
    EVIDENCE_DIR,
    build_evidence_bundle,
    check_drift,
    create_baseline,
    ensure_db,
    verify_evidence_bundle,
)


def _safe_evidence_path(bundle_name: str) -> Path:
    clean_name = Path((bundle_name or "").strip()).name
    if not clean_name or clean_name != (bundle_name or "").strip():
        raise ValueError("Nome de pacote invalido.")
    target = (EVIDENCE_DIR / clean_name).resolve()
    if target.parent != EVIDENCE_DIR.resolve():
        raise PermissionError("Acesso fora do diretorio de evidencias bloqueado.")
    return target


def status_summary(limit_events: int = 10) -> dict:
    EVIDENCE_DIR.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH, timeout=10)
    conn.row_factory = sqlite3.Row

    try:
        ensure_db(conn)
        baseline_items = [
            dict(r) for r in conn.execute("SELECT * FROM baseline_items ORDER BY target_name").fetchall()
        ]
        recent_events = [
            dict(r)
            for r in conn.execute(
                "SELECT * FROM drift_events ORDER BY id DESC LIMIT ?", (int(limit_events),)
            ).fetchall()
        ]
    finally:
        conn.close()

    bundles = sorted(
        [
            {
                "name": p.name,
                "size_bytes": p.stat().st_size,
            }
            for p in EVIDENCE_DIR.glob("*.tar.gz")
            if p.is_file()
        ],
        key=lambda x: x["name"],
        reverse=True,
    )

    return {
        "base_dir": str(BASE_DIR),
        "baseline_count": len(baseline_items),
        "baseline_items": baseline_items,
        "recent_events": recent_events,
        "bundles": bundles[:10],
    }


def run_baseline(actor: str = "web-console") -> dict:
    items = create_baseline(actor=actor)
    return {"ok": True, "action": "baseline", "actor": actor, "items": items}


def run_check(actor: str = "web-console") -> dict:
    results = check_drift(actor=actor)
    has_drift = any(r["status"] != "ok" for r in results)
    return {
        "ok": True,
        "action": "check_drift",
        "actor": actor,
        "has_drift": has_drift,
        "results": results,
    }


def run_bundle(actor: str = "web-console") -> dict:
    bundle = build_evidence_bundle(actor=actor)
    return {"ok": True, "action": "build_bundle", "actor": actor, "bundle": bundle}


def run_verify_bundle(bundle_name: str) -> dict:
    path = _safe_evidence_path(bundle_name)
    report = verify_evidence_bundle(str(path))
    return {"ok": True, "action": "verify_bundle", "report": report}


if __name__ == "__main__":
    summary = status_summary(limit_events=5)
    latest_bundle = summary["bundles"][0]["name"] if summary["bundles"] else None
    print("Resumo:", json.dumps(summary, indent=2, ensure_ascii=False))
    if latest_bundle:
        print("Verificacao do pacote mais recente:")
        print(json.dumps(run_verify_bundle(latest_bundle), indent=2, ensure_ascii=False))
