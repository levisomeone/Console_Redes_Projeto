from datetime import datetime, timezone
import ipaddress
import json
import os
from pathlib import Path
import re
import shutil
import subprocess

KEA_CONF_PATH = Path("/etc/kea/kea-dhcp4.conf")
KEA_LEASES_PATH = Path("/var/lib/kea/kea-leases4.csv")
KEA_LOG_PATH = Path("/var/log/kea/kea-dhcp4.log")
# Pasta de backups do kea-dhcp4.conf. Padrão: <projeto>/dhcp_backup (o mesmo
# caminho usado no servidor do laboratório); pode ser trocada por DHCP_BACKUP_DIR.
BACKUP_DIR = Path(
    os.environ.get(
        "DHCP_BACKUP_DIR",
        str(Path(__file__).resolve().parent.parent / "dhcp_backup"),
    )
)

# Pasta de trabalho privada (modo 700) para os arquivos candidatos. Fica dentro
# do projeto, e não em /tmp, para que outro usuário da máquina não consiga
# trocar o arquivo entre a validação e o install. As regras sudo
# (infra/sudoers/console-redes.example) apontam exatamente para esta pasta.
WORK_DIR = Path(__file__).resolve().parent.parent / "work"


def _work_file(nome: str) -> Path:
    WORK_DIR.mkdir(mode=0o700, exist_ok=True)
    os.chmod(WORK_DIR, 0o700)
    return WORK_DIR / nome


MAC_RE = re.compile(r"^([0-9a-fA-F]{2}:){5}[0-9a-fA-F]{2}$")
HOSTNAME_RE = re.compile(r"^[a-zA-Z0-9]([a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?$")


def normalize_mac(mac: str) -> str:
    return (mac or "").strip().lower()


def validate_reservation_input(
    hw_address: str,
    ip_address: str,
    hostname: str,
    subnet_cidr: str,
    reservations: list,
    editing_index: int | None = None,
):
    mac = normalize_mac(hw_address)
    ip_str = (ip_address or "").strip()
    host = (hostname or "").strip()

    if not MAC_RE.match(mac):
        raise ValueError("Endereço MAC inválido. Use o formato aa:bb:cc:dd:ee:ff.")

    try:
        ip_obj = ipaddress.IPv4Address(ip_str)
    except ValueError:
        raise ValueError("Endereço IPv4 inválido.")

    try:
        net_obj = ipaddress.IPv4Network(subnet_cidr, strict=False)
    except ValueError:
        raise ValueError("Sub-rede configurada inválida.")

    if ip_obj not in net_obj:
        raise ValueError(f"O IP {ip_str} não pertence à sub-rede {subnet_cidr}.")

    if ip_obj == net_obj.network_address or ip_obj == net_obj.broadcast_address:
        raise ValueError(f"O IP {ip_str} não pode ser endereço de rede ou broadcast.")

    if host and not HOSTNAME_RE.match(host):
        raise ValueError("Hostname inválido. Use apenas letras, números e hífen.")

    for idx, res in enumerate(reservations):
        if editing_index is not None and idx == editing_index:
            continue
        existing_mac = normalize_mac(res.get("hw-address", ""))
        existing_ip = (res.get("ip-address", "") or "").strip()
        if existing_mac == mac:
            raise ValueError(f"Já existe uma reserva cadastrada para o MAC {mac}.")
        if existing_ip == ip_str:
            raise ValueError(f"Já existe uma reserva cadastrada para o IP {ip_str}.")

    return {"hw-address": mac, "ip-address": ip_str, "hostname": host}


def _run_cmd(cmd: list[str]) -> tuple[bool, str]:
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=15)
        out = (proc.stdout or "").strip()
        err = (proc.stderr or "").strip()
        if proc.returncode == 0:
            return True, out
        return False, err or out
    except Exception as exc:
        return False, str(exc)


