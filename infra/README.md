# infra/ — infraestrutura do Console Redes

Tudo o que é preciso para recriar o servidor Debian e conferir o VirtualBox, **sem segredos**. Os arquivos `*.example` são cópias das configurações reais do servidor `Debianuse` (conferidas em 16/12/2026), com comentários. O plano de endereçamento está em [docs/infraestrutura.md](../docs/infraestrutura.md).

## Conteúdo

| Caminho | O que é | Destino no servidor | Como validar |
|---|---|---|---|
| `setup_servidor.sh` | instala pacotes e serviços, aplica DNS/DHCP, cria o venv e o `.env`, instala sudoers e (opcional) systemd | — | `sudo bash infra/setup_servidor.sh --help` |
| `bind9/named.conf.options.example` | ACL `rede_lab`, escuta, sem recursão | `/etc/bind/named.conf.options` | `sudo named-checkconf` |
| `bind9/named.conf.local.example` | zonas `empresa.test` e `100.168.192.in-addr.arpa` | `/etc/bind/named.conf.local` | `sudo named-checkconf` |
| `bind9/db.empresa.test.example` | zona direta (NS, A, MX) | `/etc/bind/db.empresa.test` | `named-checkzone empresa.test <arquivo>` |
| `bind9/db.192.168.100.example` | zona reversa | `/etc/bind/db.192.168.100` | `named-checkzone 100.168.192.in-addr.arpa <arquivo>` |
| `kea/kea-dhcp4.conf.example` | sub-rede, faixa `.100–.150`, reserva do cliente, log (JSON puro) | `/etc/kea/kea-dhcp4.conf` | `sudo runuser -u _kea -- kea-dhcp4 -t /etc/kea/kea-dhcp4.conf` |
| `servicos/vsftpd.conf.example`, `vsftpd.user_list.example` | FTP para `/var/www/html` (aba Arquivos) | `/etc/vsftpd.conf`, `/etc/vsftpd.user_list` | `systemctl status vsftpd` |
| `servicos/postfix.postconf.example`, `postfix-clientes-n1.example` | parâmetros do Postfix e clientes permitidos (aba E-mail) | `main.cf` (via `postconf -e`), `/etc/postfix/clientes-n1` | `postconf -n` |
| `servicos/dovecot-99-laboratorio.conf.example` | IMAP na rede `lab` | `/etc/dovecot/conf.d/99-laboratorio.conf` | `doveconf -n` |
| `rede/interfaces.example` | IPs fixos `192.168.100.10` e `192.168.56.10` (ifupdown) | `/etc/network/interfaces` | `ip -br addr` |
| `sudoers/console-redes.example` | comandos exatos que o painel roda com `sudo -n` | `/etc/sudoers.d/console-redes` | `sudo visudo -cf <arquivo>` |
| `systemd/console-django.service` | (opcional) sobe o painel no boot | `/etc/systemd/system/` | `systemctl status console-django` |
| `scripts/preparar_modulos.py` | confere `requirements.txt` e `.env.example` e procura segredos antes do commit | — | `python3 infra/scripts/preparar_modulos.py` |
| `scripts/healthcheck.sh` | confere serviços, portas, DNS, DHCP, módulos, painel e rede (só leitura) | — | `sudo bash infra/scripts/healthcheck.sh` |
| `scripts/coletar_configs.sh` | copia as configs reais, sem segredos, para `infra/coletado/<host>/` | — | revisar com `git diff` |
| `virtualbox/configurar_vms.ps1` | confere e corrige as placas de rede das VMs (Windows) | — | executar sem `-Aplicar` |
| `windows/vdi_agent.py` | agente do host que executa o `VBoxManage` para as VMs VDI | Windows | `python vdi_agent.py list` |

## Etapas do `setup_servidor.sh`

| Opção | Faz |
|---|---|
| `--pacotes` | `bind9`, `bind9-utils`, `bind9-dnsutils`, `kea-dhcp4-server`, `python3-venv`, `python3-pip`, `sqlite3`, `git`, `curl`, `jq` |
| `--servicos` | `apache2`, `vsftpd`, `postfix`, `dovecot-imapd`, `openssh-server` + modelos de `servicos/` |
| `--dns-dhcp` | modelos de `bind9/` e `kea/`, validação e reinício (troca a placa do Kea por `LAB_INTERFACE`, padrão `enp0s8`) |
| `--venvs` | venv único em `meu_projeto_django/venv` com os 3 `requirements.txt`, `.env` com chave nova e caminhos, `init_db.py`, baseline do drift, `migrate` |
| `--sudoers` | renderiza e valida `sudoers/console-redes.example`; avisa se os arquivos antigos do servidor ainda existem |
| `--systemd` | renderiza e habilita `console-django.service` |
| `--tudo` | todas as anteriores |

Antes de sobrescrever qualquer arquivo do sistema, o script copia o original para `/var/backups/console-redes/<data-hora>/`. Ele não altera um `.env` que já existe.

## Marcadores `@...@`

| Marcador | Onde | Valor |
|---|---|---|
| `@SERVICE_USER@` | sudoers, systemd, `vsftpd.user_list` | usuário que chamou o `sudo` (ou `SERVICE_USER=...`) |
| `@SERVICE_GROUP@` | systemd | grupo principal desse usuário |
| `@DJANGO_DIR@` | sudoers, systemd | `<clone>/meu_projeto_django` (o caminho não pode ter espaços) |

## Modelo x coletado

- `bind9/`, `kea/`, `servicos/`, `rede/`, `sudoers/`, `systemd/`: **estado desejado**, o que o setup instala.
- `coletado/<host>/`: **estado real** num dia específico, gerado por `scripts/coletar_configs.sh`. Serve de evidência e de comparação.

As diferenças conhecidas entre o modelo e o servidor estão em [docs/infraestrutura.md, seção 9](../docs/infraestrutura.md#9-achados-da-revisão).
