import ipaddress
import os
import re
import shutil
import socket
import subprocess
from datetime import datetime
from pathlib import Path

# Pasta de trabalho privada (modo 700) para os arquivos candidatos. Fica dentro
# do projeto, e não em /tmp, para que outro usuário da máquina não consiga
# trocar o arquivo entre a validação e o install. As regras sudo
# (infra/sudoers/console-redes.example) apontam exatamente para esta pasta.
WORK_DIR = Path(__file__).resolve().parent.parent / "work"


def _work_file(nome: str) -> Path:
    WORK_DIR.mkdir(mode=0o700, exist_ok=True)
    os.chmod(WORK_DIR, 0o700)
    return WORK_DIR / nome


ZONES = {
    "forward": {
        "key": "forward",
        "label": "Zona Direta (empresa.test)",
        "name": "empresa.test",
        "path": Path("/etc/bind/db.empresa.test"),
    },
    "reverse": {
        "key": "reverse",
        "label": "Zona Reversa (100.168.192.in-addr.arpa)",
        "name": "100.168.192.in-addr.arpa",
        "path": Path("/etc/bind/db.192.168.100"),
    },
}

# Pasta de backups das zonas. Padrão: <projeto>/dns_backup (o mesmo caminho
# usado no servidor do laboratório); pode ser trocada por DNS_BACKUP_DIR.
BACKUP_DIR = Path(
    os.environ.get(
        "DNS_BACKUP_DIR",
        str(Path(__file__).resolve().parent.parent / "dns_backup"),
    )
)
ALLOWED_TYPES = {"A", "AAAA", "CNAME", "MX", "PTR", "NS"}
RECORD_LINE_RE = re.compile(
    r"^(?P<name>\S+)\s+(?:(?P<ttl>\d+)\s+)?(?:IN\s+)?(?P<rtype>A|AAAA|CNAME|MX|PTR|NS)\s+(?P<value>.+?)\s*$"
)
NAME_RE = re.compile(r"^(@|\*|[a-zA-Z0-9_-]+(\.[a-zA-Z0-9_-]+)*\.?)$")


def parse_zone_file(content: str) -> dict:
    """Separa o cabeçalho/SOA dos registros gerenciáveis e extrai o serial atual."""
    lines = content.replace("\r\n", "\n").splitlines()
    header_lines = []
    records = []
    in_soa = False
    soa_closed = False
    serial_value = None

    for raw_line in lines:
        stripped = raw_line.strip()
        if not soa_closed:
            header_lines.append(raw_line)
            if "SOA" in stripped:
                in_soa = True
            if in_soa and serial_value is None:
                m_serial = re.search(r"\b(\d{10})\b", raw_line)
                if m_serial:
                    serial_value = m_serial.group(1)
            if in_soa and ")" in stripped:
                soa_closed = True
            continue

        if not stripped or stripped.startswith(";"):
            continue

        m = RECORD_LINE_RE.match(stripped)
        if m:
            records.append(
                {
                    "name": m.group("name"),
                    "ttl": m.group("ttl") or "",
                    "rtype": m.group("rtype").upper(),
                    "value": m.group("value").strip(),
                }
            )
        else:
            # Preserva diretivas extras caso existam
            header_lines.append(raw_line)

    return {
        "header_lines": header_lines,
        "records": records,
        "serial": serial_value or "N/D",
    }


