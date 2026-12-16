from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.shortcuts import redirect, render

from .kea_service import (
    create_backup,
    delete_reservation,
    get_service_status,
    get_subnet_summary,
    list_backups,
    read_config_json,
    read_leases,
    read_recent_logs,
    restore_backup,
    save_reservation,
)


def _has_dhcp_access(user) -> bool:
    if not user or not user.is_authenticated:
        return False
    if user.username == "leitor1":
        return False
    if user.is_superuser or user.username in {"admin", "pedro2admin", "operador1"}:
        return True
    role = getattr(user, "role", None) or getattr(getattr(user, "profile", None), "role", None)
    if role in {"admin", "operador"}:
        return True
    return user.groups.filter(name__in=["admin", "operador"]).exists()


@login_required
def dhcp_console(request):
    if not _has_dhcp_access(request.user):
        raise PermissionDenied("Acesso negado: o módulo DHCP é restrito a administradores e operadores.")

    edit_index = None
    edit_reservation = None

    if request.method == "POST":
        action = request.POST.get("action", "")
        try:
            if action == "save_reservation":
                idx_raw = request.POST.get("editing_index", "").strip()
                idx = int(idx_raw) if idx_raw != "" else None
                ok, msg = save_reservation(
                    hw_address=request.POST.get("hw_address", ""),
                    ip_address=request.POST.get("ip_address", ""),
                    hostname=request.POST.get("hostname", ""),
                    editing_index=idx,
                )
                messages.success(request, msg) if ok else messages.error(request, msg)
                return redirect("dhcp_manager:dhcp_console")

            elif action == "start_edit":
                idx = int(request.POST.get("index", "-1"))
                summary = get_subnet_summary()
                reservations = summary["reservations"]
                if 0 <= idx < len(reservations):
                    edit_index = idx
                    edit_reservation = reservations[idx]
                else:
                    messages.error(request, "Reserva inválida para edição.")

            elif action == "delete_reservation":
                idx = int(request.POST.get("index", "-1"))
                ok, msg = delete_reservation(idx)
                messages.success(request, msg) if ok else messages.error(request, msg)
                return redirect("dhcp_manager:dhcp_console")

            elif action == "backup_now":
                fname = create_backup("manual")
                messages.success(request, f"Backup criado: {fname}")
                return redirect("dhcp_manager:dhcp_console")

            elif action == "restore_backup":
                fname = request.POST.get("backup_filename", "")
                ok, msg = restore_backup(fname)
                messages.success(request, msg) if ok else messages.error(request, msg)
                return redirect("dhcp_manager:dhcp_console")

        except Exception as exc:
            messages.error(request, str(exc))

    config_raw = ""
    summary = {
        "interfaces": ["enp0s8"],
        "subnet": "192.168.100.0/24",
        "pools": ["192.168.100.100 - 192.168.100.150"],
        "dns_servers": "192.168.100.10",
        "domain_name": "empresa.test",
        "gateway": "Não configurado (sem gateway)",
        "valid_lifetime": 3600,
        "reservations": [],
    }
    try:
        cfg_obj = read_config_json()
        summary = get_subnet_summary(cfg_obj)
        import json as _json
        config_raw = _json.dumps(cfg_obj, indent=2)
    except Exception as exc:
        messages.error(request, f"Erro ao carregar configuração do Kea: {exc}")

    context = {
        "service_status": get_service_status(),
        "summary": summary,
        "leases": read_leases(),
        "logs": read_recent_logs(40),
        "backups": list_backups(),
        "config_raw": config_raw,
        "edit_index": edit_index,
        "edit_reservation": edit_reservation,
    }
    return render(request, "dhcp_manager/index.html", context)