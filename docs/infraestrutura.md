# Infraestrutura

Ambiente onde o Console Redes roda: host, VirtualBox, VMs, redes, endereços e a configuração de cada serviço do servidor Debian. Os arquivos citados ficam em [infra/](../infra/README.md). Os valores foram conferidos no servidor em 16/12/2026.

## 1. Visão geral

```mermaid
flowchart LR
    subgraph HOST["Host Windows 10 - VirtualBox 7.2.20"]
        HO["Host-only 192.168.56.1"]
        AGT["vdi_agent.py + VBoxManage"]
    end
    subgraph LAB["Rede interna lab - 192.168.100.0/24"]
        SRV["Debianuse<br/>enp0s8 192.168.100.10"]
        CLI["Ubuntuuser<br/>192.168.100.20 (reserva)"]
        VDI["vdi-pool-NN<br/>faixa .100-.150"]
    end
    SRV2["Debianuse<br/>enp0s9 192.168.56.10"] --- HO
    NAT["NAT do VirtualBox<br/>10.0.2.0/24 - internet"] --- SRV
    NAT --- CLI
    NAT --- VDI
    SRV -- "DNS, DHCP, SMTP, IMAP, painel" --> CLI
    SRV -- "DNS, DHCP" --> VDI
```

A placa host-only do servidor (`enp0s9`) e a placa `lab` (`enp0s8`) estão na mesma VM. No diagrama aparecem separadas só para mostrar as duas redes.

## 2. Host

| Item | Valor |
|---|---|
| Sistema | Windows 10 Pro 64 bits |
| Hipervisor | VirtualBox 7.2.20 (`C:\Program Files\Oracle\VirtualBox\VBoxManage.exe`) |
| Placa host-only | `VirtualBox Host-Only Ethernet Adapter`, `192.168.56.1/24` |
| Acesso ao servidor | VS Code Remote-SSH (`~/.ssh/config`, host `debian-vm` → `192.168.56.10`) ou `ssh -p 2222 <usuario>@127.0.0.1` |
| Python | 3.12+ para `infra/windows/vdi_agent.py` |

## 3. Redes do VirtualBox

| Rede | Tipo VirtualBox | Faixa | DHCP | Uso |
|---|---|---|---|---|
| NAT | NAT (por VM) | `10.0.2.0/24` | do VirtualBox | internet e `apt`; no servidor, porta **2222 do host → 22** |
| `lab` | Rede interna, nome `lab` | `192.168.100.0/24` | **Kea** no servidor | rede do laboratório: clientes e VMs VDI |
| Host-only | Host-only | `192.168.56.0/24` | não usado (IP fixo) | Windows ↔ servidor: SSH, VS Code, painel |

## 4. Plano de endereçamento

| Endereço | Quem | Como |
|---|---|---|
| `192.168.100.10` | servidor (`enp0s8`) | fixo (`/etc/network/interfaces`) |
| `192.168.100.20` | `Ubuntuuser` (MAC `08:00:27:b2:17:3e`) | reserva no Kea, hostname `ubuntu-cliente` |
| `192.168.100.100` – `192.168.100.150` | clientes e VMs VDI | faixa dinâmica do Kea (concessão de 1 h) |
| `192.168.56.1` | host Windows | placa host-only |
| `192.168.56.10` | servidor (`enp0s9`) | fixo |
| `10.0.2.15` | servidor (`enp0s3`) | DHCP da NAT |

**Nomes DNS** (zona `empresa.test`, todos apontam para o servidor):

| Nome | Tipo | Valor |
|---|---|---|
| `empresa.test` | NS | `ns1.empresa.test.` |
| `empresa.test` | MX 10 | `correio.empresa.test.` |
| `ns1`, `site`, `correio`, `console` | A | `192.168.100.10` |
| `10.100.168.192.in-addr.arpa` | PTR | `ns1.empresa.test.` |

## 5. Máquinas virtuais