def validate_record(record: dict, existing_records: list, edit_index: int | None = None) -> tuple[bool, str]:
    name = (record.get("name") or "").strip()
    rtype = (record.get("rtype") or "").strip().upper()
    value = (record.get("value") or "").strip()
    ttl = (record.get("ttl") or "").strip()

    if not name or not NAME_RE.match(name):
        return False, "Nome de registro inválido. Use '@' ou um nome de host/subdomínio válido (ex.: site, mail, ns1, 10)."

    if rtype not in ALLOWED_TYPES:
        return False, f"Tipo de registro '{rtype}' não permitido. Tipos aceitos: {', '.join(sorted(ALLOWED_TYPES))}."

    if not value:
        return False, "O valor/destino do registro não pode ficar vazio."

    if ttl and (not ttl.isdigit() or int(ttl) < 1 or int(ttl) > 604800):
        return False, "TTL inválido. Informe um número inteiro entre 1 e 604800 segundos."

    if rtype == "A":
        try:
            ipaddress.IPv4Address(value)
        except ValueError:
            return False, f"Registro A exige um endereço IPv4 válido; recebido '{value}'."

    elif rtype == "AAAA":
        try:
            ipaddress.IPv6Address(value)
        except ValueError:
            return False, f"Registro AAAA exige um endereço IPv6 válido; recebido '{value}'."

    elif rtype == "MX":
        parts = value.split()
        if len(parts) != 2 or not parts[0].isdigit():
            return False, "Registro MX deve ter o formato '<prioridade> <host>', por exemplo: '10 mail.empresa.test.'."
        if not NAME_RE.match(parts[1]):
            return False, f"Host MX inválido: '{parts[1]}'."

    elif rtype in {"CNAME", "PTR", "NS"}:
        if not NAME_RE.match(value):
            return False, f"Destino inválido para registro {rtype}: '{value}'."

    # Validação de duplicidade exata ou conflito de CNAME
    norm_name = name.rstrip(".").lower()
    norm_val = value.rstrip(".").lower()
    for idx, item in enumerate(existing_records):
        if edit_index is not None and idx == edit_index:
            continue
        item_name = item["name"].rstrip(".").lower()
        item_val = item["value"].rstrip(".").lower()
        item_type = item["rtype"].upper()

        if item_name == norm_name and item_type == rtype and item_val == norm_val:
            return False, f"Registro duplicado: já existe {rtype} para '{name}' apontando para '{value}'."

        if item_name == norm_name and (rtype == "CNAME" or item_type == "CNAME"):
            return False, f"Conflito de registro: '{name}' já possui registro {item_type} e não pode combinar com CNAME."

    return True, "OK"


def bump_serial_in_header(header_lines: list[str]) -> tuple[list[str], str]:
    today = datetime.now().strftime("%Y%m%d")
    new_serial = f"{today}01"
    updated_lines = []
    bumped = False

    for line in header_lines:
        if not bumped:
            m = re.search(r"\b(\d{10})\b", line)
            if m:
                current = m.group(1)
                if current.startswith(today):
                    seq = int(current[8:10]) + 1
                    new_serial = f"{today}{seq:02d}"
                else:
                    new_serial = f"{today}01"
                line = line[: m.start(1)] + new_serial + line[m.end(1) :]
                bumped = True
        updated_lines.append(line)

    return updated_lines, new_serial


def build_zone_text(header_lines: list[str], records: list[dict]) -> str:
    parts = [line.rstrip() for line in header_lines]
    parts.append("")
    for rec in records:
        ttl_part = f" {rec['ttl']}" if rec.get("ttl") else ""
        parts.append(f"{rec['name']}{ttl_part}\tIN\t{rec['rtype']}\t{rec['value']}")
    parts.append("")
    return "\n".join(parts)


def make_backup(zone_key: str) -> Path:
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    src = ZONES[zone_key]["path"]
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    dest = BACKUP_DIR / f"{src.name}.{stamp}.bak"
    shutil.copy2(src, dest)
    return dest


def _install_zone_file(src: Path, dst: Path) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["sudo", "-n", "install", "-o", "root", "-g", "bind", "-m", "644", str(src), str(dst)],
        capture_output=True,
        text=True,
    )


def commit_zone_text(zone_key: str, raw_text: str, action_label: str = "Atualização") -> dict:
    zone = ZONES[zone_key]
    parsed = parse_zone_file(raw_text)
    bumped_header, new_serial = bump_serial_in_header(parsed["header_lines"])
    candidate_text = build_zone_text(bumped_header, parsed["records"])

    tmp_file = _work_file(f"{zone['path'].name}.candidate")
    tmp_file.write_text(candidate_text, encoding="utf-8")

    check_zone = subprocess.run(
        ["sudo", "-n", "named-checkzone", zone["name"], str(tmp_file)],
        capture_output=True,
        text=True,
    )
    if check_zone.returncode != 0:
        tmp_file.unlink(missing_ok=True)
        return {
            "ok": False,
            "stage": "named-checkzone",
            "message": f"Falha na validação da zona ({action_label}). Alteração descartada.",
            "details": (check_zone.stdout + "\n" + check_zone.stderr).strip(),
        }

    backup_path = make_backup(zone_key)
    install_res = _install_zone_file(tmp_file, zone["path"])
    tmp_file.unlink(missing_ok=True)
    if install_res.returncode != 0:
        return {
            "ok": False,
            "stage": "install",
            "message": "Falha ao gravar o arquivo de zona em /etc/bind.",
            "details": (install_res.stdout + "\n" + install_res.stderr).strip(),
        }

    check_conf = subprocess.run(
        ["sudo", "-n", "named-checkconf", "/etc/bind/named.conf"],
        capture_output=True,
        text=True,
    )
    if check_conf.returncode != 0:
        _install_zone_file(backup_path, zone["path"])
        return {
            "ok": False,
            "stage": "named-checkconf",
            "message": "Erro no named.conf; versão anterior restaurada automaticamente.",
            "details": (check_conf.stdout + "\n" + check_conf.stderr).strip(),
        }

    reload_res = subprocess.run(
        ["sudo", "-n", "systemctl", "reload", "named"],
        capture_output=True,
        text=True,
    )
    if reload_res.returncode != 0:
        return {
            "ok": False,
            "stage": "systemctl reload",
            "message": "Zona gravada, mas falhou ao recarregar o serviço named.",
            "details": (reload_res.stdout + "\n" + reload_res.stderr).strip(),
        }

    return {
        "ok": True,
        "message": f"{action_label} aplicada com sucesso! Novo serial: {new_serial} · named recarregado.",
        "details": check_zone.stdout.strip() or "named-checkzone e named-checkconf OK.",
        "backup": backup_path.name,
        "serial": new_serial,
    }


