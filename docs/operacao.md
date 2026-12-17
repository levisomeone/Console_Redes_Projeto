# Operação

Como subir, parar, usar, diagnosticar e manter o Console Redes no dia a dia. Os comandos indicam onde rodam: **servidor** (Debian, pelo terminal do VS Code Remote-SSH) ou **Windows** (PowerShell).

## 1. Subir e parar

### Ordem de subida

```text
1 VMs → 2 serviços do Debian → 3 vdi-backend → 4 vdi-drift-service → 5 painel Django → 6 agente VDI (se for usar Labs)
```

| # | Onde | Comando | Observação |
|---|---|---|---|
| 1 | Windows | ligar `Debianuse`, depois `Ubuntuuser` e as `vdi-pool-*` | o servidor primeiro: os outros pedem IP a ele |
| 2 | servidor | `sudo systemctl start named kea-dhcp4-server apache2 vsftpd postfix dovecot ssh` | normalmente já sobem no boot |
| 3 | servidor | só na 1ª vez: `cd ~/Console_Redes_Projeto/vdi-backend && ../meu_projeto_django/venv/bin/python init_db.py` | cria `vdi_lab.db` |
| 4 | servidor | só na 1ª vez: aba **Integridade › Registrar / Atualizar Baseline** | cria `drift.db` |
| 5 | servidor | `cd ~/Console_Redes_Projeto/meu_projeto_django && venv/bin/python manage.py runserver 0.0.0.0:8000` | deixe o terminal aberto; `Ctrl+C` para parar |
| 6 | Windows | `python infra\windows\vdi_agent.py list` | só para operar VMs |

Os passos 3 e 4 existem porque `vdi-backend` e `vdi-drift-service` não são processos. Eles só precisam do banco criado; quem os executa é o Django, no passo 5.

### Com systemd (opcional)

Se o `setup_servidor.sh --systemd` foi rodado, o painel sobe sozinho no boot:

```bash
sudo systemctl start|stop|restart|status console-django
journalctl -u console-django -f
```

### Parar tudo

`Ctrl+C` no `runserver` (ou `sudo systemctl stop console-django`) e depois desligue as VMs pelo sistema (`sudo poweroff`). Os serviços do Debian não precisam ser parados à mão.

## 2. Logs

| O quê | Onde | Comando (servidor) |
|---|---|---|
| Painel (`runserver`) | terminal onde ele roda, ou o journal se for systemd | `journalctl -u console-django -n 100` |
| BIND9 | journal | `sudo journalctl -u named -n 50` (a aba DNS mostra as últimas 15 linhas) |
| Kea | `/var/log/kea/kea-dhcp4.log` | `sudo tail -n 40 /var/log/kea/kea-dhcp4.log` (aba DHCP) |
| Apache | `/var/log/apache2/` | `sudo tail /var/log/apache2/access.log` |
| vsftpd | `/var/log/vsftpd.log` | `sudo tail /var/log/vsftpd.log` |
| Postfix e Dovecot | journal | `sudo journalctl -u postfix -u dovecot -n 50` (aba E-mail, histórico) |
| Visão geral | aba **Logs** (`logs.html`) | junta apache2, postfix, ssh e sistema pelo `journalctl` |
| Auditoria VDI | `vdi_lab.db`, tabela `audit_log` | aba Labs (`/labs/?audit_view=1`) |
| Eventos de integridade | `drift.db`, tabela `drift_events` | aba Integridade |

## 3. Acesso ao painel

| De onde | Endereço | Requisito |
|---|---|---|
| Windows, pelo VS Code | `http://localhost:8000` | Remote-SSH conectado (ele encaminha a porta 8000) |
| Windows, direto | `http://192.168.56.10:8000` | `192.168.56.10` em `DJANGO_ALLOWED_HOSTS` |
| Cliente na rede `lab` | `http://192.168.100.10:8000` | — |

## 4. Rotinas por aba

### 4.1 DNS

1. Aba **DNS** (admin ou operador): escolha a zona, adicione, edite ou remova o registro e salve.
2. O painel incrementa o serial, valida com `named-checkzone`, guarda o backup em `dns_backup/`, instala, confere o `named-checkconf` e recarrega o `named`.
3. Confira de um cliente: `dig @192.168.100.10 <nome>.empresa.test +short`.
4. Para voltar atrás, escolha um backup na própria aba (**restaurar**). A restauração também passa pela validação e gera serial novo.