| VM | Sistema | Placa 1 | Placa 2 | Placa 3 | Papel |
|---|---|---|---|---|---|
| `Debianuse` | Debian 13 (trixie), Python 3.13.5 | NAT + SSH 2222→22 | intnet `lab` | host-only | servidor: todos os serviços e o painel |
| `Ubuntuuser` | Ubuntu | NAT | intnet `lab` | — | cliente de teste (DHCP, DNS, site, e-mail) |
| `vdi-base-linux` | Debian 13 + XFCE + xrdp | NAT | intnet `lab` | — | imagem-base, desligada; snapshot `base-vdi-pronta` ([docs/vdi](vdi/)) |
| `vdi-pool-01` | clone da base (1 vCPU, 2 GB) | NAT | intnet **`intnet`** (deveria ser `lab`) | — | instância VDI |
| `vdi-clone-01` | clone da base (2 vCPU, 2 GB) | NAT | intnet **`intnet`** (deveria ser `lab`) | — | clone de teste, protegido no agente |

O script `infra/virtualbox/configurar_vms.ps1` confere isso. Sem parâmetros ele só mostra; com `-Aplicar`, corrige as VMs desligadas.

## 6. IP fixo do servidor

O servidor usa `ifupdown` (não tem NetworkManager). Modelo: [infra/rede/interfaces.example](../infra/rede/interfaces.example).

| Placa | Rede | Configuração |
|---|---|---|
| `enp0s3` | NAT | `dhcp` (`allow-hotplug`) |
| `enp0s8` | `lab` | `192.168.100.10/24`, sem gateway |
| `enp0s9` | host-only | `192.168.56.10/24`, sem gateway |

```bash
sudo cp infra/rede/interfaces.example /etc/network/interfaces
sudo systemctl restart networking
ip -br addr && ip route
```

## 7. Serviços do servidor

Todos instalados pelo `infra/setup_servidor.sh` (etapas `--pacotes`, `--servicos` e `--dns-dhcp`).

| Serviço | Pacote (versão no servidor) | Configuração | Modelo no repositório |
|---|---|---|---|
| DNS | `bind9` 9.20.30 | `/etc/bind/named.conf.options`, `named.conf.local`, `db.empresa.test`, `db.192.168.100` | `infra/bind9/` |
| DHCP | `kea-dhcp4-server` 2.6.3 | `/etc/kea/kea-dhcp4.conf` (root:_kea 640) | `infra/kea/` |
| Site | `apache2` 2.4.68 | `000-default`, raiz `/var/www/html` | — (padrão do pacote) |
| FTP | `vsftpd` 3.0.5 | `/etc/vsftpd.conf`, `/etc/vsftpd.user_list` | `infra/servicos/vsftpd.*` |
| SMTP | `postfix` 3.10.13 | `main.cf` (`postconf -n`), `/etc/postfix/clientes-n1` | `infra/servicos/postfix*` |
| IMAP | `dovecot-imapd` 2.4.1 | `/etc/dovecot/conf.d/99-laboratorio.conf` | `infra/servicos/dovecot-99-laboratorio.conf.example` |
| SSH | `openssh-server` 10.0 | `PasswordAuthentication yes`, `PermitRootLogin no` | — |
| Painel | Django 6.1.3 em venv | `meu_projeto_django/.env` | `.env.example` |

### 7.1 BIND9

- **Somente autoritativo.** Tem `recursion no`, escuta em `127.0.0.1` e `192.168.100.10`, e `allow-query` libera só a ACL `rede_lab` (`127.0.0.1`, `::1`, `192.168.100.0/24`).
- **Zonas em `/etc/bind/`.** Ficam ali, e não em `zones/`, porque são esses os caminhos que o painel edita (`ZONES` em `bind_service.py`).
- **Serial no formato `AAAAMMDDNN`.** O painel o incrementa a cada alteração.
- **Sem transferência de zona.** As duas zonas têm `allow-transfer { none; }`.

### 7.2 Kea DHCPv4

