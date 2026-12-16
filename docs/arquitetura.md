# Arquitetura

Como o Console Redes é montado: componentes, integrações com o sistema operacional, dados, fluxos e fronteiras de confiança. Para instalar, veja o [README](../README.md); para operar, [operacao.md](operacao.md).

## 1. Visão geral

O sistema é **um painel web Django** que roda no servidor Debian e administra, a partir do navegador, os serviços de rede instalados nesse mesmo servidor. Duas partes da lógica ficam em módulos próprios, mas que **não são processos separados**: o Django os importa como bibliotecas.

| Componente | Tipo | Onde roda | Linguagem | Estado (dados) |
|---|---|---|---|---|
| `meu_projeto_django` | aplicação web (processo `runserver :8000`) | Debian | Python 3.13 + Django 6.1 | `db.sqlite3` (usuários e sessões) |
| `vdi-backend` | biblioteca importada pelo Django | Debian, dentro do processo do Django | Python (só biblioteca padrão) | `vdi_lab.db` |
| `vdi-drift-service` | biblioteca importada pelo Django | Debian, dentro do processo do Django | Python (só biblioteca padrão) | `drift.db`, `evidence/*.tar.gz` |
| `vdi_agent.py` | script de linha de comando | host Windows | Python (só biblioteca padrão) | nenhum (consulta o VirtualBox) |
| BIND9, Kea, Apache, vsftpd, Postfix, Dovecot, sshd | serviços do sistema | Debian | — | `/etc/...`, `/var/lib/kea`, `/var/www/html`, `~/Maildir` |

## 2. Diagrama de componentes

```mermaid
flowchart TB
    subgraph WIN["Host Windows"]
        NAV["Navegador"]
        VSC["VS Code Remote-SSH"]
        AGT["vdi_agent.py"] --> VBM["VBoxManage"]
    end
    subgraph DEB["VM Debianuse - Debian 13"]
        subgraph DJP["Processo Django :8000"]
            CORE["core (views, labs_views, drift_views)"]
            DNSM["dns_manager / bind_service.py"]
            DHCPM["dhcp_manager / kea_service.py"]
            VB["vdi-backend: admission.py, provisioner.py"]
            DR["vdi-drift-service: drift_service.py, drift_core.py"]
            CORE --> VB
            CORE --> DR
        end
        DNSM -- "sudo -n" --> BIND["named"]
        DHCPM -- "sudo -n" --> KEA["kea-dhcp4"]
        CORE -- "FTP 127.0.0.1:21" --> FTPD["vsftpd"]
        CORE -- "SMTP 127.0.0.1:25" --> PF["Postfix"]
        CORE -- "IMAP 127.0.0.1:143" --> DV["Dovecot"]
        CORE -- "SSH 192.168.100.10:22" --> SSHD["sshd"]
        FTPD --> WWW["/var/www/html"]
        APA["Apache :80"] --> WWW
    end
    NAV -- "HTTP :8000" --> CORE
    VSC -- "SSH :22 (host-only) + túnel da porta 8000" --> DEB
    VBM --> POOL["VMs vdi-pool-NN"]
    KEA -- "DHCP" --> POOL
    BIND -- "DNS" --> POOL
```

## 3. Módulos

### 3.1 `meu_projeto_django` (painel)

| Pacote | Responsabilidade | Arquivos principais |
|---|---|---|
| `core` | settings, rotas, login, dashboard, Arquivos, Serviços, E-mail, SSH, Logs, APIs JSON; ponte para os dois módulos | `settings.py`, `urls.py`, `views.py`, `labs_views.py`, `drift_views.py` |
| `dns_manager` | leitura e edição das zonas, serial, validação, backup, consulta `dig`, status do `named` | `bind_service.py`, `views.py` |
| `dhcp_manager` | leitura do `kea-dhcp4.conf`, edição das reservas por MAC, concessões, log, backup e restauração | `kea_service.py`, `views.py` |
| `templates/` | telas, incluindo `logs.html`, `labs.html`, `labs_audit.html`, `integridade.html` | — |

**Perfis de acesso.** São definidos pelo nome de usuário em `core/views.py` (`get_user_role`):

| Perfil | Quem | Acesso |
|---|---|---|
| admin | superusuário ou `pedro2admin` | tudo, inclusive SSH |
| operador | `operador1` | DNS, DHCP, Serviços, Labs; SSH bloqueado |
| leitor | `leitor1` e qualquer outro usuário | consulta; sem DHCP, Serviços e SSH |

