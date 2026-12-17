# Console Redes

Painel web em Django para administrar os serviços de rede de um laboratório no VirtualBox. Pelo navegador ele cuida de:

- **DNS** (BIND9) e **DHCP** (Kea);
- **site e FTP** (Apache e vsftpd) e **e-mail** (Postfix e Dovecot);
- **logs** e **SSH** do servidor;
- **laboratórios virtuais (VDI)** sob demanda;
- **verificação de integridade** (drift) de arquivos de configuração.

| | |
|---|---|
| **Servidor** | Debian 13 "trixie" em VirtualBox 7.2 (VM `Debianuse`) |
| **Aplicação** | Python 3.13, Django 6.1, um único processo (`runserver :8000`) |
| **Serviços de rede** | BIND 9.20, Kea DHCPv4 2.6, Apache 2.4, vsftpd 3.0, Postfix 3.10, Dovecot 2.4 |
| **Documentação completa** | [docs/](docs/README.md) |

## Sumário

1. [O que o sistema faz](#1-o-que-o-sistema-faz)
2. [Arquitetura](#2-arquitetura)
3. [Estrutura do repositório](#3-estrutura-do-repositório)
4. [Pré-requisitos: host e VirtualBox](#4-pré-requisitos-host-e-virtualbox)
5. [Instalação passo a passo](#5-instalação-passo-a-passo)
6. [Ordem de inicialização](#6-ordem-de-inicialização)
7. [Verificação](#7-verificação)
8. [Variáveis de ambiente](#8-variáveis-de-ambiente)
9. [Segurança](#9-segurança)
10. [Desenvolvimento e commits](#10-desenvolvimento-e-commits)
11. [Problemas comuns](#11-problemas-comuns)
12. [Limitações e pontos de atenção](#12-limitações-e-pontos-de-atenção)
13. [Documentação](#13-documentação)

## 1. O que o sistema faz

| Aba (URL) | O que faz | Por trás |
|---|---|---|
| **Login** (`/`, `/login/`) | Entrada com usuário do Django; perfis admin, operador e leitor | `db.sqlite3` |
| **Dashboard** (`/dashboard/`) | CPU, memória, disco e portas dos serviços | `psutil` (`/api/stats/`) |
| **Arquivos** (`/arquivos/`) | Envia arquivos para o site e lista o que está publicado | FTP `:21` → `/var/www/html` → Apache `:80` |
| **Serviços** (`/servicos/`, admin e operador) | Diagnóstico dos serviços do servidor (portas e estado) | `psutil` (`/api/stats/`) |
| **E-mail** (`/email/`) | Envia e lê mensagens, histórico do Postfix | SMTP `:25`, IMAP `:143` |
| **SSH** (`/ssh/`, só admin) | Troca o hostname do servidor | SSH `:22` (paramiko) + `sudo -S hostnamectl` |
| **Logs** (`/logs/`, `logs.html`) | Logs técnicos por serviço (Apache, Postfix, SSH, sistema) | SSH + `journalctl` |
| **DNS** (`/dns/`) | Edita as zonas `empresa.test` e `100.168.192.in-addr.arpa` com serial automático, validação e backup | BIND9 + `sudo -n` |
| **DHCP** (`/dhcp/`, admin e operador) | Faixa, reservas por MAC, concessões e log do Kea, com backup e restauração | Kea + `sudo -n` |
| **Integridade** (`/integridade/`) | Baseline SHA-256 de arquivos de configuração, detecção de drift, pacotes de evidência | `vdi-drift-service` |
| **Labs** (`/labs/`) | Pedido de VM com cota, perfil e idempotência; estado das instâncias e auditoria | `vdi-backend` + `vdi_agent.py` no host |

## 2. Arquitetura

```mermaid
flowchart LR
    NAV(["Navegador no Windows"]) -- "HTTP :8000" --> DJ
    CLI(["Cliente Ubuntu (rede lab)"]) -- "DHCP :67" --> KEA
    CLI -- "DNS :53" --> BIND
    subgraph SRV["VM Debianuse - Debian 13"]
        subgraph PROC["Processo Django (runserver 0.0.0.0:8000)"]
            DJ["meu_projeto_django"]
            VB["vdi-backend (biblioteca)"]
            DR["vdi-drift-service (biblioteca)"]
            DJ -- import --> VB
            DJ -- import --> DR
        end
        DJ --- SQL[("db.sqlite3")]
        VB --- VDB[("vdi_lab.db")]
        DR --- DDB[("drift.db + evidence/")]
        DJ -- "sudo -n" --> BIND["BIND9 :53"]
        DJ -- "sudo -n" --> KEA["Kea DHCPv4 :67"]
        DJ -- "FTP :21" --> FTP["vsftpd"] --> WWW["/var/www/html (Apache :80)"]
        DJ -- "SMTP :25 / IMAP :143" --> MAIL["Postfix + Dovecot"]
        DJ -- "SSH :22 + sudo -S" --> SSHD["sshd (o próprio servidor)"]
    end
    subgraph HOST["Host Windows"]
        AGT["vdi_agent.py (VBoxManage)"]
    end
    OP(["Operador"]) -. "executa à mão" .-> AGT
    AGT --> VMS["VMs vdi-pool-NN (rede lab)"]
    KEA -- "IP + DNS" --> VMS
```

- **Um único processo.** O painel Django é o único programa do projeto que fica rodando. `vdi-backend` e `vdi-drift-service` **não são serviços nem abrem portas**: são bibliotecas Python que o Django importa (`core/labs_views.py` e `core/drift_views.py`), cada uma com o seu banco SQLite.
- **Serviços do sistema.** O painel mexe no BIND9 e no Kea com `sudo -n` e argumentos fixos (`infra/sudoers/`). Para validar, grava um arquivo candidato, testa (`named-checkzone`, `kea-dhcp4 -t`), instala, recarrega e desfaz se algo falhar.
- **Outras abas.** Arquivos, E-mail, SSH e Logs usam os protocolos normais (FTP, SMTP, IMAP, SSH) contra o próprio servidor, com as credenciais do `.env`.
- **VDI.** O `VBoxManage` só existe no host Windows. O painel registra o pedido, a reserva e o nome da VM (`vdi-pool-<operação>`). O operador cria a VM no host com `infra/windows/vdi_agent.py` e depois usa **Reconciliar** no painel para alinhar o estado.

Detalhes e fluxos: [docs/arquitetura.md](docs/arquitetura.md).

## 3. Estrutura do repositório

```text
Console_Redes_Projeto/
├── meu_projeto_django/          painel web (Django): projeto core + apps dns_manager e dhcp_manager
│   ├── core/                    settings, urls, views das abas, labs_views.py, drift_views.py
│   ├── dns_manager/             bind_service.py (zonas, serial, validação, backup)
│   ├── dhcp_manager/            kea_service.py (reservas, concessões, backup)
│   ├── templates/               telas (inclui logs.html, labs.html, integridade.html)
│   ├── static/                  CSS e JS
│   ├── requirements.txt
│   └── .env.example
├── vdi-backend/                 admissão, cotas, provisionamento e auditoria das VMs (biblioteca)
│   ├── admission.py  provisioner.py  init_db.py
│   ├── requirements.txt         (só biblioteca padrão)
│   └── .env.example
├── vdi-drift-service/           baseline, drift e pacotes de evidência (biblioteca)
│   ├── drift_core.py  drift_service.py
│   ├── targets/                 arquivos monitorados
│   ├── evidence/                pacotes evidence_<data>.tar.gz (versionados)
│   ├── requirements.txt         (só biblioteca padrão)
│   └── .env.example
├── infra/
│   ├── setup_servidor.sh        instalação do servidor (pacotes, serviços, DNS/DHCP, venv, sudoers, systemd)
│   ├── bind9/                   named.conf.options, named.conf.local, db.empresa.test, db.192.168.100
│   ├── kea/                     kea-dhcp4.conf
│   ├── servicos/                vsftpd, Postfix, Dovecot
│   ├── rede/                    /etc/network/interfaces (IPs fixos)
│   ├── sudoers/                 comandos root liberados para o painel
│   ├── systemd/                 console-django.service (opcional)
│   ├── scripts/                 preparar_modulos.py, healthcheck.sh, coletar_configs.sh
│   ├── virtualbox/              configurar_vms.ps1 (confere as redes das VMs)
│   └── windows/                 vdi_agent.py (agente VBoxManage do host)
├── docs/                        arquitetura, infraestrutura, operação, rastreabilidade, ADRs, entrega
├── .gitignore  .gitattributes
└── README.md
```

## 4. Pré-requisitos: host e VirtualBox

### Host

- Windows 10/11 64 bits, com virtualização habilitada na BIOS
- VirtualBox 7.2 (testado com 7.2.20)
- Python 3.12+ no Windows (só para o agente VDI)
- RAM: some a memória das VMs ligadas e deixe folga para o Windows. No laboratório o host tem ~15,8 GB, e Debian (9226 MB) + Ubuntu (8192 MB) passaram disso, o que causou `VERR_NO_PAGE_MEMORY` (relatório, seção 11). Sugestão: Debian 4 GB, Ubuntu 3 GB e um clone VDI de 2 GB por vez.
- VS Code com a extensão **Remote - SSH** (é assim que o código é editado no servidor)

### Redes do VirtualBox

| Rede | Tipo | Faixa | Observação |
|---|---|---|---|
| NAT | NAT (placa 1 de cada VM) | `10.0.2.0/24` | internet e `apt`; no servidor, redirecionar **SSH 2222 → 22** |
| `lab` | Rede interna (placa 2) | `192.168.100.0/24` | nome exatamente `lab`; quem entrega IP é o Kea |
| Host-only | Placa host-only (placa 3 do servidor) | `192.168.56.0/24` | Windows = `192.168.56.1`; servidor = `192.168.56.10` (fixo) |

Crie a host-only em *VirtualBox › Ferramentas › Rede › Redes Host-only* (`VirtualBox Host-Only Ethernet Adapter`, `192.168.56.1/24`).

### Máquinas virtuais

| VM | Sistema | Placa 1 | Placa 2 | Placa 3 | Endereço |
|---|---|---|---|---|---|
| `Debianuse` (servidor) | Debian 13 | NAT + SSH 2222→22 | intnet `lab` | host-only | **`192.168.100.10`** e **`192.168.56.10`** (fixos) |
| `Ubuntuuser` (cliente de teste) | Ubuntu | NAT | intnet `lab` | — | `192.168.100.20` (reserva DHCP por MAC) |
| `vdi-base-linux` (imagem-base) | Debian 13 + XFCE + xrdp | NAT | intnet `lab` | — | desligada; snapshot `base-vdi-pronta` |
| `vdi-pool-NN` (instâncias VDI) | clones da base | NAT | intnet `lab` | — | faixa DHCP `.100–.150` |

Para conferir as placas de todas as VMs, no **Windows** (só mostra; `-Aplicar` corrige VMs desligadas):

```powershell
powershell -ExecutionPolicy Bypass -File infra\virtualbox\configurar_vms.ps1
```

Plano de endereçamento, portas e zonas: [docs/infraestrutura.md](docs/infraestrutura.md).

## 5. Instalação passo a passo

Tudo roda **no servidor Debian**, exceto os passos 5.1 (no Windows) e 5.8 (no Windows).

### 5.1 Ligar o servidor e entrar por SSH

```powershell
ssh -p 2222 <usuario>@127.0.0.1      # pela NAT (funciona antes do IP fixo)
ssh <usuario>@192.168.56.10          # pela host-only (depois do passo 5.3)
```

No VS Code: *Remote-SSH: Connect to Host…* → `<usuario>@192.168.56.10`.

### 5.2 Clonar o repositório (numa pasta sem espaços)

```bash
sudo apt-get update && sudo apt-get install -y git
cd ~ && git clone https://github.com/levisomeone/Console_Redes_Projeto.git
cd Console_Redes_Projeto
```

### 5.3 IP fixo das placas `lab` e host-only

Se `ip -br addr` ainda não mostra `192.168.100.10` em `enp0s8` e `192.168.56.10` em `enp0s9`:

```bash
sudo cp /etc/network/interfaces /etc/network/interfaces.bak
sudo cp infra/rede/interfaces.example /etc/network/interfaces
sudo systemctl restart networking
ip -br addr
```

### 5.4 Pacotes, serviços, DNS/DHCP, ambiente Python e sudo

```bash
sudo bash infra/setup_servidor.sh --tudo
```

| Etapa | O que faz |
|---|---|
| `--pacotes` | `bind9`, `bind9-utils`, `bind9-dnsutils`, `kea-dhcp4-server`, `python3-venv`, `sqlite3`, `git`, `curl`, `jq` |
| `--servicos` | instala e configura `apache2`, `vsftpd`, `postfix`, `dovecot-imapd` e `openssh-server` com os modelos de `infra/servicos/` |
| `--dns-dhcp` | faz backup de `/etc/bind` e `/etc/kea`, instala os modelos de `infra/bind9` e `infra/kea`, valida e reinicia |
| `--venvs` | cria **um** venv em `meu_projeto_django/venv` e instala os 3 `requirements.txt`. Também cria o `.env` com chave secreta nova e os caminhos dos módulos, o `vdi_lab.db` (`init_db.py`), a baseline do drift e roda o `migrate` |
| `--sudoers` | instala `/etc/sudoers.d/console-redes` (validado com `visudo -cf`) |
| `--systemd` | (opcional) cria e habilita `console-django.service` |

Sem argumentos, o script faz só `--pacotes --venvs`. Pode ser rodado de novo: antes de sobrescrever configuração do sistema, ele copia o original para `/var/backups/console-redes/<data-hora>/`, e não mexe num `.env` que já existe.

### 5.5 Preencher as senhas no `.env`

O passo anterior criou `meu_projeto_django/.env`. Faltam só as senhas do usuário Linux usado para FTP, IMAP e SSH:

```bash
nano meu_projeto_django/.env       # FTP_PASS, MAIL_PASS, SSH_PASS
```

### 5.6 Criar os usuários do painel

O perfil vem do grupo do Django (`admin`, `operador`, `leitor`; regra em `core/perfis.py`). Os três usuários do laboratório funcionam mesmo sem grupo:

| Usuário | Perfil | Pode |
|---|---|---|
| superusuário ou `pedro2admin` | admin | tudo, inclusive SSH |
| `operador1` ou grupo `operador` | operador | FTP, serviços, logs, DNS e DHCP; sem SSH, Labs e Integridade |
| `leitor1`, grupo `leitor` ou usuário sem grupo | leitor | visão geral e e-mail |

```bash
cd meu_projeto_django
venv/bin/python manage.py createsuperuser
venv/bin/python manage.py shell -c "from django.contrib.auth.models import User; User.objects.create_user('operador1', password=input('senha operador1: ')); User.objects.create_user('leitor1', password=input('senha leitor1: '))"
cd ..
```

Na aba Labs, o dono de cada pedido de VM precisa de uma cota em `user_quotas`. O `init_db.py` cria cotas só para `aluno1` e `aluno2`. Para o administrador também pedir VMs (como no servidor do laboratório):

```bash
sqlite3 vdi-backend/vdi_lab.db "INSERT OR IGNORE INTO user_quotas VALUES ('pedro2admin', 2, 2, 6144);"
```

### 5.7 Instalar o novo sudoers e revisar os antigos

O `--sudoers` instala regras com caminhos e argumentos exatos. Se o servidor já tinha `/etc/sudoers.d/django-bind` e `/etc/sudoers.d/levisomeone-dhcp`, o script avisa: revise e remova-os à mão (eles liberam `install` e `journalctl` com qualquer argumento).

### 5.8 Agente VDI no Windows

```powershell
cd infra\windows
python vdi_agent.py list
```

Detalhes em [infra/windows/README.md](infra/windows/README.md).

## 6. Ordem de inicialização

```text
VMs  →  serviços do Debian  →  vdi-backend  →  vdi-drift-service  →  painel Django  →  agente VDI (quando for usar Labs)
```

| # | Componente | Comando (no Debian, salvo indicação) | Por quê |
|---|---|---|---|
| 1 | VMs | ligar `Debianuse` primeiro; depois `Ubuntuuser` e as `vdi-pool-*` | os clientes pedem IP ao Kea no boot |
| 2 | Serviços do sistema | `sudo systemctl start named kea-dhcp4-server apache2 vsftpd postfix dovecot ssh` | o painel administra e consulta todos eles (normalmente já sobem no boot) |
| 3 | vdi-backend | uma vez: `cd vdi-backend && ../meu_projeto_django/venv/bin/python init_db.py` | cria `vdi_lab.db` com as cotas; o backend não é processo, só precisa do banco |
| 4 | vdi-drift-service | uma vez: botão **Registrar / Atualizar Baseline** na aba Integridade (o `--venvs` já faz isso) | sem baseline não há o que comparar |
| 5 | Painel Django | `cd meu_projeto_django && venv/bin/python manage.py runserver 0.0.0.0:8000` (ou `sudo systemctl start console-django`) | carrega os dois módulos acima no mesmo processo |
| 6 | Agente VDI (Windows) | `python infra\windows\vdi_agent.py ...` | só quando for criar, ligar ou excluir VMs |
| 7 | Conferência | `sudo bash infra/scripts/healthcheck.sh` | valida serviços, portas, DNS, DHCP, módulos e painel |

Os passos 3 e 4 só são necessários na primeira vez, ou se os bancos forem apagados.

**Acesso ao painel:**

- pelo VS Code Remote-SSH, que encaminha a porta 8000: `http://localhost:8000`;
- direto pela host-only: `http://192.168.56.10:8000`, desde que esse IP esteja em `DJANGO_ALLOWED_HOSTS`;
- clientes da rede `lab`: `http://192.168.100.10:8000` ou `http://console.empresa.test:8000`.

Parar, reiniciar, logs e backups: [docs/operacao.md](docs/operacao.md).

## 7. Verificação

```bash
sudo bash infra/scripts/healthcheck.sh
dig @192.168.100.10 console.empresa.test +short      # 192.168.100.10
dig @192.168.100.10 empresa.test MX +short           # 10 correio.empresa.test.
dig @192.168.100.10 -x 192.168.100.10 +short         # ns1.empresa.test.
sudo ss -tulpn | grep -E ':(21|22|25|53|67|80|143|8000)\b'
```

No cliente Ubuntu: `ip -br addr` (deve receber `192.168.100.20`), `resolvectl status` (DNS `192.168.100.10`, domínio `empresa.test`) e `curl http://site.empresa.test`.

## 8. Variáveis de ambiente

Só o painel tem `.env` de verdade: `meu_projeto_django/.env`, lido por `core/settings.py`. Os `.env.example` do `vdi-backend` e do `vdi-drift-service` só documentam o que esses módulos entendem, porque eles rodam dentro do processo do Django.

| Variável | Padrão | Para quê |
|---|---|---|
| `DJANGO_SECRET_KEY` | — (obrigatória) | chave do Django (**segredo**) |
| `DJANGO_DEBUG` | `True` | modo de depuração (o `runserver` só serve `/static` com `True`) |
| `DJANGO_ALLOWED_HOSTS` | `192.168.100.10,localhost,127.0.0.1` | endereços aceitos; inclua `192.168.56.10` para acessar direto do Windows |
| `FTP_HOST` / `FTP_USER` / `FTP_PASS` | `127.0.0.1` / — / — | upload da aba Arquivos (**senha**) |
| `FTP_TARGET_DIR` | `/var/www/html` | pasta do site e do gráfico de disco |
| `SMTP_HOST` / `SMTP_PORT` | `127.0.0.1` / `25` | envio de e-mail |
| `IMAP_HOST` / `IMAP_PORT` / `MAIL_USER` / `MAIL_PASS` | `127.0.0.1` / `143` / — / — | leitura da caixa (**senha**) |
| `SSH_HOST` / `SSH_PORT` / `SSH_USER` / `SSH_PASS` | `192.168.100.10` / `22` / — / — | abas SSH e Logs (**senha**) |
| `VDI_BACKEND_DIR` | `~/vdi-backend` | onde está o módulo `vdi-backend` |
| `VDI_DRIFT_DIR` | `~/vdi-drift-service` | onde está o módulo `vdi-drift-service` |
| `VDI_DB_PATH` | `vdi-backend/vdi_lab.db` | banco do VDI |
| `DNS_BACKUP_DIR` / `DHCP_BACKUP_DIR` | `meu_projeto_django/dns_backup` e `dhcp_backup` | backups automáticos antes de cada alteração |

## 9. Segurança

- **Segredos fora do Git.** Só os `.env.example` são versionados. O `.env` real tem permissão `600` e fica no `.gitignore`, assim como:
  - `db.sqlite3` e `*.db`;
  - backups de DNS e DHCP;
  - chaves (`*.pem`, `*.key`, `id_*`);
  - discos de VM (`*.vdi`, `*.vmdk`, `*.ova`, `*.iso`).
- **Esta cópia difere da que roda no servidor.** Para publicar, a versão do GitHub:
  - lê a `SECRET_KEY` e as senhas de FTP, IMAP e SSH do `.env` (no servidor elas estavam escritas no código);
  - não tem os botões de login rápido com senhas de teste;
  - aceita caminhos configuráveis (`VDI_DRIFT_DIR`, `DNS_BACKUP_DIR`, `DHCP_BACKUP_DIR`).

  O comportamento é o mesmo. Lista completa em [docs/operacao.md](docs/operacao.md#8-diferenças-entre-o-servidor-e-o-repositório).
- **Verificação antes de cada commit.** `python3 infra/scripts/preparar_modulos.py` procura chaves, senhas e arquivos proibidos e termina com erro se achar algum.
- **sudo mínimo.** `infra/sudoers/console-redes.example` libera só os comandos exatos que o painel chama, com argumentos fixos.
- **Laboratório isolado.** DNS, IMAP e SMTP respondem só ao loopback e à rede `lab`; o IMAP aceita senha sem TLS e o painel roda em HTTP. Isso é aceitável apenas nessa rede fechada.

Os pontos que ainda precisam de correção no código estão na [seção 12](#12-limitações-e-pontos-de-atenção).

## 10. Desenvolvimento e commits

- O código é editado **no servidor**, pelo VS Code Remote-SSH (`<usuario>@192.168.56.10`), porque é lá que estão o BIND9, o Kea e os demais serviços.
- Dependência nova: instale no `venv` e rode `python3 infra/scripts/preparar_modulos.py --escrever` para atualizar o `requirements.txt` com a versão fixada.
- Variável nova no código: o mesmo script acusa se ela não estiver no `.env.example`.
- Antes de cada commit:

  ```bash
  python3 infra/scripts/preparar_modulos.py     # precisa terminar com 0 erro(s)
  git status                                    # confira: nenhum .env, .db, venv/ ou backup
  ```

- Mudou a configuração real do servidor? `sudo bash infra/scripts/coletar_configs.sh` salva uma cópia sem segredos em `infra/coletado/<host>/`.

## 11. Problemas comuns

| Sintoma | Causa provável | Solução |
|---|---|---|
| `ImproperlyConfigured: DJANGO_SECRET_KEY` | `.env` ausente | `cp .env.example .env` e preencher (ou `setup_servidor.sh --venvs`) |
| `DisallowedHost` ao abrir `192.168.56.10:8000` | IP fora de `DJANGO_ALLOWED_HOSTS` | incluir no `.env` e reiniciar o `runserver` |
| Aba DNS: falha em `named-checkzone` ("a password is required") | sudoers antigo aponta para `/usr/sbin/named-check*` | `sudo bash infra/setup_servidor.sh --sudoers` |
| Aba Labs ou Integridade com `ModuleNotFoundError` | `VDI_BACKEND_DIR` ou `VDI_DRIFT_DIR` errado | conferir os caminhos no `.env` |
| Aba Arquivos falha no upload | usuário fora de `/etc/vsftpd.user_list` ou senha errada | `setup_servidor.sh --servicos`; conferir `FTP_PASS` |
| Aba E-mail vazia | caixa em `~/Maildir` e `mail_path` diferente no Dovecot | ver `infra/servicos/dovecot-99-laboratorio.conf.example` |
| Cliente/VDI sem IP | placa 2 fora da rede `lab` ou Kea parado | `configurar_vms.ps1`; `journalctl -u kea-dhcp4-server` |
| `apt-get update` falha no servidor | placa NAT (`enp0s3`) desligada, sem rota padrão | `sudo ifup enp0s3`; ver [docs/infraestrutura.md](docs/infraestrutura.md) |

Tabela completa: [docs/operacao.md](docs/operacao.md#5-diagnóstico).

## 12. Limitações e pontos de atenção

Encontrados na revisão do servidor em 16/12/2026. Os detalhes e as correções sugeridas estão em [docs/infraestrutura.md](docs/infraestrutura.md#9-achados-da-revisão) e [docs/operacao.md](docs/operacao.md#7-segurança-pontos-a-corrigir).

- **Clones VDI na rede errada (corrigido em 17/12).** `vdi-pool-01` e `vdi-clone-01` estavam na rede interna `intnet`; foram passados para a `lab` com `VBoxManage modifyvm <vm> --intnet2 lab`, com as VMs desligadas.
- **sudoers do servidor.** As regras atuais apontam `named-checkzone`/`named-checkconf` para `/usr/sbin`, que não existe no Debian 13. Com isso, a aba DNS não consegue validar zonas sem senha. As regras também liberam `install` e `journalctl` com qualquer argumento, o que equivale a root.
- **Validação do Kea.** `sudo kea-dhcp4 -t` é barrado pelo AppArmor ("Unable to open file"). Corrigido na cópia do GitHub: o teste roda sem sudo, como o usuário da aplicação no grupo `_kea`.
- **Corrigido só na cópia do GitHub (16/12).** Login e perfil Administrador exigidos em `/labs/` e `/integridade/`; hostname da aba SSH validado por expressão regular; senha do sudo fora da linha de comando; Leitor barrado em `/logs/` e nas APIs de log. O servidor do laboratório ainda roda a versão anterior.
- **Modo de depuração.** `DEBUG=True` e servidor de desenvolvimento (`runserver`), sem TLS. Aceitável só no laboratório; o `.env` já tem `DJANGO_HTTPS` para quando houver um proxy com HTTPS.
- **Corrigido só na cópia do GitHub (17/12).** Chave do servidor SSH conferida (`RejectPolicy`), perfis por grupo do Django, arquivos candidatos fora do `/tmp`, restauração do DHCP validada e testes automáticos do VDI em `vdi-backend/tests/`.
- **VDI manual.** O painel não chama o `VBoxManage`: o operador roda o agente no Windows e reconcilia o estado no painel.
- **Servidor sem internet.** No momento da revisão, a placa NAT do servidor (`enp0s3`) estava desligada. Sem ela o `apt` não funciona.

## 13. Documentação

| Documento | Conteúdo |
|---|---|
| [docs/arquitetura.md](docs/arquitetura.md) | componentes, integrações, bancos, fluxos e fronteiras de confiança |
| [docs/infraestrutura.md](docs/infraestrutura.md) | VMs, redes, endereçamento, serviços do Debian, permissões, achados |
| [docs/operacao.md](docs/operacao.md) | subir e parar, rotinas por aba, diagnóstico, backup e restauração, segurança |
| [docs/rastreabilidade.md](docs/rastreabilidade.md) | requisito → implementação → registro → evidência |
| [docs/adr/](docs/adr/) | decisões de arquitetura |
| [docs/entrega/](docs/entrega/) | relatório final (PDF, 88 p., 09/12/2026) e o que mudou depois dele |
| [infra/README.md](infra/README.md) | o que cada arquivo de infraestrutura faz e onde é instalado |
