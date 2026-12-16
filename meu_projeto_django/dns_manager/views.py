from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import redirect, render

from core.views import get_user_role

from .bind_service import (
    ALLOWED_TYPES,
    BACKUP_DIR,
    ZONES,
    get_dns_port_status,
    get_named_status,
    get_recent_dns_logs,
    make_backup,
    parse_zone_file,
    restore_backup,
    run_dns_query,
    save_records,
    validate_record,
)


@login_required(login_url="/admin/login/")
def dns_console(request):
    if get_user_role(request.user) not in ["admin", "operador"]:
        messages.warning(
            request,
            "Acesso restrito: apenas Administrador e Operador podem acessar a gestão de DNS.",
        )
        return redirect("dashboard")

    selected_zone = request.POST.get("zone") or request.GET.get("zone") or "forward"
    if selected_zone not in ZONES:
        selected_zone = "forward"

    zone_info = ZONES[selected_zone]
    zone_path = zone_info["path"]
    raw_content = zone_path.read_text(encoding="utf-8")
    parsed = parse_zone_file(raw_content)
    records = parsed["records"]

    feedback = None
    edit_idx = None
    default_qname = "site.empresa.test" if selected_zone == "forward" else "10.100.168.192.in-addr.arpa"
    default_qtype = "A" if selected_zone == "forward" else "PTR"
    query_result = None

    if request.method == "POST":
        action = request.POST.get("action")

        if action == "add":
            new_rec = {
                "name": request.POST.get("name", ""),
                "ttl": request.POST.get("ttl", ""),
                "rtype": request.POST.get("rtype", "A"),
                "value": request.POST.get("value", ""),
            }
            valid, err_msg = validate_record(new_rec, records)
            if not valid:
                feedback = {"ok": False, "message": err_msg, "details": ""}
            else:
                records.append(new_rec)
                feedback = save_records(selected_zone, records, action_label=f"Registro {new_rec['rtype']} ({new_rec['name']}) adicionado")

        elif action == "start_edit":
            try:
                idx = int(request.POST.get("index", "-1"))
                if 0 <= idx < len(records):
                    edit_idx = idx
            except ValueError:
                edit_idx = None

        elif action == "save_edit":
            try:
                idx = int(request.POST.get("index", "-1"))
            except ValueError:
                idx = -1

            if 0 <= idx < len(records):
                edited_rec = {
                    "name": request.POST.get("name", ""),
                    "ttl": request.POST.get("ttl", ""),
                    "rtype": request.POST.get("rtype", "A"),
                    "value": request.POST.get("value", ""),
                }
                valid, err_msg = validate_record(edited_rec, records, edit_index=idx)
                if not valid:
                    feedback = {"ok": False, "message": err_msg, "details": ""}
                    edit_idx = idx
                else:
                    records[idx] = edited_rec
                    feedback = save_records(
                        selected_zone,
                        records,
                        action_label=f"Registro #{idx + 1} ({edited_rec['name']}) alterado",
                    )

        elif action == "delete":
            try:
                idx = int(request.POST.get("index", "-1"))
            except ValueError:
                idx = -1

            if 0 <= idx < len(records):
                removed = records.pop(idx)
                feedback = save_records(
                    selected_zone,
                    records,
                    action_label=f"Registro {removed['rtype']} ({removed['name']}) removido",
                )

        elif action == "backup":
            bak = make_backup(selected_zone)
            feedback = {
                "ok": True,
                "message": f"Backup manual criado: {bak.name}",
                "details": str(bak),
            }

        elif action == "restore":
            backup_name = request.POST.get("backup_name", "")
            feedback = restore_backup(selected_zone, backup_name)

        elif action == "query":
            default_qname = request.POST.get("qname", default_qname)
            default_qtype = request.POST.get("qtype", default_qtype)
            query_result = run_dns_query(default_qname, default_qtype)

        # Recarrega dados frescos após qualquer mutação
        raw_content = zone_path.read_text(encoding="utf-8")
        parsed = parse_zone_file(raw_content)
        records = parsed["records"]

    if query_result is None:
        query_result = run_dns_query(default_qname, default_qtype)

    backups = sorted(BACKUP_DIR.glob("*"), key=lambda p: p.stat().st_mtime, reverse=True)[:12] if BACKUP_DIR.exists() else []
    named_status = get_named_status()
    port_status = get_dns_port_status()
    recent_logs = get_recent_dns_logs(15)

    return render(
        request,
        "dns_manager/console.html",
        {
            "zones": ZONES,
            "selected_zone": selected_zone,
            "zone_name": zone_info["name"],
            "zone_file": str(zone_path),
            "serial": parsed["serial"],
            "records": records,
            "edit_idx": edit_idx,
            "record_types": sorted(ALLOWED_TYPES),
            "feedback": feedback,
            "backups": [b.name for b in backups],
            "named_status": named_status,
            "port_status": port_status,
            "query_result": query_result,
            "recent_logs": recent_logs,
            "raw_content": raw_content,
        },
    )