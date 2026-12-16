#!/usr/bin/env bash
# =====================================================================
# infra/scripts/healthcheck.sh - confere se o servidor do Console Redes está de pé
# Uso (no Debian, na raiz do clone):
#   bash infra/scripts/healthcheck.sh          checagens sem root
#   sudo bash infra/scripts/healthcheck.sh     inclui named-checkconf e kea-dhcp4 -t
# Só lê: não muda nada no sistema. Sai com código 1 se algum item obrigatório falhar.
# =====================================================================
set -uo pipefail

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
DJANGO_DIR="$REPO_DIR/meu_projeto_django"
DNS_IP=192.168.100.10
ZONA=empresa.test
falhas=0

linha() { printf '  %-44s %b\n' "$1" "$2"; }
passa() { linha "$1" "\033[32mOK\033[0m${2:+  ($2)}"; }
falha() { linha "$1" "\033[31mFALHA\033[0m${2:+  ($2)}"; falhas=$((falhas + 1)); }
alerta(){ linha "$1" "\033[33mAVISO\033[0m${2:+  ($2)}"; }

[[ $EUID -eq 0 ]] || echo "(dica: com sudo também valida named-checkconf e kea-dhcp4 -t)"
echo "Console Redes - verificação em $(date '+%d/%m/%Y %H:%M:%S') no host $(hostname)"

echo; echo "== 1. Serviços do sistema (sobem antes do painel)"
for s in named kea-dhcp4-server apache2 vsftpd postfix dovecot ssh; do
  estado="$(systemctl is-active "$s" 2>/dev/null)"
  if [[ "$estado" == "active" ]]; then passa "$s"; else falha "$s" "${estado:-desconhecido}"; fi
done

echo; echo "== 2. Portas"
testar_porta() { # rótulo proto porta
  local flag=-ltn
  [[ "$2" == udp ]] && flag=-lun
  if ss "$flag" 2>/dev/null | awk '{print $4}' | grep -qE "[:.]$3\$"; then passa "$1 ($3/$2)"
  else falha "$1 ($3/$2)" "ninguém escutando"; fi
}
testar_porta "DNS (named)"        udp 53
testar_porta "DHCP (Kea)"         udp 67
testar_porta "FTP (vsftpd)"       tcp 21
testar_porta "SSH"                tcp 22
testar_porta "SMTP (Postfix)"     tcp 25
testar_porta "HTTP (Apache)"      tcp 80
testar_porta "IMAP (Dovecot)"     tcp 143

echo; echo "== 3. Configuração de DNS e DHCP"
if [[ $EUID -eq 0 ]]; then
  if named-checkconf /etc/bind/named.conf >/dev/null 2>&1; then passa "named-checkconf"; else falha "named-checkconf"; fi
else
  alerta "named-checkconf" "pulado (rode com sudo)"
fi
# Kea: como root o AppArmor barra a leitura do arquivo; valida como _kea
# (ou como o próprio usuário, se ele estiver no grupo _kea).
if [[ $EUID -eq 0 ]]; then kea_teste=(runuser -u _kea -- kea-dhcp4 -t /etc/kea/kea-dhcp4.conf)
else kea_teste=(kea-dhcp4 -t /etc/kea/kea-dhcp4.conf); fi
if [[ $EUID -ne 0 ]] && ! id -nG | grep -qw _kea; then
  alerta "kea-dhcp4 -t" "pulado (rode com sudo ou entre no grupo _kea)"
elif "${kea_teste[@]}" >/dev/null 2>&1; then passa "kea-dhcp4 -t"
else falha "kea-dhcp4 -t"; fi

echo; echo "== 4. Resolução DNS ($ZONA em $DNS_IP)"
for nome in ns1 site correio console; do
  r="$(dig +short +time=2 +tries=1 @"$DNS_IP" "$nome.$ZONA" A 2>/dev/null | head -n1)"
  if [[ -n "$r" ]]; then passa "$nome.$ZONA" "$r"; else falha "$nome.$ZONA" "sem resposta"; fi
