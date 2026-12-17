# Rastreabilidade

Rastreabilidade aqui tem quatro sentidos, cada um com uma seção:

1. **Requisitos:** cada funcionalidade liga-se ao código que a implementa, a uma forma de verificar e a uma evidência.
2. **Operação:** cada ação no ambiente responde a *quem, o quê, quando, onde e com que resultado*, e mostra onde isso fica gravado.
3. **Configuração:** o estado aprovado do servidor está versionado em `infra/` e pode ser comparado com o estado real.
4. **Versão:** cada entrega e cada evidência apontam para um commit.

## 1. Matriz de requisitos

Convenção de IDs: `RF` = requisito funcional, `RNF` = requisito não funcional. As evidências ficam em [evidencias/](evidencias/README.md), com o nome `<ID>_<AAAAMMDD>.<ext>`.

### DNS

| ID | Requisito | Implementação | Como verificar |
|---|---|---|---|
| RF-DNS-01 | Resolver os nomes da zona `empresa.test` | `infra/bind9/named.conf.local.example`, `db.empresa.test.example` | `dig @192.168.100.10 site.empresa.test +short` → `192.168.100.10` |
| RF-DNS-02 | Resolução reversa da rede `lab` | `infra/bind9/db.192.168.100.example` | `dig @192.168.100.10 -x 192.168.100.10 +short` → `ns1.empresa.test.` |
| RF-DNS-03 | MX para o servidor de e-mail | `db.empresa.test.example` (`MX 10 correio`) | `dig @192.168.100.10 empresa.test MX +short` |
| RF-DNS-04 | Criar, editar e remover registros pelo painel, com serial incrementado e validação antes de aplicar | `dns_manager/bind_service.py` (`validate_record`, `bump_serial_in_header`, `commit_zone_text`) | criar `teste A 192.168.100.30` na aba DNS; `dig teste.empresa.test`; serial maior |
| RF-DNS-05 | Backup antes de cada alteração e restauração pelo painel | `bind_service.py` (`make_backup`, `restore_backup`) | arquivo novo em `dns_backup/`; restaurar e conferir o `dig` |
| RF-DNS-06 | Responder só à rede do laboratório, sem recursão | `named.conf.options.example` (`allow-query { rede_lab; }`, `recursion no`) | consulta de fora da `lab` é recusada; `dig debian.org @192.168.100.10` → `REFUSED` |

### DHCP

| ID | Requisito | Implementação | Como verificar |
|---|---|---|---|
| RF-DHCP-01 | Entregar IP, DNS e domínio aos clientes da `lab` | `infra/kea/kea-dhcp4.conf.example` | cliente sem reserva recebe IP em `.100–.150`, DNS `192.168.100.10`, domínio `empresa.test` |
| RF-DHCP-02 | Reservas por MAC | `kea-dhcp4.conf.example` (`reservations`), `kea_service.py` (`save_reservation`) | `Ubuntuuser` recebe `192.168.100.20` |
| RF-DHCP-03 | Gerenciar reservas pelo painel com validação, backup e volta automática | `kea_service.py` (`validate_reservation_input`, `create_backup`, `_write_and_apply_config`) | criar reserva na aba DHCP; arquivo novo em `dhcp_backup/` |
| RF-DHCP-04 | Mostrar concessões ativas e log do Kea | `kea_service.py` (`read_leases`, `read_recent_logs`) | concessão do cliente aparece na aba DHCP |

### Serviços web e e-mail

| ID | Requisito | Implementação | Como verificar |
|---|---|---|---|
| RF-WEB-01 | Publicar arquivos no site por FTP pelo painel | `core/views.py` (`arquivos_view`), `infra/servicos/vsftpd.conf.example` | enviar arquivo na aba Arquivos; `curl http://site.empresa.test/<arquivo>` |
| RF-MAIL-01 | Enviar e ler e-mail pelo painel | `core/views.py` (`email_view`, `ler_email_view`), `infra/servicos/postfix*`, `dovecot-99-laboratorio.conf.example` | enviar para o próprio usuário e abrir na aba E-mail |
| RF-SSH-01 | Alterar o hostname do servidor (só admin) | `core/views.py` (`ssh_view`, `verificar_acesso_ssh`) | `hostname` no servidor; operador é bloqueado |
| RF-LOG-01 | Exibir logs técnicos dos serviços | `templates/logs.html`, `core/views.py` (`api_logs_tecnicos_json`) | aba Logs mostra apache2, postfix, ssh e sistema |
| RF-MON-01 | Painel com uso de recursos e estado das portas | `core/views.py` (`api_system_stats`, `check_service_port`) | Dashboard e `/api/stats/` |

