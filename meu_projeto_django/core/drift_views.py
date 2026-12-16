import os
import tarfile

def _inspect_tar_gz(bundle_name: str, base_dirs: list[str]):
    safe_name = os.path.basename(bundle_name or "")
    if not safe_name or safe_name != bundle_name or not safe_name.endswith(".tar.gz"):
        return None, "Nome de pacote inválido."
    for bdir in base_dirs:
        if not bdir:
            continue
        candidate = os.path.join(bdir, safe_name)
        if os.path.isfile(candidate):
            entries = []
            with tarfile.open(candidate, "r:gz") as tar:
                for member in tar.getmembers():
                    content = None
                    if member.isfile() and member.size <= 300_000:
                        fobj = tar.extractfile(member)
                        if fobj:
                            raw = fobj.read()
                            try:
                                content = raw.decode("utf-8")
                            except UnicodeDecodeError:
                                content = f"[Conteúdo binário — {member.size} bytes]"
                    entries.append({
                        "name": member.name,
                        "size": member.size,
                        "isdir": member.isdir(),
                        "content": content,
                    })
            return {"name": safe_name, "path": candidate, "entries": entries}, None
    return None, f"Pacote '{safe_name}' não encontrado nas pastas de evidências."

import sys
from pathlib import Path
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import redirect, render

from core.views import somente_administrador

# Pasta do módulo vdi-drift-service. Padrão: ~/vdi-drift-service (como no
# servidor do laboratório); pode ser trocada por VDI_DRIFT_DIR no .env.
DRIFT_SERVICE_DIR = Path(os.environ.get("VDI_DRIFT_DIR", str(Path.home() / "vdi-drift-service")))
if str(DRIFT_SERVICE_DIR) not in sys.path:
    sys.path.insert(0, str(DRIFT_SERVICE_DIR))

from drift_service import (  # noqa: E402
    run_baseline,
    run_bundle,
    run_check,
    run_verify_bundle,
    status_summary,
)


@login_required(login_url="/admin/login/")
@somente_administrador
def drift_page(request):
    actor = request.user.get_username() if getattr(request, "user", None) and request.user.is_authenticated else "web-console"
    last_action_result = None

    if request.method == "POST":
        action = (request.POST.get("action") or "").strip()
        try:
            if action == "baseline":
                last_action_result = run_baseline(actor=actor)
                messages.success(request, "Baseline atualizada com sucesso.")
            elif action == "check":
                last_action_result = run_check(actor=actor)
                if last_action_result.get("has_drift"):
                    messages.warning(request, "Desvio (drift) detectado em um ou mais alvos.")
                else:
                    messages.success(request, "Todos os alvos estao integros.")
            elif action == "bundle":
                last_action_result = run_bundle(actor=actor)
                b_name = last_action_result["bundle"]["bundle_name"]
                messages.success(request, f"Pacote de evidencia gerado: {b_name}")
            elif action == "verify":
                bundle_name = request.POST.get("bundle_name") or ""
                last_action_result = run_verify_bundle(bundle_name)
                valid = last_action_result["report"].get("valid")
                if valid:
                    messages.success(request, f"Pacote '{bundle_name}' valido e integro.")
                else:
                    messages.error(request, f"Falha/adulteracao detectada no pacote '{bundle_name}'.")
            else:
                messages.error(request, "Acao desconhecida.")
        except Exception as exc:
            messages.error(request, f"Erro ao executar acao: {exc}")

        return redirect("drift_page")

    summary = status_summary(limit_events=15)
    context = {
        "summary": summary,
        "last_action_result": last_action_result,
    }
    inspect_name = request.GET.get("inspect_bundle")
    if inspect_name:
        bundle_dirs = [
            str(DRIFT_SERVICE_DIR / "bundles"),
            str(DRIFT_SERVICE_DIR / "evidence"),
            str(DRIFT_SERVICE_DIR),
            "/tmp",
        ]
        inspected, err_msg = _inspect_tar_gz(inspect_name, bundle_dirs)
        return render(request, "integridade_bundle.html", {
            "inspected": inspected,
            "inspect_error": err_msg,
            "summary": summary if "summary" in locals() else {},
        })
    return render(request, "integridade.html", context)
