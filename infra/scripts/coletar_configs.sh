#!/usr/bin/env bash
# =====================================================================
# infra/scripts/coletar_configs.sh - salva as configurações REAIS do
# servidor em infra/coletado/<host>/, sem segredos, para versionar.
#
# Uso (no Debian, na raiz do repositório):  sudo bash infra/scripts/coletar_configs.sh
# Depois revise:  git diff --stat && git status infra/coletado
# Os modelos em infra/bind9, infra/kea etc. são o "como deveria ser";
# infra/coletado/ é o "como está" no dia da coleta (evidência).
# =====================================================================
set -Eeuo pipefail

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
[[ $EUID -eq 0 ]] || { echo "rode com sudo"; exit 1; }
DONO="${SUDO_USER:-root}"
DEST="$REPO_DIR/infra/coletado/$(hostname -s)"
mkdir -p "$DEST"/{bind,kea,rede,servicos,systemd,sudoers}

# Copia removendo segredos: chaves TSIG, senhas, tokens e PSK de Wi-Fi.
copiar() { # <arquivo> <pasta destino>
  [[ -f "$1" ]] || return 0
  sed -E \
    -e 's/(secret[[:space:]]+")[^"]+(")/\1REMOVIDO\2/g' \
    -e 's/("[A-Za-z_-]*(password|passwd|token|secret)[A-Za-z_-]*"[[:space:]]*:[[:space:]]*")[^"]*(")/\1REMOVIDO\3/Ig' \
    -e 's/^([[:space:]]*(psk|password|wpa-psk)[[:space:]]*[=[:space:]][[:space:]]*).*/\1REMOVIDO/I' \
    "$1" > "$2/$(basename "$1")"
  echo "  + $1"
}

echo "== BIND9"
for f in /etc/bind/named.conf /etc/bind/named.conf.options /etc/bind/named.conf.local; do
  copiar "$f" "$DEST/bind"
done
if [[ -f /etc/bind/named.conf.local ]]; then
  grep -hoE 'file[[:space:]]+"[^"]+"' /etc/bind/named.conf.local | sed -E 's/.*"(.*)"/\1/' |
  while read -r zona; do
    [[ "$zona" == /* ]] || zona="/var/cache/bind/$zona"
    copiar "$zona" "$DEST/bind"
  done
fi

echo "== Kea"
copiar /etc/kea/kea-dhcp4.conf "$DEST/kea"

echo "== Serviços das abas Arquivos e E-mail"
copiar /etc/vsftpd.conf "$DEST/servicos"
copiar /etc/vsftpd.user_list "$DEST/servicos"
copiar /etc/postfix/clientes-n1 "$DEST/servicos"
copiar /etc/dovecot/conf.d/99-laboratorio.conf "$DEST/servicos"
if command -v postconf >/dev/null; then
  postconf -n | grep -viE 'password|secret' > "$DEST/servicos/postconf-n.txt"
  echo "  + postconf -n"
fi
ls /etc/apache2/sites-enabled > "$DEST/servicos/apache-sites-enabled.txt" 2>/dev/null || true

echo "== Rede"
copiar /etc/network/interfaces "$DEST/rede"
for f in /etc/network/interfaces.d/* /etc/netplan/*.yaml /etc/NetworkManager/system-connections/*.nmconnection; do
  [[ -e "$f" ]] && copiar "$f" "$DEST/rede"
done
ip -br addr > "$DEST/rede/enderecos.txt"
ip route > "$DEST/rede/rotas.txt"
echo "  + ip -br addr / ip route"

echo "== systemd e sudoers"
for f in /etc/systemd/system/*.service; do
  [[ -e "$f" ]] || continue
  if grep -qE 'console-django|console-redes|meu_projeto_django' "$f"; then copiar "$f" "$DEST/systemd"; fi
done
for f in /etc/sudoers.d/*; do
  [[ -e "$f" ]] || continue
  if grep -qE 'kea|named|bind|journalctl|install|console-redes' "$f"; then copiar "$f" "$DEST/sudoers"; fi
done

echo "== Versões"
{
  echo "coleta: $(date -Iseconds)"
  echo "sistema: $(. /etc/os-release && echo "$PRETTY_NAME")"
  echo "kernel: $(uname -r)"
  echo "bind: $(named -v 2>/dev/null || echo 'não instalado')"
  echo "kea: $(kea-dhcp4 -V 2>/dev/null | head -n1 || echo 'não instalado')"
  echo "python: $(python3 --version 2>&1)"
  dpkg-query -W -f='${Package} ${Version}\n' apache2 vsftpd postfix dovecot-imapd openssh-server 2>/dev/null
  echo "commit do repositório: $(git -C "$REPO_DIR" rev-parse --short HEAD 2>/dev/null || echo '-')"
} > "$DEST/versoes.txt"
cat "$DEST/versoes.txt" | sed 's/^/  /'

chown -R "$DONO": "$REPO_DIR/infra/coletado"
echo
echo "Coletado em: $DEST"
echo "Revise antes do commit (procure por segredos que o filtro não pegou):"
echo "  python3 infra/scripts/preparar_modulos.py && git status infra/coletado"
