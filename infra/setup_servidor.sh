#!/usr/bin/env bash
# =====================================================================
# infra/setup_servidor.sh - prepara o servidor do Console Redes
# Alvo: Debian 13 "trixie" (VM "Debianuse"), onde roda TUDO: BIND9, Kea,
# Apache, vsftpd, Postfix, Dovecot e o painel Django com os módulos
# vdi-backend e vdi-drift-service.
#
# Uso (na raiz do clone, a partir do SEU usuário, com sudo):
#   sudo bash infra/setup_servidor.sh             pacotes + venv (padrão)
#   sudo bash infra/setup_servidor.sh --tudo      todas as etapas
#   sudo bash infra/setup_servidor.sh --dns-dhcp --sudoers   só as etapas pedidas
#
# Etapas:
#   --pacotes    apt: bind9, kea-dhcp4-server, python3-venv, sqlite3, utilitários
#   --servicos   apt + modelos de infra/servicos: apache2, vsftpd, postfix,
#                dovecot-imapd, openssh-server (abas Arquivos, E-mail, SSH, Logs)
#   --dns-dhcp   instala os modelos de infra/bind9 e infra/kea (com backup)
#   --venvs      venv único em meu_projeto_django/venv, requirements dos 3
#                módulos, .env, banco do vdi-backend, baseline do drift, migrate
#   --sudoers    instala /etc/sudoers.d/console-redes (validado com visudo)
#   --systemd    (opcional) unidade console-django.service, sobe no boot
#
# Variáveis opcionais:
#   SERVICE_USER   usuário que roda o painel (padrão: quem chamou o sudo)
#   LAB_INTERFACE  placa da rede "lab" usada pelo Kea (padrão: enp0s8)
#
# O script nunca apaga configuração: antes de sobrescrever, copia para
# /var/backups/console-redes/<data-hora>/.
# =====================================================================
set -Eeuo pipefail

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
DJANGO_DIR="$REPO_DIR/meu_projeto_django"
BACKEND_DIR="$REPO_DIR/vdi-backend"
DRIFT_DIR="$REPO_DIR/vdi-drift-service"
VENV="$DJANGO_DIR/venv"
SERVICE_USER="${SERVICE_USER:-${SUDO_USER:-}}"
LAB_INTERFACE="${LAB_INTERFACE:-enp0s8}"
BACKUP_RAIZ=/var/backups/console-redes
CARIMBO="$(date +%Y%m%d-%H%M%S)"

PACOTES_BASE=(
  bind9 bind9-utils bind9-dnsutils
  kea-dhcp4-server
  python3 python3-venv python3-pip
  sqlite3 git curl jq iproute2 sudo ca-certificates
)
PACOTES_SERVICOS=(apache2 vsftpd postfix dovecot-imapd openssh-server)

cor()   { printf '\033[%sm%s\033[0m\n' "$1" "$2"; }
info()  { cor "1;34" "==> $*"; }
ok()    { cor "1;32" "[ok] $*"; }
aviso() { cor "1;33" "[aviso] $*"; }
erro()  { cor "1;31" "[erro] $*" >&2; exit 1; }
trap 'cor "1;31" "[erro] falha na linha $LINENO: $BASH_COMMAND" >&2' ERR

uso() { sed -n '3,29p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'; exit 0; }

escapar_sed() { printf '%s' "$1" | sed -e 's/[\\&|]/\\&/g'; }

como_usuario() { sudo -u "$SERVICE_USER" -H -- "$@"; }

# Copia um arquivo ou pasta para o backup desta execução (se existir).
guardar() {
  local alvo="$1" dest="$BACKUP_RAIZ/$CARIMBO"
  [[ -e "$alvo" ]] || return 0
  install -d -m 0750 "$dest"
  cp -a --parents "$alvo" "$dest/"
}

# ---------------------------------------------------------------------
verificar_root() {
  [[ $EUID -eq 0 ]] || erro "rode com sudo: sudo bash infra/setup_servidor.sh"
}