**Configuração.** O `settings.py` lê `meu_projeto_django/.env` com um carregador próprio (sem dependências). As variáveis já definidas no ambiente têm prioridade. Lista completa: [README, seção 8](../README.md#8-variáveis-de-ambiente).

### 3.2 `vdi-backend` (admissão e ciclo de vida das VMs)

Importado por `core/labs_views.py`, que acrescenta `VDI_BACKEND_DIR` ao `sys.path`.

| Arquivo | Função |
|---|---|
| `admission.py` | `admit_request`: valida o pedido e aplica, nesta ordem, **idempotência** por `operation_id`, **cota do dono** (`user_quotas`) e **capacidade do pool**. Grava a reserva e o evento de auditoria. Também `build_vm_name` (`vdi-pool-<operação>`). |
| `provisioner.py` | transições de estado da instância (`prepare_provisioning`, `record_vm_started`, `mark_vm_ready`, `mark_provisioning_failed`, `mark_instance_deleted`), `reconcile_state` e `authorize_owner` (só o dono ou um admin opera a VM; tentativa negada vira `auth_denied`) |
| `init_db.py` | cria `vdi_lab.db` com `user_quotas` (cotas de `aluno1` e `aluno2`) e `reservations` |

| Limite (fixo em `admission.py`) | Valor |
|---|---|
| Instâncias simultâneas no pool | 2 |
| vCPUs somadas | 2 |
| Memória somada | 6144 MB |
| Perfis | `1vcpu-2gb` (1 vCPU, 2048 MB), `2vcpu-4gb` (2 vCPU, 4096 MB) |
| Imagens oferecidas | `base-vdi-pronta`, `BASE-LINUX-v1` |

Tabelas: `reservations`, `instances`, `audit_log`, `user_quotas`.

### 3.3 `vdi-drift-service` (integridade)

Importado por `core/drift_views.py`, que acrescenta `VDI_DRIFT_DIR` ao `sys.path`.

| Operação (botão na aba Integridade) | Função | Resultado |
|---|---|---|
| Registrar / Atualizar Baseline | `run_baseline` → `create_baseline` | SHA-256 e tamanho de cada alvo em `baseline_items`; evento `baseline_recorded` |
| Verificar Drift | `run_check` → `check_drift` | para cada alvo: `ok`, `drift_detected` (hash diferente) ou `missing`; um evento por alvo |
| Gerar Pacote de Evidência | `run_bundle` → `build_evidence_bundle` | `evidence/evidence_<AAAAMMDDTHHMMSSZ>.tar.gz` com `manifest.json` (SHA-256 de cada arquivo), `drift_report.json` e cópia dos alvos; evento `packaged` |
| Verificar Pacote | `run_verify_bundle` → `verify_evidence_bundle` | recalcula os hashes do pacote e compara com o `manifest.json` |

Alvos monitorados (`ALLOWED_TARGETS` em `drift_core.py`): `targets/lab_config.conf` e `targets/security_policy.conf`. Tabelas: `baseline_items`, `drift_events`.

### 3.4 `vdi_agent.py` (host Windows)

Script de linha de comando sobre o `VBoxManage`: `list`, `clone`, `configure`, `start`, `stop`, `status`, `delete`. Ele protege as VMs de infraestrutura, só aceita nomes `vdi-pool-*` e perfis conhecidos, e exige o UUID para excluir. Não abre porta e não é chamado pelo painel: quem o executa é o operador. Detalhes em [infra/windows/README.md](../infra/windows/README.md) e [ADR 0002](adr/0002-agente-vdi-no-host.md).

## 4. Integrações com o sistema operacional

| Aba | Mecanismo | O que executa / acessa | Privilégio |
|---|---|---|---|
| DNS | `subprocess` | `named-checkzone`, `install` (candidato → `/etc/bind/db.*`), `named-checkconf`, `systemctl reload named`, `journalctl -u named`, `dig` | `sudo -n` com regras de [infra/sudoers](../infra/sudoers/console-redes.example) |
| DHCP | `subprocess` | `cat` do `kea-dhcp4.conf` e das concessões, `kea-dhcp4 -t`, `install`, `systemctl restart kea-dhcp4-server`, `tail` do log | `sudo -n` |
| Arquivos | `ftplib` | upload para `127.0.0.1:21`; listagem e download direto de `/var/www/html` | usuário e senha do `.env` |
| E-mail | `smtplib`, `imaplib` | envio por `127.0.0.1:25`; cópia e leitura por IMAP `127.0.0.1:143` | usuário e senha do `.env` |
| SSH | `paramiko` | `hostnamectl set-hostname` no próprio servidor | SSH com senha + `sudo -S` |
| Logs | `paramiko` | `journalctl` de apache2, postfix, ssh e sistema | SSH com senha + `sudo -S` |
| Dashboard, Serviços | `psutil`, `socket` | CPU, memória, disco de `/var/www/html`, portas abertas | nenhum |

**Por que dois caminhos para o root?** DNS e DHCP foram feitos depois, com `sudo -n` e comandos exatos. É o modelo recomendado: não usa senha e cada comando é conferido pelo sudoers. As abas SSH e Logs, mais antigas, entram por SSH com a senha do usuário. A migração delas para o mesmo modelo está em [operacao.md, seção 7](operacao.md#7-segurança-pontos-a-corrigir).

## 5. Dados

| Dado | Onde | Quem grava | No Git? |
|---|---|---|---|
| Usuários, sessões | `meu_projeto_django/db.sqlite3` | Django | não |
| Reservas, instâncias, auditoria VDI | `vdi-backend/vdi_lab.db` (ou `VDI_DB_PATH`) | `vdi-backend` | não |
| Baseline e eventos de drift | `vdi-drift-service/drift.db` | `vdi-drift-service` | não |
| Pacotes de evidência | `vdi-drift-service/evidence/*.tar.gz` | `vdi-drift-service` | **sim** |
| Backups de zona | `meu_projeto_django/dns_backup/<zona>.<data>.bak` | `bind_service.py` | não |
| Backups do Kea | `meu_projeto_django/dhcp_backup/` | `kea_service.py` | não |
| Zonas DNS | `/etc/bind/db.empresa.test`, `/etc/bind/db.192.168.100` | painel (via `install`) | modelo em `infra/bind9/` |
| Configuração DHCP | `/etc/kea/kea-dhcp4.conf` | painel (via `install`) | modelo em `infra/kea/` |
| Concessões DHCP | `/var/lib/kea/kea-leases4.csv` | Kea | não |

Os bancos SQLite são abertos com `timeout=10` e as escritas do VDI usam `BEGIN IMMEDIATE`. Isso basta para o único processo do painel.

## 6. Fluxos

### 6.1 Alteração de uma zona DNS

```mermaid
sequenceDiagram
    actor U as Operador
    participant V as dns_manager.views
    participant S as bind_service.py
    participant FS as /tmp e dns_backup/
    participant R as sudo -n (root)
    U->>V: salvar registro (POST /dns/)
    V->>S: validate_record + save_records
    S->>S: incrementa o serial (bump_serial_in_header)
    S->>FS: grava /tmp/db.empresa.test.candidate
    S->>R: named-checkzone empresa.test candidato
    alt zona inválida
        R-->>S: erro
        S-->>V: descartado (nada muda)
    else zona válida
        S->>FS: backup da zona atual em dns_backup/
        S->>R: install -o root -g bind -m 644 candidato /etc/bind/db.empresa.test
        S->>R: named-checkconf /etc/bind/named.conf
        alt named.conf com erro
            S->>R: install do backup (volta automática)
        else ok
            S->>R: systemctl reload named
            S-->>V: novo serial + nome do backup
        end
    end
```

### 6.2 Alteração do DHCP

```mermaid
sequenceDiagram
    actor U as Operador
    participant K as kea_service.py
    participant R as sudo -n (root)
    U->>K: salvar ou remover reserva (POST /dhcp/)
    K->>R: cat /etc/kea/kea-dhcp4.conf (versão anterior)
    K->>K: backup em dhcp_backup/ + JSON validado
    K->>R: install /tmp/kea-dhcp4.conf.django.tmp /etc/kea/kea-dhcp4.conf
    K->>R: kea-dhcp4 -t /etc/kea/kea-dhcp4.conf
    alt teste falhou (exceto "Unable to open file")
        K->>R: install da versão anterior + restart
    else ok
        K->>R: systemctl restart kea-dhcp4-server
        alt restart falhou
            K->>R: install da versão anterior + restart
        end
    end
```

### 6.3 Pedido de VM (Labs)

```mermaid
sequenceDiagram
    actor U as Usuário
    participant L as labs_views.py
    participant A as admission.py
    participant P as provisioner.py
    participant DB as vdi_lab.db
    actor O as Operador (Windows)
    participant G as vdi_agent.py
    U->>L: Solicitar e Reservar (dono, imagem, perfil, operation_id)
    L->>A: admit_request
    A->>DB: idempotência, cota do dono, capacidade do pool
    A-->>L: reservation_confirmed ou rejeitado (quota_exceeded, capacity_exceeded, admission_rejected)
    U->>L: Preparar
    L->>P: prepare_provisioning (só o dono)
    P->>DB: instância vdi-pool-op-xxxx em provisioning
    O->>G: clone / configure / start vdi-pool-op-xxxx
    O->>L: Reconciliar (lista das VMs ligadas)
    L->>P: reconcile_state
    P->>DB: ready ↔ stopped conforme a lista + evento reconciled
```

`record_vm_started` e `mark_vm_ready`, que levam a instância de `provisioning` para `starting` e `ready`, existem no `provisioner.py` mas a página ainda não as chama. Como chamá-las está em [operacao.md](operacao.md#43-labs-vdi).

### 6.4 Integridade e evidência

```mermaid
sequenceDiagram
    actor U as Operador
    participant D as drift_views.py
    participant C as drift_core.py
    participant DB as drift.db
    participant E as evidence/
    U->>D: Registrar / Atualizar Baseline
    D->>C: create_baseline
    C->>DB: sha256 de cada alvo + baseline_recorded
    U->>D: Verificar Drift
    D->>C: check_drift
    C->>DB: ok / drift_detected / missing por alvo
    U->>D: Gerar Pacote de Evidência
    D->>C: build_evidence_bundle
    C->>E: evidence_<data>.tar.gz (manifest.json + drift_report.json + alvos)
    C->>DB: packaged
    U->>D: Verificar Pacote
    D->>C: verify_evidence_bundle (recalcula e compara hashes)
```

## 7. Estados de uma instância VDI

```mermaid
stateDiagram-v2
    [*] --> reserved: admit_request
    reserved --> provisioning: prepare_provisioning
    provisioning --> starting: record_vm_started
    starting --> ready: mark_vm_ready
    provisioning --> failed: mark_provisioning_failed
    starting --> stopped: reconcile (VM não está ligada)
    ready --> stopped: reconcile (VM não está ligada)
    stopped --> ready: reconcile (VM ligada)
    ready --> deleted: mark_instance_deleted
    stopped --> deleted: mark_instance_deleted
    deleted --> [*]
```

As reservas recusadas ficam com status `rejected` e nunca viram instância.

## 8. Fronteiras de confiança

| Fronteira | Quem atravessa | Controle atual |
|---|---|---|
| Navegador → painel (`:8000`) | usuários do laboratório | login do Django; perfis pelo nome de usuário; CSRF nos formulários. `/labs/` e `/integridade/` **não** exigem login |
| Painel → root | `bind_service.py`, `kea_service.py` | `sudo -n` com comando e argumentos exatos |
| Painel → root (SSH e Logs) | `core/views.py` | SSH com senha e `sudo -S`; o hostname entra no comando sem validação |
| Painel → FTP, SMTP, IMAP | `core/views.py` | credenciais do `.env`; serviços restritos ao loopback e à rede `lab` |
| Rede `lab` → servidor | clientes e VMs VDI | BIND só responde à ACL `rede_lab`, sem recursão; Postfix aceita só `127.0.0.0/8` e `192.168.100.0/24` |
| Operador → VirtualBox | `vdi_agent.py` | lista de VMs protegidas, padrão de nome, perfis fixos, UUID obrigatório para excluir |

## 9. Decisões

| ADR | Decisão |
|---|---|
| [0001](adr/0001-tres-modulos.md) | Três módulos e um processo: `vdi-backend` e `vdi-drift-service` como bibliotecas do Django |
| [0002](adr/0002-agente-vdi-no-host.md) | `VBoxManage` só no host, por um agente de linha de comando com lista de proteção |
| [0003](adr/0003-privilegios-sudoers.md) | Privilégio mínimo: `sudo -n` com comandos e argumentos fixos |
