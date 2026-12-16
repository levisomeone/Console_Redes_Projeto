#!/usr/bin/env python3
"""Prepara os três módulos do Console Redes para o commit.

Para meu_projeto_django, vdi-backend e vdi-drift-service:
  1. requirements.txt  dependências diretas (imports do código + apps e
                       middlewares do Django) com a versão instalada no venv;
  2. .env.example      variáveis lidas pelo código x variáveis documentadas;
  3. integrações       IPs, portas e URLs escritos direto no código.
No repositório inteiro:
  4. segredos          chaves, senhas e arquivos que não podem ir ao GitHub.

Uso (na raiz do repositório, no servidor Debian):
  python3 infra/scripts/preparar_modulos.py               só relatório
  python3 infra/scripts/preparar_modulos.py --escrever    grava requirements.txt e completa .env.example
  python3 infra/scripts/preparar_modulos.py --origem ~
                                                          usa o venv da pasta original
                                                          (ex.: ~/meu_projeto_django/venv)

Sai com código 1 se encontrar segredo ou arquivo proibido.
"""
from __future__ import annotations

import argparse
import ast
import datetime as dt
import json
import os
import re
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
ESTE_ARQUIVO = Path(__file__).resolve()
MODULOS = ("meu_projeto_django", "vdi-backend", "vdi-drift-service")
# vdi-backend e vdi-drift-service são importados pelo Django e usam o mesmo venv.
VENV_COMPARTILHADO = "meu_projeto_django"
PULAR_DIRS = {".venv", "venv", "env", "__pycache__", ".git", "node_modules",
              "staticfiles", "media", ".mypy_cache", ".pytest_cache", "coletado"}
VENV_NOMES = (".venv", "venv", "env")
MARCA_PROVISORIO = "PROVISORIO"
LIMITE_MB = 50

# import -> distribuição no PyPI (usado só quando não há .venv para consultar)
CONHECIDOS = {
    "django": "Django", "rest_framework": "djangorestframework",
    "corsheaders": "django-cors-headers", "environ": "django-environ",
    "decouple": "python-decouple", "dotenv": "python-dotenv",
    "whitenoise": "whitenoise", "gunicorn": "gunicorn",
    "flask": "Flask", "flask_cors": "Flask-Cors", "werkzeug": "Werkzeug",
    "fastapi": "fastapi", "uvicorn": "uvicorn", "starlette": "starlette",
    "pydantic": "pydantic", "requests": "requests", "httpx": "httpx",
    "yaml": "PyYAML", "dns": "dnspython", "psutil": "psutil",
    "paramiko": "paramiko", "jinja2": "Jinja2", "apscheduler": "APScheduler",
    "schedule": "schedule", "watchdog": "watchdog", "deepdiff": "deepdiff",
    "jsonschema": "jsonschema", "netaddr": "netaddr", "netifaces": "netifaces",
    "jwt": "PyJWT", "PIL": "Pillow", "bs4": "beautifulsoup4",
    "dateutil": "python-dateutil", "isc_dhcp_leases": "isc_dhcp_leases",
    "waitress": "waitress", "click": "click", "rich": "rich",
}

RE_ENV = [
    re.compile(r"""\b(?:os\.)?environ\s*\[\s*['"]([A-Z][A-Z0-9_]*)['"]\s*\]"""),
    re.compile(r"""\b(?:os\.)?environ\.(?:get|pop)\s*\(\s*['"]([A-Z][A-Z0-9_]*)['"]"""),
    re.compile(r"""\b(?:os\.)?getenv\s*\(\s*['"]([A-Z][A-Z0-9_]*)['"]"""),
    re.compile(r"""\b(?:config|env(?:\.(?:str|bool|int|float|list|tuple|dict|json|url|db|db_url|path))?)"""
               r"""\s*\(\s*['"]([A-Z][A-Z0-9_]*)['"]"""),
]
ENV_IGNORAR = {"DJANGO_SETTINGS_MODULE", "PATH", "HOME", "USER", "PYTHONPATH", "PWD", "SHELL"}