def _testar_config_kea() -> tuple[bool | None, str]:
    """Roda `kea-dhcp4 -t` no arquivo instalado.

    1ª tentativa: como o próprio usuário da aplicação, sem sudo. Funciona quando
    esse usuário está no grupo _kea (o setup_servidor.sh faz isso). É o caminho
    que dá certo no Debian 13: o perfil AppArmor do kea-dhcp4 não dá ao root a
    capacidade de ler arquivos de outro dono, então `sudo kea-dhcp4 -t` responde
    "Unable to open file" mesmo com o arquivo existindo.
    2ª tentativa: via `sudo -n`, para ambientes sem AppArmor.

    Retorna (True, saída) se a configuração é válida, (False, saída) se o Kea
    apontou erro e (None, saída) se nenhuma tentativa conseguiu abrir o arquivo.
    """
    tentativas = (
        ["/usr/sbin/kea-dhcp4", "-t", str(KEA_CONF_PATH)],
        ["sudo", "-n", "/usr/sbin/kea-dhcp4", "-t", str(KEA_CONF_PATH)],
    )
    saida = ""
    for cmd in tentativas:
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=15)
            saida = "\n".join(p for p in ((proc.stdout or "").strip(), (proc.stderr or "").strip()) if p)
            codigo = proc.returncode
        except Exception as exc:
            saida, codigo = str(exc), -1
        if codigo == 0:
            return True, saida
        if "Unable to open file" in saida or "password is required" in saida or codigo == -1:
            continue  # sem acesso nesta tentativa: tenta a próxima
        return False, saida
    return None, saida


def get_service_status() -> dict:
    ok_active, out_active = _run_cmd(["sudo", "-n", "/usr/bin/systemctl", "is-active", "kea-dhcp4-server"])
    if not ok_active and not out_active:
        ok_active, out_active = _run_cmd(["systemctl", "is-active", "kea-dhcp4-server"])
    status_str = out_active.splitlines()[-1].strip() if out_active else ("active" if ok_active else "unknown")

    ok_sock, out_sock = _run_cmd(["ss", "-lunp"])
    listening_67 = any(":67 " in line or ":67\t" in line for line in out_sock.splitlines())

    return {
        "active": status_str == "active",
        "state": status_str,
        "listening_udp_67": listening_67,
    }


def read_config_json() -> dict:
    ok, out = _run_cmd(["sudo", "-n", "/usr/bin/cat", str(KEA_CONF_PATH)])
    if not ok or not out:
        raise FileNotFoundError(f"Não foi possível ler {KEA_CONF_PATH}: {out}")
    data = json.loads(out)
    if "Dhcp4" not in data or not isinstance(data["Dhcp4"], dict):
        raise ValueError("Estrutura JSON inválida: chave 'Dhcp4' ausente.")
    return data


def get_subnet_summary(config_data: dict | None = None) -> dict:
    cfg = config_data or read_config_json()
    dhcp4 = cfg.get("Dhcp4", {})
    subnets = dhcp4.get("subnet4", [])
    sub = subnets[0] if subnets else {}

    pools = [p.get("pool", "") for p in sub.get("pools", []) if p.get("pool")]
    options = {opt.get("name"): opt.get("data") for opt in sub.get("option-data", []) if opt.get("name")}
    raw_reservations = sub.get("reservations", [])
    reservations = [
        {
            **res,
            "hw_address": res.get("hw-address", ""),
            "ip_address": res.get("ip-address", ""),
            "hostname": res.get("hostname", ""),
        }
        for res in raw_reservations
    ]

    return {
        "interfaces": dhcp4.get("interfaces-config", {}).get("interfaces", []),
        "subnet": sub.get("subnet", "192.168.100.0/24"),
        "pools": pools,
        "dns_servers": options.get("domain-name-servers", "-"),
        "domain_name": options.get("domain-name", "-"),
        "gateway": options.get("routers", "Não configurado (sem gateway)"),
        "valid_lifetime": dhcp4.get("valid-lifetime", sub.get("valid-lifetime", 3600)),
        "reservations": reservations,
    }


def create_backup(label: str = "manual") -> str:
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    ts = datetime.now().strftime("%Y-%m-%d_%H%M%S")
    dest = BACKUP_DIR / f"kea-dhcp4.conf.{label}.{ts}.bak"
    ok, out = _run_cmd(["sudo", "-n", "/usr/bin/cat", str(KEA_CONF_PATH)])
    if ok and out:
        dest.write_text(out, encoding="utf-8")
    else:
        shutil.copy2(KEA_CONF_PATH, dest)
    return dest.name


def list_backups() -> list[dict]:
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    items = []
    for p in sorted(BACKUP_DIR.glob("kea-dhcp4.conf.*.bak"), reverse=True):
        stat = p.stat()
        items.append({
            "filename": p.name,
            "size": stat.st_size,
            "modified": datetime.fromtimestamp(stat.st_mtime).strftime("%Y-%m-%d %H:%M:%S"),
        })
    return items