- Escuta só na `enp0s8` (`dhcp-socket-type raw`).
- Sub-rede `192.168.100.0/24` (id 1), faixa `.100`–`.150`.
- Opções: DNS `192.168.100.10` e domínio `empresa.test`.
- Tempos: concessão 3600 s, renovação 1800 s, rebind 2700 s.
- Concessões em `memfile` (`/var/lib/kea/kea-leases4.csv`, limpeza a cada 3600 s).
- Log em `/var/log/kea/kea-dhcp4.log` (10 MB × 5 arquivos).
- O arquivo é JSON puro, sem comentários, porque o painel o lê com `json.loads`.

### 7.3 Apache e vsftpd (aba Arquivos)

- O vsftpd aceita só usuários locais listados em `/etc/vsftpd.user_list`.
- O vsftpd prende cada usuário em `local_root=/var/www/html` (com `chroot`) e permite escrita, com modo passivo nas portas 30000–30010.
- `/var/www/html` pertence ao usuário do painel e ao grupo `www-data` (755), para que o FTP grave e o Apache publique.

### 7.4 Postfix e Dovecot (aba E-mail)

- **Postfix.** Atende como `mail.empresa.test` (domínio `empresa.test`), escuta em `127.0.0.1` e `192.168.100.10` e entrega em `~/Maildir/`.
- **Quem pode enviar.** A tabela `cidr:/etc/postfix/clientes-n1` aceita `127.0.0.0/8` e `192.168.100.0/24` e recusa o resto.
- **Dovecot.** Só IMAP, em `127.0.0.1` e `192.168.100.10`, com autenticação `plain login` sem TLS (`ssl = no`), aceitável apenas na rede isolada.

### 7.5 Portas

| Porta | Serviço | Escuta em |
|---|---|---|
| 21/tcp | vsftpd | todas |
| 22/tcp | sshd | todas |
| 25/tcp | Postfix | `127.0.0.1`, `192.168.100.10` |
| 53/tcp+udp | named | `127.0.0.1`, `192.168.100.10` |
| 67/udp | Kea | `enp0s8` |
| 80/tcp | Apache | todas |
| 110, 143/tcp | Dovecot | `127.0.0.1`, `192.168.100.10` |
| 953/tcp | rndc (controle do named) | `127.0.0.1` |
| 8000/tcp | painel Django (`runserver 0.0.0.0:8000`) | todas, quando rodando |
| 139, 445/tcp | Samba (fora do projeto) | todas |

## 8. Privilégios