RE_IP = re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b")
RE_URL = re.compile(r"""\bhttps?://[^\s'"<>)]+""")
RE_PORTA = re.compile(r"""(?i)\b(?:port|porta)\w*\s*[=:]\s*['"]?(\d{2,5})\b""")
URL_DOCS = re.compile(r"djangoproject\.com|python\.org|readthedocs|cdn\.|jsdelivr|unpkg|googleapis|w3\.org|github\.com")

SEGREDOS = [
    ("chave Django 'django-insecure' no código (mesmo como valor padrão)",
     re.compile(r"""(django-insecure-[^'"\s]{10,})""")),
    ("SECRET_KEY fixa no código",
     re.compile(r"""SECRET_KEY\s*=\s*['"]([^'"]{16,})['"]""")),
    ("chave privada", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----()")),
    ("segredo TSIG/rndc", re.compile(r"""\bsecret\s+"([A-Za-z0-9+/=]{16,})"\s*;""")),
    ("senha ou token fixo",
     re.compile(r"""(?i)\b\w*(?:password|passwd|pass|pwd|senha|token|api_key|apikey|secret)\w*\s*[:=]\s*['"]([^'"\s]{4,})['"]""")),
    ("usuário e senha fixos em .login(...)",
     re.compile(r"""\.login\(\s*['"][^'"]+['"]\s*,\s*['"]([^'"]{3,})['"]""")),
    ("token do GitHub", re.compile(r"\b(gh[pousr]_[A-Za-z0-9]{30,})")),
]
PLACEHOLDER = re.compile(r"(?i)troque|change|exemplo|example|placeholder|<[^>]+>|\$\{|xxx|REMOVIDO|seu[-_]|your[-_]|dummy|fake")
ARQ_PROIBIDOS = re.compile(
    r"(^\.env$|^\.env\.(?!example$).+|\.sqlite3$|\.db$|\.vdi$|\.vmdk$|\.vhdx?$|\.ova$|\.iso$|\.qcow2$|"
    r"\.pem$|\.key$|\.ppk$|\.p12$|\.pfx$|^id_(rsa|ecdsa|ed25519)(\.pub)?$|^rndc\.key$)")

erros: list[str] = []
avisos: list[str] = []


# ------------------------------------------------------------------ utilidades
def titulo(txt: str) -> None:
    print(f"\n\033[1;34m== {txt}\033[0m")


def ok(txt: str) -> None:
    print(f"  \033[32m[ok]\033[0m {txt}")


def aviso(txt: str) -> None:
    avisos.append(txt)
    print(f"  \033[33m[aviso]\033[0m {txt}")


def erro(txt: str) -> None:
    erros.append(txt)
    print(f"  \033[31m[erro]\033[0m {txt}")


def norm(nome: str) -> str:
    return re.sub(r"[-_.]+", "-", nome).lower()


def mascarar(valor: str) -> str:
    return (valor[:4] + "...") if len(valor) > 4 else "***"


def arquivos(raiz: Path, sufixos: tuple[str, ...]):
    """Percorre a pasta sem entrar em .venv, __pycache__ etc."""
    for pasta, subpastas, nomes in os.walk(raiz):
        subpastas[:] = sorted(d for d in subpastas if d not in PULAR_DIRS)
        for nome in sorted(nomes):
            if nome.endswith(sufixos) and ".min." not in nome:
                yield Path(pasta) / nome


def ler(p: Path) -> str:
    return p.read_text(encoding="utf-8", errors="replace")


# ------------------------------------------------------------- dependências
def nomes_locais(raiz: Path) -> set[str]:
    locais: set[str] = set()
    for p in arquivos(raiz, (".py",)):
        locais.add(p.stem)
        locais.update(p.relative_to(raiz).parts[:-1])
    return locais


def imports_do_codigo(raiz: Path) -> dict[str, set[str]]:
    achados: dict[str, set[str]] = {}
    for p in arquivos(raiz, (".py",)):
        try:
            arvore = ast.parse(ler(p), filename=str(p))
        except SyntaxError as exc:
            aviso(f"não consegui ler {p.relative_to(REPO)} (erro de sintaxe na linha {exc.lineno})")
            continue
        for no in ast.walk(arvore):
            if isinstance(no, ast.Import):
                nomes = [a.name for a in no.names]
            elif isinstance(no, ast.ImportFrom) and no.level == 0 and no.module:
                nomes = [no.module]
            else:
                continue
            for n in nomes:
                achados.setdefault(n.split(".")[0], set()).add(str(p.relative_to(raiz)))
    return achados


RE_BLOCO_DJANGO = re.compile(r"\b(INSTALLED_APPS|MIDDLEWARE)\s*\+?=\s*[\[\(](.*?)[\]\)]", re.S)
RE_STR = re.compile(r"""['"]([A-Za-z_]\w*)(?:\.[\w.]*)?['"]""")


def apps_do_django(raiz: Path) -> set[str]:
    nomes: set[str] = set()
    for p in arquivos(raiz, (".py",)):
        if "settings" not in p.name and p.parent.name != "settings":
            continue
        for _, bloco in RE_BLOCO_DJANGO.findall(ler(p)):
            nomes.update(RE_STR.findall(bloco))
    return nomes


SNIPPET_VENV = r"""
import json, sys, importlib.metadata as m
dists = {}
for d in m.distributions():
    nome = d.metadata.get("Name")
    if nome:
        dists[nome] = d.version
print(json.dumps({"pd": m.packages_distributions(), "dists": dists, "py": sys.version.split()[0]}))
"""


def achar_python(modulo: str, origem: Path | None) -> Path | None:
    bases = [REPO / modulo]
    if origem:
        bases.append(origem / modulo)
    bases.append(REPO / VENV_COMPARTILHADO)
    if origem:
        bases.append(origem / VENV_COMPARTILHADO)
    bases.append(REPO)
    if origem:
        bases.append(origem)
    for base in bases:
        for nome in VENV_NOMES:
            for rel in ("bin/python", "Scripts/python.exe"):
                py = base / nome / rel
                if py.exists():
                    return py
    return None


def info_venv(python: Path) -> dict | None:
    try:
        r = subprocess.run([str(python), "-c", SNIPPET_VENV], capture_output=True,
                           text=True, timeout=120, check=True)
        dados = json.loads(r.stdout)
        dados["dists"] = {norm(k): (k, v) for k, v in dados["dists"].items()}
        return dados
    except (OSError, subprocess.SubprocessError, ValueError) as exc:
        aviso(f"não consegui consultar {python}: {exc}")
        return None


def linhas_antigas(req: Path) -> list[str]:
    if not req.exists():
        return []
    texto = ler(req)
    if MARCA_PROVISORIO in texto:
        return []
    linhas = []
    for linha in texto.splitlines():
        linha = linha.split("#", 1)[0].strip()
        if linha and not linha.startswith("-"):
            linhas.append(linha)
    return linhas


def processar_requirements(modulo: str, raiz: Path, origem: Path | None, escrever: bool) -> None:
    titulo(f"{modulo}: requirements.txt")
    python = achar_python(modulo, origem)
    info = info_venv(python) if python else None
    if info:
        ok(f"ambiente consultado: {python} (Python {info['py']})")
    else:
        aviso("nenhum venv encontrado: as versões NÃO serão fixadas "
              "(rode setup_servidor.sh --venvs ou use --origem)")

    imports = imports_do_codigo(raiz)
    # Os três módulos se importam entre si (o Django carrega vdi-backend e
    # vdi-drift-service pelo sys.path), então nomes de qualquer um são locais.
    locais = set().union(*(nomes_locais(REPO / m) for m in MODULOS if (REPO / m).is_dir()))
    stdlib = set(sys.stdlib_module_names)
    candidatos = {n for n in imports if n not in stdlib and n not in locais and not n.startswith("_")}
    candidatos |= {n for n in apps_do_django(raiz) if n not in stdlib and n not in locais}

    reqs: dict[str, str] = {}
    nao_resolvidos: list[str] = []
    for imp in sorted(candidatos):
        dist = None
        if info and info["pd"].get(imp):
            dist = info["pd"][imp][0]
        if dist and info:
            nome, versao = info["dists"].get(norm(dist), (dist, None))
            reqs[norm(nome)] = f"{nome}=={versao}" if versao else nome
        elif imp in CONHECIDOS:
            reqs[norm(CONHECIDOS[imp])] = CONHECIDOS[imp]
            if info:
                aviso(f"'{CONHECIDOS[imp]}' é importado mas não está instalado no venv - versão não fixada")
        else:
            nao_resolvidos.append(imp)

    if info:  # servidores de aplicação não aparecem como import
        for extra in ("gunicorn", "uvicorn"):
            if extra in info["dists"] and extra not in reqs:
                nome, versao = info["dists"][extra]
                reqs[extra] = f"{nome}=={versao}"

    mantidos = []
    for linha in linhas_antigas(raiz / "requirements.txt"):
        nome = re.split(r"[<>=!~\[; ]", linha, maxsplit=1)[0]
        if nome and norm(nome) not in reqs:
            reqs[norm(nome)] = linha
            mantidos.append(linha)

    for linha in sorted(reqs.values(), key=str.lower):
        print(f"    {linha}")
    if mantidos:
        aviso(f"mantidos do requirements.txt anterior (não aparecem como import): {', '.join(mantidos)}")
    for imp in nao_resolvidos:
        arqs = ", ".join(sorted(imports[imp])[:3]) if imp in imports else "settings"
        aviso(f"import '{imp}' sem pacote identificado ({arqs}) - confira se é módulo local ou adicione à mão")
    if not reqs:
        aviso("nenhuma dependência externa detectada")

    if escrever:
        hoje = dt.date.today().isoformat()
        origem_versoes = (f"versões fixadas a partir do ambiente virtual (Python {info['py']})" if info
                          else "sem venv disponível: versões NÃO fixadas, revise")
        cab = [
            f"# requirements.txt - {modulo}",
            f"# Gerado por infra/scripts/preparar_modulos.py em {hoje}.",
            f"# Dependências diretas (imports do código e apps do Django); {origem_versoes}.",
            "# Instalar: infra/setup_servidor.sh --venvs (um venv único em meu_projeto_django/venv)",
        ]
        texto = "\n".join(cab + sorted(reqs.values(), key=str.lower)) + "\n"
        (raiz / "requirements.txt").write_text(texto, encoding="utf-8", newline="\n")
        ok("requirements.txt gravado")


# ------------------------------------------------------------- variáveis .env
def variaveis_no_codigo(raiz: Path) -> dict[str, str]:
    usadas: dict[str, str] = {}
    for p in arquivos(raiz, (".py",)):
        for n, linha in enumerate(ler(p).splitlines(), 1):
            for rx in RE_ENV:
                for var in rx.findall(linha):
                    if var not in ENV_IGNORAR:
                        usadas.setdefault(var, f"{p.relative_to(raiz)}:{n}")
    return usadas


def variaveis_no_exemplo(exemplo: Path) -> set[str]:
    if not exemplo.exists():
        return set()
    rx = re.compile(r"^\s*([A-Za-z_][A-Za-z0-9_]*)\s*=")
    return {m.group(1) for linha in ler(exemplo).splitlines() if (m := rx.match(linha))}


def processar_env(modulo: str, raiz: Path, escrever: bool) -> None:
    titulo(f"{modulo}: .env.example")
    exemplo = raiz / ".env.example"
    usadas = variaveis_no_codigo(raiz)
    documentadas = variaveis_no_exemplo(exemplo)
    faltando = {k: v for k, v in usadas.items() if k not in documentadas}

    if not usadas and exemplo.exists():
        ok("o código não lê variáveis de ambiente (o .env.example explica o porquê)")
    elif not usadas:
        aviso("o código não lê nenhuma variável de ambiente (os.environ/getenv/config/env). "
              "Valores como SECRET_KEY, IPs e portas devem vir do .env - veja docs/operacao.md")
    else:
        ok(f"{len(usadas)} variável(is) lida(s) pelo código, {len(usadas) - len(faltando)} já documentada(s)")
    for var, onde in sorted(faltando.items()):
        aviso(f"{var} é lida em {onde} mas não está no .env.example")
    nao_lidas = sorted(documentadas - set(usadas))
    if usadas and nao_lidas:
        print(f"    informativo - no .env.example mas não lidas pelo código Python "
              f"(podem ser usadas pelo systemd): {', '.join(nao_lidas)}")

    if escrever and faltando:
        bloco = ["", "# --- Detectadas no código por preparar_modulos.py (revise e documente) ---"]
        for var, onde in sorted(faltando.items()):
            bloco += [f"# usada em {onde}", f"{var}="]
        with exemplo.open("a", encoding="utf-8", newline="\n") as f:
            f.write("\n".join(bloco) + "\n")
        ok(f"{len(faltando)} variável(is) acrescentada(s) ao .env.example")


# ------------------------------------------------------------- integrações
def processar_integracoes(modulo: str, raiz: Path) -> None:
    titulo(f"{modulo}: IPs, portas e URLs escritos no código")
    vistos: set[tuple[str, str]] = set()
    linhas = []
    for p in arquivos(raiz, (".py", ".html", ".js")):
        for n, linha in enumerate(ler(p).splitlines(), 1):
            if linha.lstrip().startswith("#"):
                continue
            for rx, tipo in ((RE_URL, "url"), (RE_IP, "ip"), (RE_PORTA, "porta")):
                for valor in rx.findall(linha):
                    if tipo == "ip" and valor.startswith(("0.", "255.")):
                        continue
                    if tipo == "url" and URL_DOCS.search(valor):
                        continue
                    if (tipo, valor) in vistos:
                        continue
                    vistos.add((tipo, valor))
                    linhas.append(f"    {tipo:5} {valor:40} {p.relative_to(raiz)}:{n}")
    if linhas:
        print("\n".join(linhas[:40]))
        if len(linhas) > 40:
            print(f"    ... e mais {len(linhas) - 40}")
        print("    -> se algum destes muda entre ambientes, leve-o para o .env.example")
    else:
        ok("nenhum endereço fixo encontrado")


# ------------------------------------------------------------- segredos
def arquivos_do_commit() -> list[Path]:
    try:
        r = subprocess.run(["git", "-C", str(REPO), "ls-files", "-co", "--exclude-standard", "-z"],
                           capture_output=True, text=True, check=True)
        return [REPO / x for x in r.stdout.split("\0") if x]
    except (OSError, subprocess.SubprocessError):
        aviso("git indisponível: varrendo todos os arquivos (sem considerar o .gitignore)")
        return [p for p in REPO.rglob("*") if p.is_file()
                and not PULAR_DIRS.intersection(p.relative_to(REPO).parts)]


def esta_ignorado(rel: str) -> bool:
    try:
        r = subprocess.run(["git", "-C", str(REPO), "check-ignore", "-q", rel], capture_output=True)
    except OSError:
        return False
    return r.returncode == 0


def processar_segredos() -> None:
    titulo("Repositório: segredos e arquivos proibidos (o que o 'git add -A' levaria)")
    lista = arquivos_do_commit()
    print(f"    {len(lista)} arquivo(s) entrariam no commit")
    for p in lista:
        if not p.exists() or p.resolve() == ESTE_ARQUIVO:
            continue
        rel = p.relative_to(REPO).as_posix()
        if ARQ_PROIBIDOS.search(p.name):
            erro(f"{rel}: tipo de arquivo que não deve ir ao GitHub (confira o .gitignore)")
            continue
        tamanho = p.stat().st_size
        if tamanho > LIMITE_MB * 1024 * 1024:
            erro(f"{rel}: {tamanho // (1024 * 1024)} MB (o GitHub recusa arquivos acima de 100 MB)")
            continue
        if tamanho > 2 * 1024 * 1024:
            continue
        dados = p.read_bytes()
        if b"\0" in dados[:4096]:
            continue
        if p.suffix == ".sh" and b"\r\n" in dados:
            aviso(f"{rel}: finais de linha CRLF (rode: sed -i 's/\\r$//' '{rel}')")
        texto = dados.decode("utf-8", errors="replace")
        for n, linha in enumerate(texto.splitlines(), 1):
            if p.name == ".env.example":
                m = re.match(r"^\s*(\w*(?:SECRET|TOKEN|PASS|SENHA|KEY)\w*)\s*=\s*(\S+)", linha, re.I)
                if m and not PLACEHOLDER.search(m.group(2)):
                    erro(f"{rel}:{n}: {m.group(1)} tem valor que parece real ({mascarar(m.group(2))})")
                continue
            for nome, rx in SEGREDOS:
                m = rx.search(linha)
                if not m:
                    continue
                valor = m.group(1) if m.groups() else ""
                if valor and PLACEHOLDER.search(valor):
                    continue
                if nome == "senha ou token fixo" and ("environ" in linha or "getenv" in linha):
                    continue
                erro(f"{rel}:{n}: {nome} ({mascarar(valor) if valor else 'bloco encontrado'})")
                break

    titulo("Repositório: arquivos que precisam estar versionados")
    logs = [p for p in arquivos(REPO / "meu_projeto_django", ("logs.html",)) if p.name == "logs.html"]
    if not logs:
        aviso("logs.html não encontrado em meu_projeto_django/")
    for p in logs:
        rel = p.relative_to(REPO).as_posix()
        if esta_ignorado(rel):
            erro(f"{rel} está sendo ignorado pelo .gitignore")
        else:
            ok(f"{rel} será versionado")
    for modulo in MODULOS:
        exemplo = REPO / modulo / ".env.example"
        if not exemplo.exists():
            erro(f"{modulo}/.env.example não existe")
        elif esta_ignorado(exemplo.relative_to(REPO).as_posix()):
            erro(f"{modulo}/.env.example está sendo ignorado")
        if (REPO / modulo / ".env").exists() and not esta_ignorado(f"{modulo}/.env"):
            erro(f"{modulo}/.env NÃO está ignorado - o segredo iria para o GitHub")


# ------------------------------------------------------------- principal
def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--escrever", action="store_true",
                    help="grava requirements.txt e acrescenta variáveis faltantes ao .env.example")
    ap.add_argument("--origem", type=Path,
                    help="pasta original do projeto, para usar o venv de lá")
    args = ap.parse_args()
    origem = args.origem.expanduser().resolve() if args.origem else None

    print(f"Repositório: {REPO}")
    for modulo in MODULOS:
        raiz = REPO / modulo
        if not raiz.is_dir():
            titulo(modulo)
            erro(f"pasta '{modulo}' não encontrada na raiz do repositório")
            continue
        processar_requirements(modulo, raiz, origem, args.escrever)
        processar_env(modulo, raiz, args.escrever)
        processar_integracoes(modulo, raiz)
    processar_segredos()

    titulo("Resumo")
    print(f"  {len(erros)} erro(s), {len(avisos)} aviso(s)")
    if erros:
        print("  \033[31mCorrija os erros antes do commit.\033[0m")
        return 1
    print("  \033[32mPronto para revisar com 'git status' e fazer o commit.\033[0m")
    return 0


if __name__ == "__main__":
    sys.exit(main())
