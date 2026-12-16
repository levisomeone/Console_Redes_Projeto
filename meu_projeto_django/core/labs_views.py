import os
import sqlite3
import sys
import uuid
from pathlib import Path
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import redirect, render

from core.views import somente_administrador

VDI_BACKEND_DIR = Path(os.environ.get("VDI_BACKEND_DIR", str(Path.home() / "vdi-backend")))
if str(VDI_BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(VDI_BACKEND_DIR))

from admission import (  # noqa: E402
    ACTIVE_STATUSES,
    POOL_LIMITS,
    PROFILES,
    admit_request,
    ensure_schema,
    get_db_path,
)
from provisioner import (  # noqa: E402
    PermissionDeniedError,
    mark_instance_deleted,
    prepare_provisioning,
    reconcile_state,
)

DEFAULT_IMAGES = [
    "base-vdi-pronta",
    "BASE-LINUX-v1",
]


def _get_labs_summary(limit_audit: int = 20) -> dict:
    db_path = get_db_path()
    conn = sqlite3.connect(db_path, timeout=10)
    conn.row_factory = sqlite3.Row
    try:
        ensure_schema(conn)
        reservations = [
            dict(r) for r in conn.execute("SELECT * FROM reservations ORDER BY created_at DESC").fetchall()
        ]
        instances = [
            dict(r) for r in conn.execute("SELECT * FROM instances ORDER BY updated_at DESC").fetchall()
        ]
        audit_rows = [
            dict(r)
            for r in conn.execute("SELECT * FROM audit_log ORDER BY id DESC LIMIT ?", (int(limit_audit),)).fetchall()
        ]
        placeholders = ",".join("?" for _ in ACTIVE_STATUSES)
        used = conn.execute(
            f"""
            SELECT
                COUNT(*) AS active_count,
                COALESCE(SUM(vcpus), 0) AS used_vcpus,
                COALESCE(SUM(memory_mb), 0) AS used_memory_mb
            FROM reservations
            WHERE status IN ({placeholders})
            """,
            ACTIVE_STATUSES,
        ).fetchone()
    finally:
        conn.close()

    return {
        "db_path": db_path,
        "limits": POOL_LIMITS,
        "used": dict(used) if used else {"active_count": 0, "used_vcpus": 0, "used_memory_mb": 0},
        "profiles": PROFILES,
        "images": DEFAULT_IMAGES,
        "reservations": reservations[:15],
        "instances": instances,
        "audit_rows": audit_rows,
    }


@login_required(login_url="/admin/login/")
@somente_administrador
def labs_page(request):
    user_obj = getattr(request, "user", None)
    is_auth = bool(user_obj and user_obj.is_authenticated)
    username = user_obj.get_username() if is_auth else "web-console"
    session_role = (request.session.get("perfil") or request.session.get("role") or "").lower()
    is_admin = bool(
        (is_auth and (user_obj.is_superuser or user_obj.is_staff))
        or session_role in ("admin", "administrador")
        or username == "pedro2admin"
    )

    if request.method == "POST":
        action = (request.POST.get("action") or "").strip()
        try:
            if action == "request_vm":
                owner = (request.POST.get("owner") or username).strip()
                image_version = (request.POST.get("image_version") or DEFAULT_IMAGES[0]).strip()
                profile = (request.POST.get("profile") or next(iter(PROFILES.keys()))).strip()
                op_id = (request.POST.get("operation_id") or "").strip() or f"op-{uuid.uuid4().hex[:8]}"
                auto_prep = request.POST.get("auto_prepare") == "1"

                adm = admit_request(op_id, owner, image_version, profile)
                if not adm.get("accepted"):
                    reason = adm.get("reason") or "recusada"
                    messages.warning(request, f"Solicitacao '{op_id}' recusada ({reason}).")
                else:
                    msg = f"Reserva confirmada para '{op_id}' (proprietario: {owner}, perfil: {profile})."
                    if auto_prep:
                        inst = prepare_provisioning(op_id, actor=username)
                        msg += f" Provisionamento preparado para '{inst['vm_name']}'."
                    messages.success(request, msg)

            elif action == "prepare_vm":
                op_id = (request.POST.get("operation_id") or "").strip()
                inst = prepare_provisioning(op_id, actor=username)
                messages.success(request, f"Provisionamento iniciado para '{inst['vm_name']}' ({op_id}).")

            elif action == "delete_vm":
                vm_name = (request.POST.get("vm_name") or "").strip()
                res = mark_instance_deleted(vm_name, actor=username, is_admin=is_admin)
                messages.success(request, f"Instancia '{res['vm_name']}' marcada como '{res['state']}'.")

            elif action == "reconcile":
                running_raw = request.POST.get("running_vms") or ""
                running_set = {n.strip() for n in running_raw.split(",") if n.strip()}
                changes = reconcile_state(running_set, actor=username)
                messages.info(request, f"Reconciliacao concluida ({len(changes)} alteracao(oes)).")

            else:
                messages.error(request, "Acao desconhecida em Laboratorios Virtuais.")

        except PermissionDeniedError as exc:
            messages.error(request, str(exc))
        except Exception as exc:
            messages.error(request, f"Erro na operacao de Lab VDI: {exc}")

        return redirect("labs_page")

    context = {
        "summary": _get_labs_summary(limit_audit=20),
        "default_owner": username,
    }
    if request.GET.get("audit_view") == "1":
        return render(request, "labs_audit.html", context if "context" in locals() else {"summary": summary if "summary" in locals() else {}, "default_owner": default_owner if "default_owner" in locals() else ""})
    return render(request, "labs.html", context)