Tipos aceitos: A, AAAA, CNAME, MX, PTR, NS. TTL de 1 a 604800 s.

### 4.2 DHCP

1. Aba **DHCP** (admin ou operador): cria, edita e remove reservas por MAC; mostra a faixa, as concessões ativas e o log; faz backup manual (**backup agora**) e restaura backups.
2. Cada alteração gera um backup em `dhcp_backup/`. Depois o painel grava, testa e reinicia o `kea-dhcp4-server`; se algo falhar, volta a versão anterior. A faixa dinâmica não é editada pelo painel: mude-a no `kea-dhcp4.conf` (modelo em `infra/kea/`).
3. No cliente, renove o IP: `sudo dhclient -r && sudo dhclient` ou `sudo networkctl renew <placa>`.

### 4.3 Labs (VDI)

1. **Cotas.** Só donos cadastrados em `user_quotas` podem pedir VM. O `init_db.py` cadastra `aluno1` (1 VM, 2 GB) e `aluno2` (1 VM, 4 GB); no servidor também existe `pedro2admin` (2 VMs, 6 GB). Para incluir outro dono:

   ```bash
   sqlite3 vdi-backend/vdi_lab.db "INSERT OR IGNORE INTO user_quotas VALUES ('<usuario>', 1, 2, 4096);"
   ```

2. **Pedir.** Em **Solicitar e Reservar**, informe dono, imagem, perfil e, se quiser, um `operation_id`. Repetir o mesmo `operation_id` não cria outra reserva (idempotência). A reserva é recusada se faltar cota ou capacidade no pool (2 VMs, 2 vCPUs, 6 GB no total).
3. **Preparar.** O botão **Preparar** só funciona para o dono da reserva. A instância passa a `provisioning` com o nome `vdi-pool-<operation_id>`.
4. **Criar a VM no Windows** com o mesmo nome:

   ```powershell
   cd infra\windows
   python vdi_agent.py clone vdi-pool-op-1234abcd
   python vdi_agent.py configure vdi-pool-op-1234abcd 1vcpu-2gb
   & "C:\Program Files\Oracle\VirtualBox\VBoxManage.exe" modifyvm vdi-pool-op-1234abcd --intnet2 lab
   python vdi_agent.py start vdi-pool-op-1234abcd
   python vdi_agent.py status vdi-pool-op-1234abcd     # anote o UUID
   ```

5. **Marcar como pronta.** A página ainda não tem botão para isso. Pelo servidor:

   ```bash
   cd ~/Console_Redes_Projeto/vdi-backend
   ../meu_projeto_django/venv/bin/python -c "from provisioner import record_vm_started, mark_vm_ready; record_vm_started('vdi-pool-op-1234abcd', '<uuid>', '192.168.100.1xx', actor='<dono>'); mark_vm_ready('vdi-pool-op-1234abcd', actor='<dono>')"
   ```

6. **Reconciliar.** Em **Reconciliar Agora**, informe as VMs ligadas, separadas por vírgula (saída de `vdi_agent.py list`). Instâncias `ready` que não estão na lista viram `stopped`, e as `stopped` que estão na lista voltam a `ready`.
7. **Excluir.** **Excluir** no painel (dono ou admin) marca `deleted`; no Windows, `python vdi_agent.py delete <vm> --uuid <uuid>` remove a VM e o disco.

Política da imagem-base: [docs/vdi/politica-imagem-base.md](vdi/politica-imagem-base.md).

### 4.4 Integridade

| Quando | Botão | O que acontece |
|---|---|---|
| Depois de aprovar uma mudança nos alvos | Registrar / Atualizar Baseline | grava o SHA-256 atual como referência |
| Rotina ou antes de uma entrega | Verificar Drift | compara cada alvo com a baseline: `ok`, `drift_detected` ou `missing` |
| Para guardar prova | Gerar Pacote de Evidência | cria `evidence/evidence_<data>.tar.gz` |
| Para conferir um pacote | Verificar Pacote | recalcula os hashes e compara com o `manifest.json` |