def _reinstalar_anterior(previous_content: str) -> None:
    """Volta o kea-dhcp4.conf ao conteúdo anterior e reinicia o serviço."""
    restore_tmp = _work_file("kea-dhcp4.conf.restore.tmp")
    restore_tmp.write_text(previous_content, encoding="utf-8")
    _run_cmd([
        "sudo", "-n", "/usr/bin/install", "-o", "root", "-g", "_kea", "-m", "640",
        str(restore_tmp), str(KEA_CONF_PATH)
    ])
    restore_tmp.unlink(missing_ok=True)
    _run_cmd(["sudo", "-n", "/usr/bin/systemctl", "restart", "kea-dhcp4-server"])


def _write_and_apply_config(new_config: dict) -> tuple[bool, str]:
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    ok_prev, previous_content = _run_cmd(["sudo", "-n", "/usr/bin/cat", str(KEA_CONF_PATH)])
    if not ok_prev:
        previous_content = ""
    create_backup("pre_apply")

    formatted = json.dumps(new_config, indent=2) + "\n"
    tmp_path = _work_file("kea-dhcp4.conf.django.tmp")
    tmp_path.write_text(formatted, encoding="utf-8")

    try:
        json.loads(formatted)
    except Exception as exc:
        tmp_path.unlink(missing_ok=True)
        return False, f"JSON inválido antes da gravação: {exc}"

    ok_install, out_install = _run_cmd([
        "sudo", "-n", "/usr/bin/install", "-o", "root", "-g", "_kea", "-m", "640",
        str(tmp_path), str(KEA_CONF_PATH)
    ])
    tmp_path.unlink(missing_ok=True)
    if not ok_install:
        return False, f"Falha ao gravar {KEA_CONF_PATH}: {out_install}"

    ok_test, out_test = _testar_config_kea()
    if ok_test is False:
        if previous_content:
            _reinstalar_anterior(previous_content)
        return False, f"Validação falhou; configuração anterior preservada. Detalhe: {out_test}"

    ok_restart, out_restart = _run_cmd(["sudo", "-n", "/usr/bin/systemctl", "restart", "kea-dhcp4-server"])
    if not ok_restart:
        if previous_content:
            _reinstalar_anterior(previous_content)
        return False, f"Falha ao reiniciar kea-dhcp4-server; configuração anterior restaurada: {out_restart}"

    if ok_test is None:
        return True, (
            "Configuração aplicada e kea-dhcp4-server reiniciado, mas o teste kea-dhcp4 -t "
            "não pôde ler o arquivo (coloque o usuário da aplicação no grupo _kea). "
            "A proteção desta vez foi o reinício: se o Kea recusasse, a versão anterior voltaria."
        )
    return True, "Configuração validada (kea-dhcp4 -t), aplicada e serviço kea-dhcp4-server reiniciado com sucesso."


def save_reservation(
    hw_address: str,
    ip_address: str,
    hostname: str,
    editing_index: int | None = None,
) -> tuple[bool, str]:
    cfg = read_config_json()
    subnets = cfg.get("Dhcp4", {}).get("subnet4", [])
    if not subnets:
        return False, "Nenhuma sub-rede encontrada em Dhcp4.subnet4."

    sub = subnets[0]
    subnet_cidr = sub.get("subnet", "192.168.100.0/24")
    reservations = list(sub.get("reservations", []))

    validated = validate_reservation_input(
        hw_address=hw_address,
        ip_address=ip_address,
        hostname=hostname,
        subnet_cidr=subnet_cidr,
        reservations=reservations,
        editing_index=editing_index,
    )

    if editing_index is not None:
        if editing_index < 0 or editing_index >= len(reservations):
            raise IndexError("Reserva selecionada para edição não existe.")
        reservations[editing_index] = validated
    else:
        reservations.append(validated)

    sub["reservations"] = reservations
    return _write_and_apply_config(cfg)


