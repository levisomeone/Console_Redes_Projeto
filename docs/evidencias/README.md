# Evidências

Resultados de testes e capturas que comprovam os requisitos de [rastreabilidade.md](../rastreabilidade.md).

## Convenções

- **Nome do arquivo:** `<ID do requisito>_<AAAAMMDD>.<ext>`, por exemplo `RF-DNS-04_20261216.png` ou `RF-DHCP-02_20261216.txt`.
- **Formato:** saída de terminal em `.txt` (com o comando e a saída); telas do painel em `.png`.
- **Sem segredos:** antes de salvar, remova senhas, tokens e chaves. Um IP do laboratório pode aparecer; um segredo não.
- **Commit:** anote na tabela abaixo o commit em execução (`git rev-parse --short HEAD`).
- **Pacotes de integridade:** os gerados pelo painel ficam em `vdi-drift-service/evidence/` e também contam como evidência (RF-DRF-03).

## Como gerar as evidências básicas (no servidor, na raiz do clone)

```bash
D=docs/evidencias; H=$(date +%Y%m%d)
sudo bash infra/scripts/healthcheck.sh | sed 's/\x1b\[[0-9;]*m//g'   > $D/RNF-01_$H.txt
dig @192.168.100.10 site.empresa.test                                > $D/RF-DNS-01_$H.txt
dig @192.168.100.10 -x 192.168.100.10                                > $D/RF-DNS-02_$H.txt
dig @192.168.100.10 empresa.test MX                                  > $D/RF-DNS-03_$H.txt
sudo runuser -u _kea -- kea-dhcp4 -t /etc/kea/kea-dhcp4.conf        > $D/RF-DHCP-01_$H.txt 2>&1
sudo cat /var/lib/kea/kea-leases4.csv                                > $D/RF-DHCP-04_$H.txt
python3 infra/scripts/preparar_modulos.py | sed 's/\x1b\[[0-9;]*m//g' > $D/RNF-02_$H.txt
sudo -l -U "$USER"                                                   > $D/RNF-03_$H.txt
sqlite3 -header vdi-backend/vdi_lab.db \
  "SELECT created_at, actor, action, vm_name, detail FROM audit_log ORDER BY id" > $D/RF-VDI-01_$H.txt
sqlite3 -header vdi-drift-service/drift.db \
  "SELECT created_at, target_name, status, detail FROM drift_events ORDER BY id" > $D/RF-DRF-02_$H.txt
```

No cliente Ubuntu: `ip -br addr; resolvectl status` → `RF-DHCP-02_<data>.txt`.

## Registro

| Data | Requisito | Arquivo | Commit | Resultado |
|---|---|---|---|---|
| | | | | |