O painel roda como usuário comum e chega ao root de dois jeitos (detalhes em [arquitetura.md](arquitetura.md#4-integrações-com-o-sistema-operacional) e [ADR 0003](adr/0003-privilegios-sudoers.md)):

1. **`sudo -n`, sem senha.** Usado por `bind_service.py` e `kea_service.py`. As regras desejadas estão em [infra/sudoers/console-redes.example](../infra/sudoers/console-redes.example), com caminhos e argumentos exatos.
2. **SSH com senha e `sudo -S`.** Usado pelas abas SSH e Logs. Depende de o usuário estar no grupo `sudo`.

No servidor, o usuário do painel também está no grupo `_kea`. Isso permite ler o `kea-dhcp4.conf` e rodar `kea-dhcp4 -t` sem sudo (veja o achado 7).

## 9. Achados da revisão

Revisão feita em 16/12/2026, só com leitura (nenhuma configuração foi alterada no servidor).

| # | Achado | Impacto | Correção sugerida |
|---|---|---|---|
| 1 | `vdi-pool-01` e `vdi-clone-01` com a placa 2 na rede interna `intnet` | não recebem IP nem DNS do servidor | com a VM desligada: `VBoxManage modifyvm <vm> --intnet2 lab`; para os próximos clones, refazer o snapshot da base com a placa 2 em `lab` |
| 2 | `vdi-clone-01` com 2 vCPU e 2 GB, fora dos perfis | não segue a política de perfis | manter como VM de teste protegida (já está em `PROTECTED_VMS`) ou remover |
| 3 | `enp0s3` (NAT) desligada, sem rota padrão | servidor sem internet: `apt` não funciona | `sudo ifup enp0s3` (a placa tem `allow-hotplug`; confira se o cabo virtual está conectado na VM) |
| 4 | `/etc/network/interfaces` com o bloco `enp0s9` duplicado (`auto` e `allow-hotplug`) | aviso no boot; risco de configuração dupla | usar `infra/rede/interfaces.example` |
| 5 | sudoers aponta `named-checkzone` e `named-checkconf` para `/usr/sbin`, mas no Debian 13 eles estão em `/usr/bin` | **a aba DNS não consegue salvar**: `sudo -n named-checkzone` responde "a password is required" (testado) | `sudo bash infra/setup_servidor.sh --sudoers` |
| 6 | sudoers libera `/usr/bin/install` e `/usr/bin/journalctl` sem argumentos e `tail -n *` | `sudo install` sem senha sobrescreve qualquer arquivo: equivale a root | regras exatas do modelo; depois remover `/etc/sudoers.d/django-bind` e `/etc/sudoers.d/levisomeone-dhcp` |
| 7 | `sudo kea-dhcp4 -t` falha com "Unable to open file" (AppArmor nega `dac_override` ao root) | o painel ignora esse erro, então o teste de sintaxe não acontece de fato | validar como `_kea` (`runuser -u _kea -- kea-dhcp4 -t ...`) ou sem sudo, já que o usuário está no grupo `_kea` |
| 8 | `ALLOWED_HOSTS` não inclui `192.168.56.10` | `http://192.168.56.10:8000` responde `DisallowedHost`; só funciona pelo túnel do VS Code (`localhost`) | `DJANGO_ALLOWED_HOSTS` no `.env` (o modelo já inclui) |
| 9 | painel iniciado à mão, sem unidade systemd | não volta sozinho após reiniciar a VM | `setup_servidor.sh --systemd` (opcional) |
| 10 | Postfix se apresenta como `mail.empresa.test`, mas a zona só tem `correio` | `mail.empresa.test` não resolve | criar `mail IN A 192.168.100.10` ou `myhostname = correio.empresa.test` |
| 11 | zona reversa só tem o PTR do `.10` | `dig -x 192.168.100.20` sem resposta | adicionar `20 IN PTR ubuntu-cliente.empresa.test.` pela aba DNS |
| 12 | Dovecot com `mail_path = /Maildir`, enquanto o Postfix entrega em `~/Maildir/` | numa instalação nova, a aba E-mail pode não achar as mensagens | `mail_path = %{home}/Maildir` (nota no modelo) |
| 13 | Samba (`smbd`/`nmbd`) ativo em todas as placas | serviço fora do escopo exposto na host-only e na `lab` | desativar se não for usado: `sudo systemctl disable --now smbd nmbd` |

Os achados de segurança do código do painel estão em [operacao.md, seção 7](operacao.md#7-segurança-pontos-a-corrigir).

## 10. Recriar o ambiente do zero

1. No Windows: crie a host-only `192.168.56.1/24` e as VMs da [seção 5](#5-máquinas-virtuais); confira com `configurar_vms.ps1`.
2. Instale o Debian 13 na `Debianuse` (usuário comum no grupo `sudo`) e entre por `ssh -p 2222 <usuario>@127.0.0.1`.
3. Clone o repositório e aplique `infra/rede/interfaces.example`.
4. Rode `sudo bash infra/setup_servidor.sh --tudo`.
5. Preencha as senhas no `.env` e crie os usuários do painel ([README, 5.5 e 5.6](../README.md#55-preencher-as-senhas-no-env)).
6. Suba o painel e rode `sudo bash infra/scripts/healthcheck.sh`.
7. Ligue o `Ubuntuuser` e confira o IP `192.168.100.20` e a resolução de `site.empresa.test`.