def save_records(zone_key: str, records: list[dict], action_label: str = "Registro salvo") -> dict:
    current_text = ZONES[zone_key]["path"].read_text(encoding="utf-8")
    parsed = parse_zone_file(current_text)
    updated_text = build_zone_text(parsed["header_lines"], records)
    return commit_zone_text(zone_key, updated_text, action_label=action_label)


def restore_backup(zone_key: str, backup_filename: str) -> dict:
    safe_name = Path(backup_filename).name
    backup_file = BACKUP_DIR / safe_name
    if not backup_file.exists() or not backup_file.is_file():
        return {"ok": False, "message": "Arquivo de backup não encontrado.", "details": safe_name}

    restored_content = backup_file.read_text(encoding="utf-8")
    return commit_zone_text(zone_key, restored_content, action_label=f"Restauração de {safe_name}")


def get_named_status() -> dict:
    res = subprocess.run(
        ["sudo", "-n", "systemctl", "is-active", "named"],
        capture_output=True,
        text=True,
    )
    state = (res.stdout or res.stderr).strip() or "desconhecido"
    return {"active": res.returncode == 0 and state == "active", "state": state}


def get_dns_port_status() -> dict:
    tcp_open = False
    try:
        with socket.create_connection(("127.0.0.1", 53), timeout=0.5):
            tcp_open = True
    except OSError:
        tcp_open = False

    udp_bound = False
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.settimeout(0.5)
            s.sendto(b"", ("127.0.0.1", 53))
            udp_bound = True
    except OSError:
        udp_bound = False

    return {"port": 53, "tcp_open": tcp_open, "udp_ready": udp_bound}


def run_dns_query(qname: str, qtype: str = "A", server: str = "192.168.100.10") -> dict:
    qname = (qname or "site.empresa.test").strip()
    qtype = (qtype or "A").strip().upper()
    if qtype not in ALLOWED_TYPES | {"SOA", "ANY"}:
        qtype = "A"

    cmd = ["dig", f"@{server}", qname, qtype, "+noall", "+comments", "+answer", "+authority"]
    res = subprocess.run(cmd, capture_output=True, text=True, timeout=4)
    output = (res.stdout + "\n" + res.stderr).strip()
    status_match = re.search(r"status:\s+([A-Z]+)", output)
    status_code = status_match.group(1) if status_match else ("OK" if res.returncode == 0 else "ERRO")
    return {
        "qname": qname,
        "qtype": qtype,
        "server": server,
        "status": status_code,
        "output": output or "Sem resposta.",
    }


def get_recent_dns_logs(limit: int = 15) -> list[str]:
    res = subprocess.run(
        ["sudo", "-n", "journalctl", "-u", "named", "-n", str(limit), "--no-pager", "-o", "short"],
        capture_output=True,
        text=True,
        timeout=4,
    )
    lines = [
        line.strip()
        for line in (res.stdout or "").splitlines()
        if line.strip() and not line.startswith("--")
    ]
    if lines:
        return list(reversed(lines))

    syslog_path = Path("/var/log/syslog")
    if syslog_path.exists():
        matches = [
            line.strip()
            for line in syslog_path.read_text(encoding="utf-8", errors="ignore").splitlines()
            if "named[" in line or "bind" in line.lower()
        ]
        if matches:
            return list(reversed(matches[-limit:]))

    return ["Nenhum log recente encontrado para named/BIND."]