### Labs (VDI)

| ID | Requisito | Implementação | Como verificar |
|---|---|---|---|
| RF-VDI-01 | Admissão com idempotência por `operation_id` | `vdi-backend/admission.py` (`admit_request`) | repetir o mesmo `operation_id` → evento `idempotent_replay`, sem nova reserva |
| RF-VDI-02 | Cota por usuário e capacidade do pool (2 VMs, 2 vCPUs, 6 GB) | `admission.py` (`user_quotas`, `POOL_LIMITS`) | pedido acima do limite → `quota_exceeded` ou `capacity_exceeded` |
| RF-VDI-03 | Perfis fechados (`1vcpu-2gb`, `2vcpu-4gb`) | `admission.py` (`PROFILES`), `infra/windows/vdi_agent.py` (`PROFILES`) | perfil inválido é recusado nos dois |
| RF-VDI-04 | Só o dono (ou admin) opera a instância | `provisioner.py` (`authorize_owner`, `prepare_provisioning`) | outro usuário tenta → `auth_denied` na auditoria |
| RF-VDI-05 | Reconciliar o estado registrado com as VMs realmente ligadas | `provisioner.py` (`reconcile_state`) | **Reconciliar Agora** → evento `reconciled` |
| RF-VDI-06 | Clonar, configurar, ligar e excluir VMs com proteção das VMs de infraestrutura | `infra/windows/vdi_agent.py` (`PROTECTED_VMS`, `NAME_RE`, `delete_vm --uuid`) | `delete Debianuse` recusado; UUID errado recusado |
| RF-VDI-07 | Identidade única por instância (machine-id, chaves SSH, hostname) | `docs/vdi/politica-imagem-base.md` | `cat /etc/machine-id` e `hostname` diferentes em duas instâncias |

### Integridade (drift)

| ID | Requisito | Implementação | Como verificar |
|---|---|---|---|
| RF-DRF-01 | Registrar baseline SHA-256 dos arquivos monitorados | `vdi-drift-service/drift_core.py` (`create_baseline`) | botão **Registrar / Atualizar Baseline** → `baseline_recorded` |
| RF-DRF-02 | Detectar alteração ou remoção de um arquivo monitorado | `drift_core.py` (`check_drift`) | editar `targets/lab_config.conf` → `drift_detected`; restaurar → `ok` |
| RF-DRF-03 | Gerar pacote de evidência com manifesto de hashes | `drift_core.py` (`build_evidence_bundle`) | `evidence/evidence_<data>.tar.gz` com `manifest.json` |
| RF-DRF-04 | Verificar a integridade de um pacote de evidência | `drift_core.py` (`verify_evidence_bundle`) | **Verificar Pacote** → todos os hashes conferem |

### Requisitos não funcionais

| ID | Requisito | Implementação | Como verificar |
|---|---|---|---|
| RNF-01 | Instalação reprodutível a partir do repositório | `infra/setup_servidor.sh`, modelos em `infra/` | servidor limpo + `--tudo` + `healthcheck.sh` sem falhas |
| RNF-02 | Nenhum segredo no Git | `.gitignore`, `.env.example`, `infra/scripts/preparar_modulos.py` | `python3 infra/scripts/preparar_modulos.py` → `0 erro(s)` |
| RNF-03 | Privilégio mínimo para alterar DNS e DHCP | `infra/sudoers/console-redes.example` | `sudo -l -U <usuario>` lista só os comandos exatos |
| RNF-04 | Toda alteração de DNS/DHCP é validada antes e pode ser desfeita | `bind_service.py`, `kea_service.py` | zona inválida é recusada sem mudar `/etc/bind` |
| RNF-05 | Configuração por ambiente | `meu_projeto_django/.env.example`, `core/settings.py` | sem `.env`, o Django não sobe (`ImproperlyConfigured`) |
| RNF-06 | Documentação de arquitetura, infraestrutura, operação e rastreabilidade | `README.md`, `docs/` | este índice |