Os pacotes de `evidence/` vão para o Git (veja [rastreabilidade.md](rastreabilidade.md)). Para inspecionar fora do painel: `tar tzf evidence/<pacote>.tar.gz`.

### 4.5 Arquivos e E-mail

- **Arquivos:** o upload vai por FTP para `/var/www/html` e o arquivo fica acessível em `http://site.empresa.test/<arquivo>`.
- **E-mail:** o envio usa o Postfix local. O painel guarda uma cópia na caixa IMAP do usuário configurado em `MAIL_USER`.

### 4.6 Usuários do painel

```bash
cd ~/Console_Redes_Projeto/meu_projeto_django
venv/bin/python manage.py createsuperuser
venv/bin/python manage.py changepassword <usuario>
```

O perfil vem do grupo do Django (`admin`, `operador` ou `leitor`; regra em `core/perfis.py`). Superusuário é sempre admin; `pedro2admin`, `operador1` e `leitor1` sem grupo mantêm o perfil antigo, e qualquer outro usuário sem grupo é leitor. Para pôr alguém num grupo:

```bash
venv/bin/python manage.py shell -c "from django.contrib.auth.models import User, Group; g,_=Group.objects.get_or_create(name='operador'); User.objects.get(username='maria').groups.add(g)"
```

A administração padrão do Django (`/admin/`) também edita os grupos.

## 5. Diagnóstico

Comece sempre por `sudo bash infra/scripts/healthcheck.sh`.