done
r="$(dig +short +time=2 +tries=1 @"$DNS_IP" "$ZONA" MX 2>/dev/null | head -n1)"
if [[ -n "$r" ]]; then passa "MX $ZONA" "$r"; else falha "MX $ZONA" "sem resposta"; fi
r="$(dig +short +time=2 +tries=1 @"$DNS_IP" -x "$DNS_IP" 2>/dev/null | head -n1)"
if [[ -n "$r" ]]; then passa "reverso $DNS_IP" "$r"; else falha "reverso $DNS_IP" "sem PTR"; fi

echo; echo "== 5. DHCP"
LEASES=/var/lib/kea/kea-leases4.csv
if [[ -r "$LEASES" ]]; then
  n="$(tail -n +2 "$LEASES" | awk -F, '{print $1}' | sort -u | grep -c . || true)"
  passa "concessões registradas" "$n IP(s) distintos"
else
  alerta "concessões registradas" "$LEASES ilegível (normal sem root)"
fi

echo; echo "== 6. Módulos do projeto"
if [[ -f "$DJANGO_DIR/.env" ]]; then passa "meu_projeto_django/.env"; else falha "meu_projeto_django/.env" "copie de .env.example"; fi
if [[ -x "$DJANGO_DIR/venv/bin/python" ]]; then passa "venv do painel"; else falha "venv do painel" "rode setup_servidor.sh --venvs"; fi
if [[ -f "$DJANGO_DIR/db.sqlite3" ]]; then passa "db.sqlite3 (usuários do painel)"; else falha "db.sqlite3" "rode manage.py migrate"; fi
if [[ -f "$REPO_DIR/vdi-backend/vdi_lab.db" ]]; then passa "vdi-backend/vdi_lab.db"
else alerta "vdi-backend/vdi_lab.db" "rode init_db.py (ou VDI_DB_PATH aponta para outro lugar)"; fi
if [[ -f "$REPO_DIR/vdi-drift-service/drift.db" ]]; then passa "vdi-drift-service/drift.db (baseline)"
else alerta "vdi-drift-service/drift.db" "sem baseline: gere na aba Integridade"; fi

echo; echo "== 7. Painel web"
cod="$(curl -s -o /dev/null -w '%{http_code}' --max-time 5 "http://127.0.0.1:8000/login/" 2>/dev/null)"
if [[ "$cod" =~ ^[23][0-9][0-9]$ ]]; then passa "Django http://127.0.0.1:8000/login/" "HTTP $cod"
else falha "Django http://127.0.0.1:8000/login/" "${cod:-sem resposta} - o runserver está rodando?"; fi
cod="$(curl -s -o /dev/null -w '%{http_code}' --max-time 5 "http://127.0.0.1/" 2>/dev/null)"
if [[ "$cod" =~ ^[23][0-9][0-9]$ ]]; then passa "Apache http://127.0.0.1/" "HTTP $cod"
else falha "Apache http://127.0.0.1/" "${cod:-sem resposta}"; fi

echo; echo "== 8. Rede"
for ip in 192.168.100.10 192.168.56.10; do
  if ip -br addr 2>/dev/null | grep -q "$ip/"; then passa "endereço $ip"; else falha "endereço $ip"; fi
done
if ip route 2>/dev/null | grep -q '^default'; then passa "rota padrão (internet pela NAT)"
else alerta "rota padrão" "sem internet: apt não funciona (enp0s3 desligada?)"; fi
if ping -c1 -W1 192.168.56.1 >/dev/null 2>&1; then passa "host Windows 192.168.56.1"
else alerta "host Windows 192.168.56.1" "sem ping (o firewall do Windows pode bloquear ICMP)"; fi

echo
if (( falhas == 0 )); then
  echo -e "\033[32mTudo certo.\033[0m"
else
  echo -e "\033[31m$falhas item(ns) com falha.\033[0m Veja docs/operacao.md, seção Diagnóstico."
fi
exit $(( falhas > 0 ))