verificar_usuario() {
  [[ -n "$SERVICE_USER" ]] || erro "defina SERVICE_USER (ex.: sudo SERVICE_USER=aluno bash infra/setup_servidor.sh)"
  [[ "$SERVICE_USER" != "root" ]] || erro "o painel não deve rodar como root; chame o sudo a partir do seu usuário"
  id "$SERVICE_USER" >/dev/null 2>&1 || erro "usuário '$SERVICE_USER' não existe"
}

verificar_so() {
  # shellcheck disable=SC1091
  . /etc/os-release
  case "${ID:-}" in
    debian) ok "sistema: ${PRETTY_NAME:-$ID}" ;;
    *) aviso "sistema não testado: ${PRETTY_NAME:-desconhecido} (o projeto foi feito em Debian 13)" ;;
  esac
}

apt_instalar() {
  export DEBIAN_FRONTEND=noninteractive
  if ! apt-get update; then
    erro "apt-get update falhou. Confira a internet da placa NAT (enp0s3) - veja docs/infraestrutura.md."
  fi
  apt-get install -y --no-install-recommends "$@"
}

# ---------------------------------------------------------------------
instalar_pacotes() {
  info "Pacotes base"
  apt_instalar "${PACOTES_BASE[@]}"
  ok "instalados: ${PACOTES_BASE[*]}"
}

