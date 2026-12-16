import re
import subprocess
import sys

VBOXMANAGE = r"C:\Program Files\Oracle\VirtualBox\VBoxManage.exe"
BASE_VM = "vdi-base-linux"
BASE_SNAPSHOT = "base-vdi-pronta"
POOL_PREFIX = "vdi-pool-"
PROTECTED_VMS = {"vdi-base-linux", "Debianuse", "Ubuntuuser", "vdi-clone-01"}
PROFILES = {
    "1vcpu-2gb": {"cpus": "1", "memory": "2048"},
    "2vcpu-4gb": {"cpus": "2", "memory": "4096"},
}
NAME_RE = re.compile(r"^vdi-pool-[a-zA-Z0-9_-]{1,32}$")
UUID_RE = re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")


def validate_pool_name(name: str) -> str:
    if name in PROTECTED_VMS or not NAME_RE.match(name):
        raise ValueError(f"Nome de instancia invalido ou protegido: '{name}'")
    return name


def validate_uuid(vm_uuid: str) -> str:
    if not UUID_RE.match(vm_uuid):
        raise ValueError(f"UUID invalido: '{vm_uuid}'")
    return vm_uuid


def validate_profile(profile: str) -> dict[str, str]:
    if profile not in PROFILES:
        raise ValueError(f"Perfil nao permitido: '{profile}'. Use: {list(PROFILES.keys())}")
    return PROFILES[profile]


def run_vbox(args: list[str], timeout: int = 30) -> str:
    cmd = [VBOXMANAGE, *args]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, check=False, timeout=timeout)
    except subprocess.TimeoutExpired as exc:
        raise TimeoutError(f"Timeout ({timeout}s) no VBoxManage: {' '.join(args)}") from exc
    if proc.returncode != 0:
        raise RuntimeError(f"Erro no VBoxManage ({' '.join(args)}):\n{proc.stderr.strip()}")
    return proc.stdout.strip()


def parse_kv_output(raw: str) -> dict[str, str]:
    data: dict[str, str] = {}
    for line in raw.splitlines():
        if "=" in line:
            k, v = line.split("=", 1)
            data[k.strip()] = v.strip().strip('"')
    return data


def status_vm(vm_name: str) -> dict[str, str]:
    out = run_vbox(["showvminfo", vm_name, "--machinereadable"], timeout=15)
    info = parse_kv_output(out)
    return {
        "name": info.get("name", vm_name),
        "uuid": info.get("UUID", ""),
        "state": info.get("VMState", "unknown"),
        "memory_mb": info.get("memory", "?"),
        "cpus": info.get("cpus", "?"),
    }


def list_pool_vms() -> list[dict[str, str]]:
    raw = run_vbox(["list", "vms"], timeout=15)
    vms: list[dict[str, str]] = []
    for line in raw.splitlines():
        if line.startswith('"') and '" {' in line:
            name = line.split('" {', 1)[0].lstrip('"')
            if name.startswith(POOL_PREFIX) and name not in PROTECTED_VMS:
                vms.append(status_vm(name))
    return vms


def clone_vm(clone_name: str, linked: bool = True) -> None:
    validate_pool_name(clone_name)
    args = ["clonevm", BASE_VM, "--snapshot", BASE_SNAPSHOT, "--name", clone_name]
    if linked:
        args.append("--options=link")
    args.append("--register")
    run_vbox(args, timeout=60)
    print(f"[OK] VM '{clone_name}' clonada.")


def configure_vm(vm_name: str, profile: str) -> None:
    validate_pool_name(vm_name)
    spec = validate_profile(profile)
    info = status_vm(vm_name)
    if info["state"] == "running":
        raise RuntimeError(f"Desligue '{vm_name}' antes de alterar CPU/RAM.")
    run_vbox(["modifyvm", vm_name, "--cpus", spec["cpus"], "--memory", spec["memory"]], timeout=15)
    print(f"[OK] VM '{vm_name}' configurada para perfil '{profile}' ({spec['cpus']} vCPU, {spec['memory']} MB).")


def start_vm(vm_name: str, gui: bool = False) -> None:
    validate_pool_name(vm_name)
    vm_type = "gui" if gui else "headless"
    run_vbox(["startvm", vm_name, "--type", vm_type], timeout=30)
    print(f"[OK] VM '{vm_name}' iniciada ({vm_type}).")


def stop_vm(vm_name: str) -> None:
    validate_pool_name(vm_name)
    run_vbox(["controlvm", vm_name, "poweroff"], timeout=20)
    print(f"[OK] VM '{vm_name}' desligada.")


def delete_vm(vm_name: str, expected_uuid: str | None = None) -> None:
    validate_pool_name(vm_name)
    info = status_vm(vm_name)
    if expected_uuid:
        validate_uuid(expected_uuid)
        if info.get("uuid", "").lower() != expected_uuid.lower():
            raise RuntimeError(f"UUID da VM '{vm_name}' nao confere com o esperado.")
    if info["state"] == "running":
        run_vbox(["controlvm", vm_name, "poweroff"], timeout=20)
    run_vbox(["unregistervm", vm_name, "--delete"], timeout=30)
    print(f"[OK] VM '{vm_name}' excluida com seguranca.")


def print_usage() -> None:
    print("Uso:")
    print("  python vdi_agent.py list")
    print("  python vdi_agent.py clone <vdi-pool-...> [--full]")
    print("  python vdi_agent.py configure <vdi-pool-...> <1vcpu-2gb|2vcpu-4gb>")
    print("  python vdi_agent.py start <vdi-pool-...> [--gui]")
    print("  python vdi_agent.py stop <vdi-pool-...>")
    print("  python vdi_agent.py status <vdi-pool-...>")
    print("  python vdi_agent.py delete <vdi-pool-...> [--uuid <uuid>]")


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print_usage()
        sys.exit(1)

    action = sys.argv[1].lower()
    target = sys.argv[2] if len(sys.argv) > 2 and not sys.argv[2].startswith("--") else ""

    try:
        if action == "list":
            for vm in list_pool_vms():
                print(f"- {vm['name']} | uuid={vm['uuid']} | state={vm['state']} | ram={vm['memory_mb']}MB | cpus={vm['cpus']}")
        elif action == "clone" and target:
            clone_vm(target, linked=("--full" not in sys.argv))
        elif action == "configure" and target and len(sys.argv) >= 4:
            configure_vm(target, sys.argv[3])
        elif action == "start" and target:
            start_vm(target, gui=("--gui" in sys.argv))
        elif action == "stop" and target:
            stop_vm(target)
        elif action == "status" and target:
            validate_pool_name(target)
            print(status_vm(target))
        elif action == "delete" and target:
            uuid_arg = None
            if "--uuid" in sys.argv:
                idx = sys.argv.index("--uuid")
                if idx + 1 < len(sys.argv):
                    uuid_arg = sys.argv[idx + 1]
            delete_vm(target, expected_uuid=uuid_arg)
        else:
            print_usage()
            sys.exit(1)
    except (ValueError, RuntimeError, TimeoutError) as exc:
        print(f"[ERRO] {exc}")
        sys.exit(1)