def delete_reservation(index: int) -> tuple[bool, str]:
    cfg = read_config_json()
    subnets = cfg.get("Dhcp4", {}).get("subnet4", [])
    if not subnets:
        return False, "Nenhuma sub-rede encontrada em Dhcp4.subnet4."

    sub = subnets[0]
    reservations = list(sub.get("reservations", []))
    if index < 0 or index >= len(reservations):
        raise IndexError("Reserva não encontrada para remoção.")

    removed = reservations.pop(index)
    sub["reservations"] = reservations
    ok, msg = _write_and_apply_config(cfg)
    if ok:
        return True, (
            f"Reserva removida ({removed.get('hw-address')} -> {removed.get('ip-address')}). "
            "Nota: remover a reserva não revoga imediatamente uma concessão já ativa; "
            "a alteração passa a valer na renovação ou em nova alocação."
        )
    return False, msg


def restore_backup(filename: str) -> tuple[bool, str]:
    safe_name = os.path.basename(filename)
    backup_file = BACKUP_DIR / safe_name
    if not backup_file.exists() or not backup_file.is_file():
        return False, "Arquivo de backup não encontrado."

    raw = backup_file.read_text(encoding="utf-8")
    parsed = json.loads(raw)
    if "Dhcp4" not in parsed:
        return False, "Backup inválido: chave 'Dhcp4' ausente."

    ok_prev, previous_content = _run_cmd(["sudo", "-n", "/usr/bin/cat", str(KEA_CONF_PATH)])
    if not ok_prev:
        previous_content = ""

    tmp_path = _work_file("kea-dhcp4.conf.restore.tmp")
    tmp_path.write_text(json.dumps(parsed, indent=2) + "\n", encoding="utf-8")
    ok_install, out_install = _run_cmd([
        "sudo", "-n", "/usr/bin/install", "-o", "root", "-g", "_kea", "-m", "640",
        str(tmp_path), str(KEA_CONF_PATH)
    ])
    tmp_path.unlink(missing_ok=True)
    if not ok_install:
        return False, f"Falha ao restaurar backup: {out_install}"

    # O backup também passa pelo validador antes de o serviço ser reiniciado.
    ok_test, out_test = _testar_config_kea()
    if ok_test is False:
        if previous_content:
            _reinstalar_anterior(previous_content)
        return False, f"Backup '{safe_name}' reprovado no kea-dhcp4 -t; configuração atual mantida. Detalhe: {out_test}"

    ok_restart, out_restart = _run_cmd(["sudo", "-n", "/usr/bin/systemctl", "restart", "kea-dhcp4-server"])
    if not ok_restart:
        if previous_content:
            _reinstalar_anterior(previous_content)
        return False, f"Falha ao reiniciar com o backup; configuração anterior restaurada: {out_restart}"

    return True, f"Backup '{safe_name}' restaurado e serviço kea-dhcp4-server reiniciado."


def read_leases() -> list[dict]:
    ok, out = _run_cmd(["sudo", "-n", "/usr/bin/cat", str(KEA_LEASES_PATH)])
    if not ok or not out:
        return []

    lines = [ln.strip() for ln in out.splitlines() if ln.strip()]
    if len(lines) <= 1:
        return []

    headers = [h.strip() for h in lines[0].split(",")]
    now_ts = int(datetime.now(timezone.utc).timestamp())
    state_map = {"0": "Ativa", "1": "Declinada", "2": "Expirada"}

    leases = []
    for row in lines[1:]:
        parts = [p.strip() for p in row.split(",")]
        item = dict(zip(headers, parts))
        expire_raw = item.get("expire", "0")
        try:
            expire_ts = int(expire_raw)
            remaining_sec = max(0, expire_ts - now_ts)
            expire_fmt = datetime.fromtimestamp(expire_ts).strftime("%Y-%m-%d %H:%M:%S")
        except ValueError:
            remaining_sec = 0
            expire_fmt = expire_raw

        st_code = item.get("state", "0")
        leases.append({
            "address": item.get("address", ""),
            "hwaddr": item.get("hwaddr", ""),
            "hostname": item.get("hostname") or "-",
            "subnet_id": item.get("subnet_id", ""),
            "state": state_map.get(st_code, f"Estado {st_code}"),
            "remaining_sec": remaining_sec,
            "expire_fmt": expire_fmt,
        })
    return leases


def read_recent_logs(lines_count: int = 40) -> list[str]:
    ok, out = _run_cmd(["sudo", "-n", "/usr/bin/tail", "-n", str(lines_count), str(KEA_LOG_PATH)])
    if not ok:
        return [f"Não foi possível ler o log: {out}"] if out else []
    return out.splitlines()