instalar_servicos() {
  info "Serviços usados pelas abas do painel: ${PACOTES_SERVICOS[*]}"
  # Postfix sem perguntas: só entrega local, domínio empresa.test.
  echo "postfix postfix/main_mailer_type select Local only" | debconf-set-selections
  echo "postfix postfix/mailname string empresa.test" | debconf-set-selections
  apt_instalar "${PACOTES_SERVICOS[@]}"

  local s="$REPO_DIR/infra/servicos"

  # vsftpd: usuário local entra direto em /var/www/html (aba Arquivos).
  guardar /etc/vsftpd.conf
  guardar /etc/vsftpd.user_list
  install -m 0644 "$s/vsftpd.conf.example" /etc/vsftpd.conf
  sed "s|@SERVICE_USER@|$(escapar_sed "$SERVICE_USER")|g" "$s/vsftpd.user_list.example" > /etc/vsftpd.user_list
  chmod 0644 /etc/vsftpd.user_list
  ok "vsftpd configurado (usuário liberado: $SERVICE_USER)"

  # Apache publica /var/www/html; o usuário do painel precisa gravar lá via FTP.
  chown "$SERVICE_USER:www-data" /var/www/html
  chmod 0755 /var/www/html
  ok "/var/www/html pertence a $SERVICE_USER:www-data"

  # Postfix: parâmetros do servidor + tabela de clientes permitidos.
  guardar /etc/postfix/main.cf
  install -m 0644 "$s/postfix-clientes-n1.example" /etc/postfix/clientes-n1
  local linha
  while IFS= read -r linha; do
    [[ -z "$linha" || "$linha" == \#* ]] && continue
    postconf -e "$linha"
  done < "$s/postfix.postconf.example"
  ok "Postfix configurado (postconf -n para conferir)"

  # Dovecot: IMAP na rede lab, sem TLS (laboratório).
  guardar /etc/dovecot/conf.d
  install -m 0644 "$s/dovecot-99-laboratorio.conf.example" /etc/dovecot/conf.d/99-laboratorio.conf
  ok "Dovecot configurado (conf.d/99-laboratorio.conf)"

  systemctl enable apache2 vsftpd postfix dovecot ssh >/dev/null 2>&1 || true
  systemctl restart apache2 vsftpd postfix dovecot ssh
  ok "apache2, vsftpd, postfix, dovecot e ssh reiniciados"
  aviso "as abas SSH e Logs entram por SSH com senha no próprio servidor: mantenha PasswordAuthentication yes no sshd"
}

aplicar_dns_dhcp() {
  info "BIND9 e Kea a partir de infra/bind9 e infra/kea"
  guardar /etc/bind
  guardar /etc/kea
  [[ -d "$BACKUP_RAIZ/$CARIMBO" ]] && ok "backup das configurações atuais em $BACKUP_RAIZ/$CARIMBO"

  local b="$REPO_DIR/infra/bind9"
  install -m 0644 -o root -g bind "$b/named.conf.options.example" /etc/bind/named.conf.options
  install -m 0644 -o root -g bind "$b/named.conf.local.example"   /etc/bind/named.conf.local
  install -m 0644 -o root -g bind "$b/db.empresa.test.example"     /etc/bind/db.empresa.test
  install -m 0644 -o root -g bind "$b/db.192.168.100.example"      /etc/bind/db.192.168.100
  named-checkconf /etc/bind/named.conf
  named-checkzone empresa.test /etc/bind/db.empresa.test >/dev/null
  named-checkzone 100.168.192.in-addr.arpa /etc/bind/db.192.168.100 >/dev/null
  ok "BIND9 validado (named-checkconf / named-checkzone)"

  sed "s|\"enp0s8\"|\"$(escapar_sed "$LAB_INTERFACE")\"|" \
    "$REPO_DIR/infra/kea/kea-dhcp4.conf.example" > /etc/kea/kea-dhcp4.conf
  chown root:_kea /etc/kea/kea-dhcp4.conf
  chmod 0640 /etc/kea/kea-dhcp4.conf
  # Como root o AppArmor do Kea barra a leitura ("Unable to open file");
  # como _kea (dono do grupo do arquivo) a validação funciona.
  runuser -u _kea -- kea-dhcp4 -t /etc/kea/kea-dhcp4.conf >/dev/null
  ok "Kea validado (kea-dhcp4 -t), interface $LAB_INTERFACE"

  systemctl enable named kea-dhcp4-server >/dev/null 2>&1 || true
  systemctl restart named kea-dhcp4-server
  ok "named e kea-dhcp4-server reiniciados"
}

# Troca (ou acrescenta) CHAVE=valor no .env do Django.
definir_env() {
  local arq="$DJANGO_DIR/.env" chave="$1" valor="$2"
  if grep -q "^${chave}=" "$arq"; then
    sed -i "s|^${chave}=.*|${chave}=$(escapar_sed "$valor")|" "$arq"
  elif grep -q "^# *${chave}=" "$arq"; then
    sed -i "s|^# *${chave}=.*|${chave}=$(escapar_sed "$valor")|" "$arq"
  else
    printf '%s=%s\n' "$chave" "$valor" >> "$arq"
  fi
}

configurar_venvs() {
  info "Ambiente virtual único: $VENV"
  [[ -f "$DJANGO_DIR/manage.py" ]] || erro "não achei $DJANGO_DIR/manage.py"
  if [[ ! -x "$VENV/bin/python" ]]; then
    como_usuario python3 -m venv "$VENV"
  fi
  como_usuario "$VENV/bin/python" -m pip install --quiet --upgrade pip
  local req
  for req in "$DJANGO_DIR/requirements.txt" "$BACKEND_DIR/requirements.txt" "$DRIFT_DIR/requirements.txt"; do
    if [[ -f "$req" ]]; then
      como_usuario "$VENV/bin/python" -m pip install --quiet -r "$req"
      ok "dependências de ${req#"$REPO_DIR"/}"
    fi
  done

  info ".env do painel"
  if [[ ! -f "$DJANGO_DIR/.env" ]]; then
    install -m 0600 -o "$SERVICE_USER" -g "$(id -gn "$SERVICE_USER")" \
      "$DJANGO_DIR/.env.example" "$DJANGO_DIR/.env"
    definir_env DJANGO_SECRET_KEY "$(python3 -c 'import secrets; print(secrets.token_urlsafe(50))')"
    definir_env VDI_BACKEND_DIR "$BACKEND_DIR"
    definir_env VDI_DRIFT_DIR "$DRIFT_DIR"
    definir_env FTP_USER "$SERVICE_USER"
    definir_env MAIL_USER "$SERVICE_USER"
    definir_env SSH_USER "$SERVICE_USER"
    ok "criado $DJANGO_DIR/.env (chave secreta gerada, caminhos dos módulos preenchidos)"
    aviso "PREENCHA FTP_PASS, MAIL_PASS e SSH_PASS em $DJANGO_DIR/.env (senha do usuário $SERVICE_USER)"
  else
    ok ".env já existe - não foi alterado"
  fi

  info "Chave SSH do próprio servidor no known_hosts de $SERVICE_USER"
  # O painel recusa (RejectPolicy) servidor cuja chave não esteja registrada.
  local ssh_host
  ssh_host="$(sed -n 's/^SSH_HOST=//p' "$DJANGO_DIR/.env" | tail -n 1)"
  ssh_host="${ssh_host:-192.168.100.10}"
  if como_usuario ssh-keygen -F "$ssh_host" >/dev/null 2>&1; then
    ok "known_hosts já tem $ssh_host"
  elif como_usuario bash -c 'mkdir -p ~/.ssh && chmod 700 ~/.ssh && ssh-keyscan -H "$1" 2>/dev/null >> ~/.ssh/known_hosts && ssh-keygen -F "$1" >/dev/null' _ "$ssh_host"; then
    ok "chave de $ssh_host registrada em ~$SERVICE_USER/.ssh/known_hosts"
  else
    aviso "não consegui ler a chave de $ssh_host (sshd parado?); depois rode: ssh-keyscan -H $ssh_host >> ~/.ssh/known_hosts"
  fi

  info "vdi-backend: banco vdi_lab.db"
  if [[ ! -f "$BACKEND_DIR/vdi_lab.db" ]]; then
    # init_db.py cria o banco na pasta atual, por isso o cd.
    como_usuario bash -c 'cd "$1" && "$2" init_db.py' _ "$BACKEND_DIR" "$VENV/bin/python"
  else
    ok "vdi_lab.db já existe"
  fi

  info "vdi-drift-service: baseline inicial"
  if [[ ! -f "$DRIFT_DIR/drift.db" ]]; then
    como_usuario bash -c 'cd "$1" && "$2" -c "import drift_core; drift_core.create_baseline(actor=\"setup_servidor\")"' \
      _ "$DRIFT_DIR" "$VENV/bin/python"
    ok "baseline gravada em drift.db (hash SHA-256 de targets/*.conf)"
  else
    ok "drift.db já existe - baseline mantida"
  fi

  info "Django: migrações"
  como_usuario bash -c 'cd "$1" && venv/bin/python manage.py migrate --noinput' _ "$DJANGO_DIR"
  ok "migrações aplicadas (db.sqlite3)"
  aviso "crie os usuários do painel: cd $DJANGO_DIR && venv/bin/python manage.py createsuperuser (veja docs/operacao.md)"
}

instalar_sudoers() {
  info "Regras sudo do painel (sem senha, argumentos fixos)"
  [[ "$DJANGO_DIR" != *[[:space:]]* ]] || erro "o caminho '$DJANGO_DIR' tem espaço; clone o repositório numa pasta sem espaços"
  local tmp
  tmp="$(mktemp)"
  sed -e "s|@SERVICE_USER@|$(escapar_sed "$SERVICE_USER")|g" \
      -e "s|@DJANGO_DIR@|$(escapar_sed "$DJANGO_DIR")|g" \
      "$REPO_DIR/infra/sudoers/console-redes.example" > "$tmp"
  if ! visudo -cf "$tmp" >/dev/null; then
    rm -f "$tmp"
    erro "regra sudoers inválida; nada foi instalado"
  fi
  install -m 0440 -o root -g root "$tmp" /etc/sudoers.d/console-redes
  rm -f "$tmp"
  ok "/etc/sudoers.d/console-redes instalado (conferir: sudo -l -U $SERVICE_USER)"
  # O teste kea-dhcp4 -t do painel roda como o próprio usuário (sem sudo):
  # com AppArmor, nem o root consegue ler /etc/kea/kea-dhcp4.conf para testar.
  if getent group _kea >/dev/null; then
    usermod -aG _kea "$SERVICE_USER"
    ok "$SERVICE_USER no grupo _kea (vale a partir do próximo login ou reinício do painel)"
  else
    aviso "grupo _kea não existe (Kea não instalado?); rode de novo depois de --pacotes"
  fi
  local antigo
  for antigo in /etc/sudoers.d/django-bind /etc/sudoers.d/levisomeone-dhcp; do
    if [[ -e "$antigo" ]]; then
      aviso "$antigo ainda existe e libera comandos mais amplos; revise e remova à mão se não precisar mais"
    fi
  done
}

instalar_systemd() {
  info "Unidade console-django.service (opcional)"
  sed -e "s|@SERVICE_USER@|$(escapar_sed "$SERVICE_USER")|g" \
      -e "s|@SERVICE_GROUP@|$(escapar_sed "$(id -gn "$SERVICE_USER")")|g" \
      -e "s|@DJANGO_DIR@|$(escapar_sed "$DJANGO_DIR")|g" \
      "$REPO_DIR/infra/systemd/console-django.service" > /etc/systemd/system/console-django.service
  chmod 0644 /etc/systemd/system/console-django.service
  systemctl daemon-reload
  systemctl enable console-django.service
  ok "console-django habilitado (inicie com: sudo systemctl start console-django)"
}

resumo() {
  cat <<EOF

$(cor "1;32" "Concluído.")
Próximos passos (detalhes em README.md, "Ordem de inicialização"):
  1. Senhas no .env:     nano $DJANGO_DIR/.env   (FTP_PASS, MAIL_PASS, SSH_PASS)
  2. Usuários do painel: cd $DJANGO_DIR && venv/bin/python manage.py createsuperuser
  3. Serviços:           sudo systemctl status named kea-dhcp4-server apache2 vsftpd postfix dovecot ssh
  4. Painel:             cd $DJANGO_DIR && venv/bin/python manage.py runserver 0.0.0.0:8000
                         (ou: sudo systemctl start console-django, se usou --systemd)
  5. Verificação:        bash infra/scripts/healthcheck.sh
Painel no Windows: http://localhost:8000 (encaminhamento do VS Code) ou http://192.168.56.10:8000
EOF
}

main() {
  local pacotes=0 servicos=0 dnsdhcp=0 venvs=0 sudoers=0 systemd=0 arg
  if [[ $# -eq 0 ]]; then pacotes=1; venvs=1; fi
  for arg in "$@"; do
    case "$arg" in
      --pacotes)  pacotes=1 ;;
      --servicos) servicos=1 ;;
      --dns-dhcp) dnsdhcp=1 ;;
      --venvs)    venvs=1 ;;
      --sudoers)  sudoers=1 ;;
      --systemd)  systemd=1 ;;
      --tudo)     pacotes=1; servicos=1; dnsdhcp=1; venvs=1; sudoers=1; systemd=1 ;;
      -h|--help)  uso ;;
      *)          erro "opção desconhecida: $arg (use --help)" ;;
    esac
  done

  verificar_root
  verificar_so
  verificar_usuario
  info "repositório: $REPO_DIR  |  usuário do painel: $SERVICE_USER"

  # Ordem: sistema -> serviços de rede -> módulos Python -> privilégios -> boot
  if (( pacotes ));  then instalar_pacotes;  fi
  if (( servicos )); then instalar_servicos; fi
  if (( dnsdhcp ));  then aplicar_dns_dhcp;  fi
  if (( venvs ));    then configurar_venvs;  fi
  if (( sudoers ));  then instalar_sudoers;  fi
  if (( systemd ));  then instalar_systemd;  fi
  resumo
}

main "$@"