## 2. Rastreabilidade operacional

### Onde cada tipo de evento fica gravado

| Evento | Quem | O quê | Quando | Onde fica |
|---|---|---|---|---|
| Pedido, preparo, exclusão e reconciliação de VM | `actor` (usuário do painel) | `action` + `detail` + `operation_id` + `vm_name` | `created_at` | `vdi_lab.db`, tabela `audit_log` (tela `/labs/?audit_view=1`) |
| Reserva de VM | `owner` | perfil, vCPU, memória, imagem, `status` | `created_at` | `vdi_lab.db`, tabela `reservations` |
| Estado de cada VM | `owner` | `state`, `vm_uuid`, `ip_address` | `updated_at` | `vdi_lab.db`, tabela `instances` |
| Baseline, verificação e pacote | ator no `detail` | `target_name`, `status`, `expected_hash`, `actual_hash` | `created_at` | `drift.db`, tabela `drift_events` |
| Prova de integridade | — | hashes de cada arquivo | carimbo UTC no nome | `evidence/evidence_<data>.tar.gz` (`manifest.json`) |
| Alteração de zona DNS | usuário do painel (`sudo` registra o usuário Linux) | registro, novo serial | nome do backup | `dns_backup/<zona>.<data>.bak` + serial da zona + `journalctl _COMM=sudo` |
| Alteração do DHCP | idem | reserva | nome do backup | `dhcp_backup/` + `journalctl _COMM=sudo` + `/var/log/kea/kea-dhcp4.log` |
| Concessão DHCP | MAC do cliente | IP entregue | início e fim | `/var/lib/kea/kea-leases4.csv` |
| Upload de arquivo | usuário FTP | arquivo | data do arquivo | `/var/log/vsftpd.log` |
| E-mail enviado | remetente | destinatário, assunto | data | `journalctl -u postfix`, aba E-mail (histórico) |
| Troca de hostname | usuário SSH | novo nome | data | `journalctl -u systemd-hostnamed` e `_COMM=sudo` |
| Login SSH no servidor | usuário | sessão | data | `journalctl -u ssh` |

Ações registradas pelo `vdi-backend` (`audit_log.action`): `reservation_confirmed`, `idempotent_replay`, `admission_rejected`, `quota_exceeded`, `capacity_exceeded`, `provisioning_started`, `vm_starting`, `vm_ready`, `provisioning_failed`, `instance_deleted`, `auth_denied`, `reconciled`.

Status registrados pelo `vdi-drift-service` (`drift_events.status`): `baseline_recorded`, `ok`, `drift_detected`, `missing`, `packaged`.

### Consultas úteis

```bash
cd ~/Console_Redes_Projeto
sqlite3 -header -column vdi-backend/vdi_lab.db \
  "SELECT created_at, actor, action, vm_name, detail FROM audit_log ORDER BY id DESC LIMIT 20;"
sqlite3 -header -column vdi-drift-service/drift.db \
  "SELECT created_at, target_name, status, substr(actual_hash,1,12) AS hash FROM drift_events ORDER BY id DESC LIMIT 20;"
sudo journalctl _COMM=sudo --since today | grep -E 'named|kea|install'
ls -lt meu_projeto_django/dns_backup meu_projeto_django/dhcp_backup | head
```

### Linha do tempo de uma operação

Exemplo de como reconstruir "quem pediu a VM `vdi-pool-op-1234abcd` e por que ela não recebeu IP":