| Sintoma | Causa provável | Como confirmar | Solução |
|---|---|---|---|
| `ImproperlyConfigured: DJANGO_SECRET_KEY` ao subir | `.env` ausente ou sem a chave | `ls -l meu_projeto_django/.env` | `setup_servidor.sh --venvs` ou copiar o `.env.example` |
| Painel não abre no Windows | `runserver` parado ou ouvindo só em `127.0.0.1` | `ss -ltnp \| grep 8000` | rodar com `0.0.0.0:8000` |
| `DisallowedHost` | IP de acesso fora de `DJANGO_ALLOWED_HOSTS` | mensagem na tela | incluir no `.env` e reiniciar |
| DNS: "Falha na validação da zona" com "a password is required" | sudoers com `/usr/sbin/named-checkzone` | `sudo -n named-checkzone empresa.test /etc/bind/db.empresa.test` | `setup_servidor.sh --sudoers` |
| DNS: nome novo não resolve | serial não subiu ou `named` não recarregou | `dig @192.168.100.10 empresa.test SOA +short` | salvar de novo pela aba; `sudo systemctl reload named` |
| DHCP: cliente sem IP | placa 2 fora da `lab`, Kea parado ou faixa esgotada | `configurar_vms.ps1`; `systemctl status kea-dhcp4-server`; aba DHCP | corrigir a rede da VM; reiniciar o Kea |
| DHCP: alteração "aplicada" mas Kea não sobe | o teste `kea-dhcp4 -t` foi pulado (AppArmor) e o JSON tem erro lógico | `runuser -u _kea -- kea-dhcp4 -t /etc/kea/kea-dhcp4.conf` | restaurar backup pela aba DHCP |
| Labs: "usuario_sem_cota" | dono sem linha em `user_quotas` | `sqlite3 vdi-backend/vdi_lab.db "select * from user_quotas"` | inserir a cota ([4.3](#43-labs-vdi)) |
| Labs: "nao tem permissao sobre a reserva" | quem clicou em Preparar não é o dono | auditoria (`auth_denied`) | entrar como o dono |
| Labs ou Integridade: `ModuleNotFoundError` | `VDI_BACKEND_DIR`/`VDI_DRIFT_DIR` errados | `grep VDI_ .env` | corrigir o caminho absoluto |
| Arquivos: erro 530 no FTP | senha errada ou usuário fora do `user_list` | `sudo tail /var/log/vsftpd.log` | conferir `FTP_PASS` e `/etc/vsftpd.user_list` |
| E-mail: caixa vazia | `mail_path` do Dovecot diferente de `~/Maildir` | `ls ~/Maildir/new` | ver nota em `infra/servicos/dovecot-99-laboratorio.conf.example` |
| SSH/Logs: tela sem dados | `SSH_PASS` errado ou usuário fora do grupo `sudo` | `ssh <usuario>@192.168.100.10` | conferir o `.env` |
| `apt` falha | NAT desligada | `ip route` sem `default` | `sudo ifup enp0s3` |

## 6. Backup e restauração

| O quê | Backup | Restauração |
|---|---|---|
| Zonas DNS | automático a cada alteração, em `meu_projeto_django/dns_backup/` | aba DNS (restaurar) |
| `kea-dhcp4.conf` | automático a cada alteração, em `meu_projeto_django/dhcp_backup/` | aba DHCP (restaurar) |
| Configurações do sistema | `setup_servidor.sh` copia para `/var/backups/console-redes/<data-hora>/` antes de sobrescrever | `sudo cp -a /var/backups/console-redes/<data>/etc/bind/. /etc/bind/` |
| Bancos do painel e módulos | manual | `cp db.sqlite3 vdi_lab.db drift.db` para fora do repositório, com o painel parado |
| Estado real das configs | `sudo bash infra/scripts/coletar_configs.sh` → `infra/coletado/<host>/` | referência para comparar |

Nenhum backup do painel vai para o Git: eles ficam no `.gitignore`.

## 7. Segurança: o que já foi corrigido e o que falta

**Corrigido na cópia do GitHub em 16/12/2026** (o servidor do laboratório ainda roda a versão antiga):

| Onde | Antes | Agora |
|---|---|---|
| `core/views.py`, `ssh_view` | hostname digitado entrava sem validação num comando com `sudo` (injeção de comando como root) | validado por `HOSTNAME_RE` antes de abrir o SSH; argumentos com `shlex.quote`; só `hostnamectl set-hostname` |
| `core/views.py` (SSH e Logs) | senha em `echo <senha> \| sudo -S` na linha de comando | `_ssh_sudo()`: senha enviada pelo stdin do canal (`sudo -S -p ''`), nunca na linha de comando |
| `core/views.py` | `logs_tecnicos_view` e `login_personalizado_view` definidas duas vezes; a versão de logs que valia não barrava o Leitor | uma definição de cada; `/logs/` com `@apenas_nao_leitores` e `/api/logs/`, `/api/postfix/historico/` respondem 403 ao Leitor |
| `core/labs_views.py`, `core/drift_views.py` | `/labs/` e `/integridade/` sem login: qualquer um na porta 8000 criava reservas e baseline | `@login_required` + `@somente_administrador` (mesma regra do menu) |
| `dhcp_manager/kea_service.py` | `sudo kea-dhcp4 -t` barrado pelo AppArmor e o erro ignorado: na prática não havia validação | testa primeiro sem sudo, como o usuário da aplicação no grupo `_kea` (`setup_servidor.sh --sudoers` faz o `usermod`); se não conseguir ler o arquivo, avisa na tela |
| `.env.example` | `FTP_HOST=127.0.0.1`; `MAIL_USER/MAIL_PASS` | `FTP_HOST=192.168.100.10`; `MAIL_USER/MAIL_PASS`, como na seção 7 do relatório |

**Corrigido em 17/12/2026** (também só na cópia do GitHub):

| Onde | Antes | Agora |
|---|---|---|
| `core/views.py` | `paramiko.AutoAddPolicy()` aceitava qualquer chave de host | `_novo_cliente_ssh()`: `load_system_host_keys()` + `RejectPolicy()`; o `setup_servidor.sh` registra a chave com `ssh-keyscan`. `SSH_ACEITAR_CHAVE_NOVA=True` no `.env` só para o primeiro teste |
| `core/perfis.py` e templates | perfis decididos pelo nome de usuário em vários lugares | grupos do Django `admin`, `operador`, `leitor` (veja [4.6](#46-usuários-do-painel)); `pedro2admin`, `operador1` e `leitor1` sem grupo continuam como antes; outro usuário sem grupo vira leitor |
| `bind_service.py`, `kea_service.py` | arquivos candidatos com nome fixo em `/tmp` (outro usuário poderia trocá-los) | pasta privada `meu_projeto_django/work/` (modo 700); as regras sudo apontam para ela |
| `kea_service.py`, `restore_backup` | restaurar um backup não passava pelo `kea-dhcp4 -t` | valida antes do restart; se reprovar, volta a configuração anterior |
| `core/settings.py` | cookies sem `SameSite`/`Secure` | `HttpOnly` e `SameSite=Lax` sempre; `DJANGO_HTTPS=True` liga `Secure`, redirecionamento e HSTS |
| `requirements.txt` | `requests` importado sem uso | removido |
| `vdi-backend/tests/` | o roteiro das seis verificações do relatório não estava no repositório | `python -m unittest discover -s tests -v` (banco temporário) |

**Ainda falta:**

| # | Onde | Problema | Correção sugerida |
|---|---|---|---|
| 1 | `/etc/sudoers.d/*` do servidor | `install` e `journalctl` liberados com qualquer argumento; `named-check*` apontando para `/usr/sbin` | instalar `infra/sudoers/console-redes.example` (`setup_servidor.sh --sudoers`) e remover as regras antigas |
| 2 | servidor web | `runserver` sem TLS | fora do laboratório: gunicorn atrás do Apache com HTTPS e `DJANGO_HTTPS=True`, `DJANGO_DEBUG=False` |
| 3 | `core/labs_views.py` | o campo "proprietário" é livre: o admin reserva em nome de qualquer dono | aceitável enquanto só o admin acessa `/labs/` |

## 8. Diferenças entre o servidor e o repositório

A versão publicada no GitHub foi ajustada para não expor segredos. O comportamento é o mesmo do servidor, desde que o `.env` exista com os mesmos valores.

| Arquivo | No servidor | No repositório |
|---|---|---|
| `core/settings.py` | `SECRET_KEY` escrita no código; `DEBUG` e `ALLOWED_HOSTS` fixos | lê `DJANGO_SECRET_KEY` (obrigatória), `DJANGO_DEBUG` e `DJANGO_ALLOWED_HOSTS` do `.env`; mesmos padrões |
| `core/views.py` | usuário e senha de FTP, IMAP e SSH escritos no código | lidos do `.env` (`FTP_*`, `SMTP_*`, `IMAP_*`, `SSH_*`) |
| `templates/login.html` | botões "Preenchimento Rápido" com usuário e senha de teste | removidos (botões e script) |
| `dns_manager/bind_service.py` | backup em `~/meu_projeto_django/dns_backup` | `DNS_BACKUP_DIR`, padrão `<projeto>/dns_backup` (mesmo lugar) |
| `dhcp_manager/kea_service.py` | backup em `/home/pedro2/meu_projeto_django/dhcp_backup` | `DHCP_BACKUP_DIR`, padrão `<projeto>/dhcp_backup` (mesmo lugar) |
| `core/drift_views.py` | módulo em `~/vdi-drift-service` | `VDI_DRIFT_DIR`, mesmo padrão |
| Pastas | `~/meu_projeto_django`, `~/vdi-backend`, `~/vdi-drift-service` | as três dentro do clone; o `.env` aponta os caminhos |
| Fora do Git | — | `db.sqlite3`, `vdi_lab.db`, `drift.db`, `dns_backup/`, `dhcp_backup/`, `venv/`, `__pycache__/` |

**Para levar a versão do repositório ao servidor:** crie primeiro `meu_projeto_django/.env` (a partir do `.env.example`) com a mesma `SECRET_KEY` de hoje, para não invalidar sessões, e com as senhas atuais. Só então troque o código.

## 9. Checklists

**Antes de cada commit**

- [ ] `python3 infra/scripts/preparar_modulos.py` termina com `0 erro(s)`
- [ ] `git status` não mostra `.env`, `*.db`, `db.sqlite3`, `venv/`, backups nem discos de VM
- [ ] mudou configuração do servidor? atualizar o modelo em `infra/` ou rodar `coletar_configs.sh`

**Antes de uma entrega ou apresentação**

- [ ] `sudo bash infra/scripts/healthcheck.sh` sem falhas
- [ ] aba Integridade: Verificar Drift e Gerar Pacote de Evidência
- [ ] evidências salvas em `docs/evidencias/` ([como gerar](evidencias/README.md))
- [ ] tag no Git ([rastreabilidade.md, seção 4](rastreabilidade.md#4-rastreabilidade-de-versão))