1. **Pedido.** Em `audit_log`, filtre por `operation_id = 'op-1234abcd'`: `reservation_confirmed` (quem pediu e quando), depois `provisioning_started`.
2. **Criação no host.** No Windows: `python vdi_agent.py status vdi-pool-op-1234abcd` (estado e UUID).
3. **Rede.** `VBoxManage showvminfo vdi-pool-op-1234abcd --machinereadable | findstr intnet2`. Se aparecer `intnet`, a VM não está na rede `lab`.
4. **DHCP.** Procure o MAC da VM em `/var/lib/kea/kea-leases4.csv` e no log do Kea.
5. **Conclusão.** O clone herdou a rede do snapshot ([infraestrutura.md, achado 1](infraestrutura.md#9-achados-da-revisão)).

### Estado registrado em 16/12/2026

Os bancos do servidor foram consultados só para leitura:

- **`vdi_lab.db`.** 9 reservas (5 `rejected`, 4 `released`) e 4 instâncias `deleted`. A auditoria cobre admissão, idempotência, cota, permissão negada, preparo, `vm_starting`, `vm_ready` e exclusão.
- **`drift.db`.** Baseline de `lab_config` e `security_policy` registrada em 08/12/2026. Há 10 verificações `ok`, 2 `drift_detected` e 2 pacotes gerados.

Esses dois pacotes estão versionados em `vdi-drift-service/evidence/`.

## 3. Rastreabilidade de configuração

| Camada | Estado desejado (versionado) | Estado real | Como comparar |
|---|---|---|---|
| DNS | `infra/bind9/*.example` | `/etc/bind/` | `diff -u infra/bind9/db.empresa.test.example /etc/bind/db.empresa.test` (o serial muda a cada edição pelo painel) |
| DHCP | `infra/kea/kea-dhcp4.conf.example` | `/etc/kea/kea-dhcp4.conf` | `sudo diff -u infra/kea/kea-dhcp4.conf.example /etc/kea/kea-dhcp4.conf` |
| FTP, SMTP, IMAP | `infra/servicos/` | `/etc/vsftpd.conf`, `postconf -n`, `/etc/dovecot/conf.d/99-laboratorio.conf` | `diff`, `postconf -n` |
| Rede do servidor | `infra/rede/interfaces.example` | `/etc/network/interfaces`, `ip -br addr` | `healthcheck.sh` |
| Privilégios | `infra/sudoers/console-redes.example` | `/etc/sudoers.d/` | `sudo -l -U <usuario>` |
| Arquivos monitorados | baseline em `drift.db` | `vdi-drift-service/targets/` | aba Integridade › Verificar Drift |
| VMs | tabelas de [infraestrutura.md](infraestrutura.md#5-máquinas-virtuais) | VirtualBox | `infra/virtualbox/configurar_vms.ps1` |
| Imagem-base | `docs/vdi/registro-imagem-base.md` (snapshot + SHA-256) | disco da VM | `Get-FileHash -Algorithm SHA256 <disco>.vdi` |

Fotografia do estado real: `sudo bash infra/scripts/coletar_configs.sh` grava em `infra/coletado/<host>/` (sem segredos) com `versoes.txt`. Versionar essa pasta cria um histórico de como o servidor estava em cada entrega.

## 4. Rastreabilidade de versão

| Prática | Como |
|---|---|
| Tag por entrega | `git tag -a entrega-final -m "Entrega final"` e `git push origin entrega-final` |
| Mensagens de commit | módulo + verbo: `dns: valida serial antes do reload`, `infra: modelo do sudoers com caminhos do Debian 13` |
| Versão em execução | `git rev-parse --short HEAD`, anotado em `infra/coletado/<host>/versoes.txt` e em cada evidência |
| Evidência ↔ requisito ↔ commit | nome `RF-DNS-04_20261216.png` + commit anotado em [evidencias/README.md](evidencias/README.md) |
| Dependências | `requirements.txt` com versões fixadas (`preparar_modulos.py --escrever`) |
| Diferença servidor × repositório | [operacao.md, seção 8](operacao.md#8-diferenças-entre-o-servidor-e-o-repositório) |

## Testes automáticos do VDI

O roteiro das seis verificações citado no relatório (seção 5.3, Figura 31) está em `vdi-backend/tests/test_vdi_backend.py`. Cada teste usa um banco temporário e não toca o `vdi_lab.db`:

```bash
cd vdi-backend
python3 -m unittest discover -s tests -v
```

| Teste | Requisitos | Relatório |
|---|---|---|
| `test_1_admissao_idempotencia_e_cota` | RF-VDI-01, RF-VDI-02 | T-VDI-01, T-VDI-02 |
| `test_2_provisionamento_start_e_ready` | RF-VDI-01 | T-VDI-01 |
| `test_3_autorizacao_bloqueia_outro_aluno` | RF-VDI-04 | — |
| `test_4_reconciliacao_de_estado` | RF-VDI-05 | — |
| `test_5_exclusao_pelo_dono_libera_cota` | RF-VDI-02, RF-VDI-04 | — |
| `test_6_falha_de_provisionamento_libera_reserva` | RF-VDI-02 | — |
