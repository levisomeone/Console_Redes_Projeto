import os
import re
import shlex
import socket
import psutil
import time
import imaplib
import email
from email.header import decode_header
from email.utils import formatdate
import smtplib
from datetime import datetime
from ftplib import FTP
import paramiko
from django.contrib.auth.decorators import login_required, user_passes_test
from django.contrib import messages
from django.contrib.auth import authenticate, login
from django.shortcuts import render, redirect
from django.contrib.auth.models import User
from django.http import JsonResponse, HttpResponseForbidden, Http404, FileResponse

from .perfis import perfil_de

# Configurações lidas do ambiente (.env carregado em core/settings.py).
# Modelo com todas as variáveis: meu_projeto_django/.env.example
TARGET_DIR = os.environ.get('FTP_TARGET_DIR', '/var/www/html')
FTP_HOST = os.environ.get('FTP_HOST', '192.168.100.10')
FTP_USER = os.environ.get('FTP_USER', '')
FTP_PASS = os.environ.get('FTP_PASS', '')

SMTP_HOST = os.environ.get('SMTP_HOST', '127.0.0.1')
SMTP_PORT = int(os.environ.get('SMTP_PORT', '25'))
IMAP_HOST = os.environ.get('IMAP_HOST', '127.0.0.1')
IMAP_PORT = int(os.environ.get('IMAP_PORT', '143'))
MAIL_USER = os.environ.get('MAIL_USER', '')
MAIL_PASS = os.environ.get('MAIL_PASS', '')

# Configurações SSH para o servidor Debian
SSH_HOST = os.environ.get('SSH_HOST', '192.168.100.10')
SSH_PORT = int(os.environ.get('SSH_PORT', '22'))
SSH_USER = os.environ.get('SSH_USER', '')
SSH_PASS = os.environ.get('SSH_PASS', '')
# True só para o primeiro teste: aceita e memoriza a chave de um servidor ainda
# desconhecido. O padrão (False) recusa servidor fora do known_hosts.
SSH_ACEITAR_CHAVE_NOVA = os.environ.get('SSH_ACEITAR_CHAVE_NOVA', 'False').strip().lower() in ('1', 'true', 'yes', 'on')


def _novo_cliente_ssh():
    """Cliente SSH que só conecta se a chave do servidor já estiver no
    ~/.ssh/known_hosts do usuário da aplicação (o setup_servidor.sh registra a
    chave com ssh-keyscan). Assim uma máquina se passando pelo servidor não
    recebe a senha."""
    ssh = paramiko.SSHClient()
    ssh.load_system_host_keys()
    if SSH_ACEITAR_CHAVE_NOVA:
        ssh.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    else:
        ssh.set_missing_host_key_policy(paramiko.RejectPolicy())
    return ssh

# Nome de máquina válido (RFC 1123, um rótulo): letras, números e hífen,
# sem hífen nas pontas, até 63 caracteres. Qualquer outra coisa é recusada
# antes de chegar ao SSH.
HOSTNAME_RE = re.compile(r'^[a-zA-Z0-9]([a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?$')


def _ssh_sudo(ssh, argumentos, timeout=15):
    """Executa um comando com sudo pela sessão SSH aberta.

    Cada argumento passa por shlex.quote, então nada do que vem da tela vira
    shell. A senha vai pelo stdin do canal (sudo -S), e não na linha de
    comando, para não aparecer na lista de processos do servidor.
    Devolve (codigo_de_saida, stdout, stderr).
    """
    linha = "sudo -S -p '' " + " ".join(shlex.quote(str(a)) for a in argumentos)
    stdin, stdout, stderr = ssh.exec_command(linha, timeout=timeout)
    stdin.write(SSH_PASS + "\n")
    stdin.flush()
    stdin.channel.shutdown_write()
    saida = stdout.read().decode('utf-8', errors='ignore')
    erro = stderr.read().decode('utf-8', errors='ignore')
    return stdout.channel.recv_exit_status(), saida, erro

def get_user_role(user):
    """Perfil do usuário: grupos do Django, com os usuários antigos como reserva (core/perfis.py)."""
    return perfil_de(user) or 'leitor'

def eh_administrador(user):
    """Mesma regra do menu lateral (base.html) para Integridade & Drift e Laboratórios VDI."""
    return perfil_de(user) == 'admin'

def somente_administrador(view_func):
    """Recusa no backend quem não é administrador, mesmo que digite a URL direto."""
    def wrapper(request, *args, **kwargs):
        if not eh_administrador(request.user):
            messages.warning(request, "Acesso restrito: esta área é exclusiva do perfil Administrador.")
            return redirect('dashboard')
        return view_func(request, *args, **kwargs)
    return wrapper

def verificar_acesso_ssh(view_func):
    """Bloqueia Operadores e Leitores no SSH com aviso e redirecionamento"""
    def wrapper(request, *args, **kwargs):
        if not request.user.is_authenticated:
            return redirect('login')
        if get_user_role(request.user) in ['operador', 'leitor']:
            messages.warning(request, "Aviso: O seu perfil não tem permissão para aceder à função de Acesso SSH.")
            return redirect('dashboard')
        return view_func(request, *args, **kwargs)
    return wrapper


def login_personalizado_view(request):
    """Tela de login customizada com suporte aos três perfis"""
    if request.method == 'POST':
        username = request.POST.get('username')
        password = request.POST.get('password')
        
        user = authenticate(request, username=username, password=password)
        if user is not None:
            login(request, user)
            return redirect('dashboard')
        else:
            messages.error(request, "Credenciais inválidas. Tente novamente.")

    return render(request, 'login.html')

def is_operator_or_admin(user):
    """Verifica se o utilizador é Administrador (superuser/staff) ou Operador"""
    if user.is_superuser or user.is_staff:
        return True
    return user.groups.filter(name__in=['Administrador', 'Operador']).exists()

def apenas_nao_leitores(view_func):
    """Barra o perfil de Leitor/Aluno de aceder a áreas administrativas (FTP, Serviços, Logs, SSH)"""
    def wrapper(request, *args, **kwargs):
        if not request.user.is_authenticated:
            return redirect('login')
        
        # Perfil Leitor (aluno): bloqueia o acesso e devolve ao dashboard
        if get_user_role(request.user) == 'leitor':
            messages.warning(request, "Acesso restrito: O seu perfil de Aluno tem permissão apenas para a Visão Geral e E-mails.")
            return redirect('dashboard')
            
        return view_func(request, *args, **kwargs)
    return wrapper

def apenas_nao_leitores_api(view_func):
    """Mesma regra de apenas_nao_leitores, para as APIs JSON: responde 403 em vez de redirecionar."""
    def wrapper(request, *args, **kwargs):
        if get_user_role(request.user) == 'leitor':
            return JsonResponse({'erro': 'Perfil de Leitor sem permissão para esta consulta.'}, status=403)
        return view_func(request, *args, **kwargs)
    return wrapper

@login_required(login_url='/admin/login/')
def dashboard_view(request):
    return render(request, 'dashboard.html')

def check_service_port(port):
    """Verifica se uma porta do Debian está ativa"""
    try:
        with socket.create_connection(('127.0.0.1', port), timeout=0.5):
            return True
    except (socket.timeout, ConnectionRefusedError):
        return False

@login_required(login_url='/admin/login/')
def api_system_stats(request):
    """API com métricas reais, diagnóstico de portas e latência HTTP detalhada"""
    try:
        cpu_percent = psutil.cpu_percent(interval=None)
        
        mem = psutil.virtual_memory()
        ram_used = round(mem.used / (1024**3), 1)
        ram_total = round(mem.total / (1024**3), 1)
        ram_percent = mem.percent
        
        disk = psutil.disk_usage(TARGET_DIR)
        disk_used = round(disk.used / (1024**3), 1)
        disk_total = round(disk.total / (1024**3), 1)
        disk_percent = disk.percent
        
        boot_time = datetime.fromtimestamp(psutil.boot_time())
        uptime_delta = datetime.now() - boot_time
        hours = int(uptime_delta.total_seconds() // 3600)
        uptime_str = f"{hours}h"

        http_status = "Inativo"
        http_latency = 0
        try:
            start_time = time.time()
            with socket.create_connection(('127.0.0.1', 80), timeout=1):
                http_latency = round((time.time() - start_time) * 1000, 1)
                http_status = "200 OK"
        except (socket.timeout, ConnectionRefusedError):
            http_status = "Erro / Down"

        services = [
            {'name': 'Apache - HTTP', 'port': 80, 'active': http_status == "200 OK", 'status_code': http_status, 'latency': f"{http_latency} ms"},
            {'name': 'vsftpd - FTP', 'port': 21, 'active': check_service_port(21)},
            {'name': 'Postfix - SMTP', 'port': 25, 'active': check_service_port(25)},
            {'name': 'OpenSSH - SSH', 'port': 22, 'active': check_service_port(22)},
        ]

        data = {
            'cpu': cpu_percent,
            'ram_used': ram_used,
            'ram_total': ram_total,
            'ram_percent': ram_percent,
            'disk_used': disk_used,
            'disk_total': disk_total,
            'disk_percent': disk_percent,
            'uptime': uptime_str,
            'services': services,
            'http_latency': f"{http_latency} ms",
            'http_status': http_status,
            'timestamp': datetime.now().strftime('%H:%M:%S')
        }
        return JsonResponse(data)
    except Exception as e:
        return JsonResponse({'error': str(e)}, status=500)

@login_required(login_url='/admin/login/')
@apenas_nao_leitores
def arquivos_view(request):
    # Verifica o papel do utilizador atual (Admin, Operador ou Leitor)
    role = get_user_role(request.user)
    is_leitor = (role == 'leitor')

    # Se for POST (tentativa de upload) e for leitor, bloqueia a ação imediatamente
    if request.method == 'POST':
        if is_leitor:
            messages.error(request, "Acesso negado: O perfil de Leitor não tem permissão para enviar ou modificar ficheiros via FTP.")
            return redirect('arquivos')

        uploaded_file = request.FILES.get('file')
        if uploaded_file:
            filename = uploaded_file.name

            if '/' in filename or '\\' in filename or '..' in filename:
                messages.error(request, "Nome de arquivo inválido.")
                return redirect('arquivos')

            try:
                # Usa as variáveis globais FTP_HOST, FTP_USER, FTP_PASS configuradas no teu projeto
                ftp = FTP(FTP_HOST, timeout=10)
                ftp.login(user=FTP_USER, passwd=FTP_PASS)
                ftp.set_pasv(True)
                ftp.storbinary(f'STOR {filename}', uploaded_file.file)
                ftp.quit()
                
                messages.success(request, f"Arquivo '{filename}' enviado com sucesso via FTP (`vsftpd`)!")
            except Exception as e:
                messages.error(request, f"Erro na transferência FTP: {str(e)}")

        return redirect('arquivos')

    # Listagem de ficheiros (disponível para todos, mas o leitor não terá os botões de ação no HTML)
    files_list = []
    if os.path.exists(TARGET_DIR):
        for entry in os.scandir(TARGET_DIR):
            if entry.is_file():
                stat = entry.stat()
                size_bytes = stat.st_size
                if size_bytes < 1024:
                    size_str = f"{size_bytes} B"
                elif size_bytes < 1024 * 1024:
                    size_str = f"{size_bytes / 1024:.1f} KB"
                else:
                    size_str = f"{size_bytes / (1024 * 1024):.1f} MB"

                files_list.append({
                    'name': entry.name,
                    'size': size_str,
                    'modified': datetime.fromtimestamp(stat.st_mtime).strftime('%d/%m/%Y %H:%M')
                })

    return render(request, 'arquivos.html', {
        'files': files_list,
        'is_leitor': is_leitor
    })

@login_required(login_url='/admin/login/')
def baixar_arquivo_view(request, filename):
    if '/' in filename or '\\' in filename or '..' in filename:
        raise Http404("Nome de arquivo inválido.")
        
    file_path = os.path.join(TARGET_DIR, filename)
    
    if not os.path.exists(file_path) or not os.path.isfile(file_path):
        raise Http404("Arquivo não encontrado.")
        
    return FileResponse(open(file_path, 'rb'), as_attachment=True, filename=filename)

@login_required(login_url='/admin/login/')
@apenas_nao_leitores
def servicos_view(request):
    return render(request, 'servicos.html')

@login_required(login_url='/admin/login/')
def email_view(request):
    """Gestão de E-mail unificada, limpa e segura por perfis"""
    username = request.user.username
    role = get_user_role(request.user)
    is_admin = (role == 'admin')
    is_operador = (role == 'operador')
    is_leitor = (role == 'leitor')

    email_aluno = 'aluno@empresa.test'
    email_suporte = 'suporte@empresa.test'

    # --- 1. PROCESSAMENTO DE ENVIO (POST) ---
    if request.method == 'POST':
        remetente = request.POST.get('remetente')
        destinatario = request.POST.get('destinatario')
        assunto = request.POST.get('assunto')
        mensagem = request.POST.get('mensagem')

        if not remetente or not destinatario or not assunto or not mensagem:
            messages.error(request, "Todos os campos do formulário de e-mail são obrigatórios.")
            return redirect('email_view')

        # Validação rígida de remetente por perfil
        if is_operador and remetente != email_suporte:
            messages.error(request, "Acesso negado: O Operador só pode enviar e-mails como suporte@empresa.test.")
            return redirect('email_view')
        elif is_leitor and remetente != email_aluno:
            messages.error(request, "Acesso negado: O Aluno só pode enviar e-mails como aluno@empresa.test.")
            return redirect('email_view')
        elif is_admin and remetente not in [email_suporte, email_aluno]:
            messages.error(request, "Remetente inválido selecionado.")
            return redirect('email_view')

        data_atual = formatdate(localtime=True)
        try:
            # 1. Envio SMTP real para o Debian
            server = smtplib.SMTP(SMTP_HOST, SMTP_PORT, timeout=5)
            server.ehlo_or_helo_if_needed()

            msg_str = f"From: {remetente}\nTo: {destinatario}\nSubject: {assunto}\nDate: {data_atual}\n\n{mensagem}"
            server.sendmail(remetente, [destinatario], msg_str.encode('utf-8'))
            server.quit()

            # 2. Cópia IMAP guardada no servidor usando CORRETAMENTE a porta IMAP (IMAP_PORT)
            try:
                mail = imaplib.IMAP4(IMAP_HOST, IMAP_PORT)
                mail.login(MAIL_USER, MAIL_PASS)
                
                raw_msg = f"From: {remetente}\r\nTo: {destinatario}\r\nSubject: {assunto}\r\nDate: {data_atual}\r\n\r\n{mensagem}".encode('utf-8')
                
                # Tenta gravar na INBOX principal para aparecer no histórico
                mail.append('INBOX', '\\Seen', imaplib.Time2Internaldate(time.time()), raw_msg)
                mail.logout()
            except Exception as imap_save_error:
                print(f"Erro ao salvar no IMAP: {str(imap_save_error)}")

            messages.success(request, f"E-mail enviado com sucesso de {remetente} para {destinatario}!")
        except Exception as e:
            messages.error(request, f"Falha no envio do e-mail: {str(e)}")

        return redirect('email_view')

    # --- 2. LISTAGEM DO HISTÓRICO COM IMAP CORRIGIDO ---
    emails_recebidos = []
    
    try:
        # Usa explicitamente a porta IMAP (IMAP_PORT / 143)
        mail = imaplib.IMAP4(IMAP_HOST, IMAP_PORT)
        mail.login(MAIL_USER, MAIL_PASS)
        
        status, _ = mail.select('INBOX')
        if status == 'OK':
            status, messages_ids = mail.search(None, 'ALL')
            if status == 'OK' and messages_ids[0]:
                ids = messages_ids[0].split()
                ids_recentes = ids[-15:] if len(ids) > 15 else ids
                
                for num in reversed(ids_recentes):
                    status, data = mail.fetch(num, '(BODY.PEEK[HEADER.FIELDS (SUBJECT FROM TO DATE)])')
                    if status == 'OK':
                        msg = email.message_from_bytes(data[0][1])
                        
                        def dec_header(val):
                            if not val:
                                return 'Não especificado'
                            try:
                                parts = decode_header(val)
                                return ''.join([t.decode(e or 'utf-8', 'ignore') if isinstance(t, bytes) else str(t) for t, e in parts])
                            except Exception:
                                return str(val)

                        remetente_val = dec_header(msg.get('From'))
                        destinatario_val = dec_header(msg.get('To'))

                        if is_leitor:
                            if email_aluno not in remetente_val and email_aluno not in destinatario_val:
                                continue

                        email_id_unico = f"INBOX_{num.decode()}_{remetente_val}_{destinatario_val}"
                        if not any(e['id_unico'] == email_id_unico for e in emails_recebidos):
                            emails_recebidos.append({
                                'id_unico': email_id_unico,
                                'id': num.decode(), # ID puro apenas com o número (ex: "1") para o fetch funcionar
                                'from': remetente_val,
                                'to': destinatario_val,
                                'subject': dec_header(msg.get('Subject')),
                                'date': dec_header(msg.get('Date'))
                            })
        mail.logout()
    except Exception as imap_err:
        print(f"Erro no IMAP: {str(imap_err)}")
    

    return render(request, 'email.html', {
        'emails': emails_recebidos,
        'is_leitor': is_leitor,
        'is_operador': is_operador,
        'is_admin': is_admin,
        'email_aluno': email_aluno,
        'email_suporte': email_suporte
    })

@login_required(login_url='/admin/login/')
def ler_email_view(request, email_id):
    """Visualização detalhada de um e-mail específico via IMAP com controlo de acesso para o Leitor (Aluno)"""
    is_leitor = (get_user_role(request.user) == 'leitor')
    email_aluno = "aluno@empresa.test" # Podes ajustar conforme o email real do aluno
    
    detalhes = {}
    corpo = ""
    
    try:
        mail = imaplib.IMAP4(IMAP_HOST, IMAP_PORT)
        mail.login(MAIL_USER, MAIL_PASS)
        mail.select('INBOX')
        
        status, data = mail.fetch(email_id, '(RFC822)')
        if status == 'OK':
            raw_email = data[0][1]
            msg = email.message_from_bytes(raw_email)
            
            remetente_raw = msg.get('From') or msg.get('from') or 'aluno@empresa.test'
            destinatario_raw = msg.get('To') or msg.get('to') or 'suporte@empresa.test'
            
            # Validação de segurança para o Leitor (Aluno): se não for dele nem para ele, bloqueia
            if is_leitor:
                if email_aluno not in remetente_raw and email_aluno not in destinatario_raw:
                    mail.logout()
                    messages.error(request, "Acesso negado: Não tem permissão para ler este e-mail.")
                    return redirect('email_view')

            assunto_raw = msg.get('Subject') or msg.get('subject') or '(Sem Assunto)'
            data_raw = msg.get('Date') or msg.get('date') or 'Data não registada'

            detalhes = {
                'from': remetente_raw,
                'to': destinatario_raw,
                'subject': assunto_raw,
                'date': data_raw
            }
            
            if msg.is_multipart():
                for part in msg.walk():
                    if part.get_content_type() == "text/plain":
                        payload = part.get_payload(decode=True)
                        if payload:
                            charset = part.get_content_charset() or 'utf-8'
                            corpo = payload.decode(charset, errors='ignore')
                            break
            else:
                payload = msg.get_payload(decode=True)
                if payload:
                    charset = msg.get_content_charset() or 'utf-8'
                    corpo = payload.decode(charset, errors='ignore')
                else:
                    corpo = msg.get_payload()
                    
        mail.logout()
    except Exception as e:
        corpo = f"Erro ao ler e-mail do servidor IMAP: {str(e)}"

    return render(request, 'ler_email.html', {
        'detalhes': detalhes, 
        'corpo': corpo,
        'is_leitor': is_leitor
    })

@login_required(login_url='/admin/login/')
@verificar_acesso_ssh
def ssh_view(request):
    """Gestão da Consola SSH e configuração remota controlada do Hostname do Debian"""
    
    if 'ssh_historico' not in request.session:
        request.session['ssh_historico'] = []

    # Função ultra-precisa para ler o hostname real diretamente do ficheiro do sistema
    def obter_hostname_real():
        try:
            ssh = _novo_cliente_ssh()
            # Força a conexão limpa ao host configurado
            ssh.connect(SSH_HOST, port=SSH_PORT, username=SSH_USER, password=SSH_PASS, timeout=3)
            
            # Lê diretamente do ficheiro /etc/hostname para evitar qualquer cache do systemd
            stdin, stdout, stderr = ssh.exec_command('cat /etc/hostname')
            h_atual = stdout.read().decode('utf-8').strip()
            
            ssh.close()
            return h_atual if h_atual else "indisponível"
        except Exception:
            return "indisponível"

    if request.method == 'POST':
        acao = request.POST.get('acao')
        novo_nome = request.POST.get('novo_hostname', '').strip()
        historico = request.session.get('ssh_historico', [])

        # Decide o nome ANTES de abrir a conexão; só as duas operações
        # predefinidas existem e o nome sempre passa pela expressão regular.
        if acao == 'alterar':
            nome_alvo, status, texto = novo_nome, 'alterado', 'alterado'
        elif acao == 'redefinir':
            nome_alvo = historico[0]['anterior'] if historico else "debian"
            status, texto = 'redefinido', 'redefinido'
        else:
            nome_alvo = None
            messages.error(request, "Operação SSH desconhecida.")

        if nome_alvo is not None and not HOSTNAME_RE.fullmatch(nome_alvo):
            messages.error(
                request,
                f"Hostname inválido: '{nome_alvo}'. Use só letras, números e hífen "
                "(1 a 63 caracteres, sem hífen no início ou no fim)."
            )
            nome_alvo = None

        if nome_alvo is not None:
            # O hostname real antes de qualquer alteração
            hostname_antes = obter_hostname_real()
            try:
                ssh = _novo_cliente_ssh()
                ssh.connect(SSH_HOST, port=SSH_PORT, username=SSH_USER, password=SSH_PASS, timeout=5)
                try:
                    # hostnamectl grava o nome estático em /etc/hostname
                    codigo, _saida, erro = _ssh_sudo(ssh, ['hostnamectl', 'set-hostname', nome_alvo])
                finally:
                    ssh.close()

                if codigo != 0:
                    messages.error(request, f"O servidor recusou a troca de hostname (código {codigo}): {erro.strip()[:200]}")
                else:
                    historico.insert(0, {
                        'data': datetime.now().strftime('%d/%m/%Y %H:%M:%S'),
                        'usuario': request.user.username,
                        'anterior': hostname_antes,
                        'novo': nome_alvo,
                        'status': status
                    })
                    request.session['ssh_historico'] = historico
                    messages.success(request, f"Hostname {texto} com sucesso para '{nome_alvo}' via SSH!")
            except Exception as e:
                messages.error(request, f"Erro na operação SSH: {str(e)}")

    # Leitura fresca e definitiva do hostname real do servidor para atualizar o topo da tela
    hostname_atual = obter_hostname_real()
    historico_atual = request.session.get('ssh_historico', [])

    contexto = {
        'hostname_atual': hostname_atual,
        'historico': historico_atual,
    }
    return render(request, 'ssh.html', contexto)

@login_required(login_url='/admin/login/')
@apenas_nao_leitores
def logs_tecnicos_view(request):
    """Renderiza a página base de logs técnicos (os dados vêm de api_logs_tecnicos_json)"""
    return render(request, 'logs.html')

@login_required(login_url='/admin/login/')
@apenas_nao_leitores_api
def api_logs_tecnicos_json(request):
    """API unificada: lê o fluxo global recente do Debian em ordem cronológica exata"""
    logs_combinados = []

    try:
        ssh = _novo_cliente_ssh()
        ssh.connect(SSH_HOST, port=SSH_PORT, username=SSH_USER, password=SSH_PASS, timeout=4)

        # Um único comando global traz os registos mais recentes de TODOS os serviços do sistema
        try:
            _codigo, saida, _erro = _ssh_sudo(ssh, ['journalctl', '-n', '70', '--no-pager', '-o', 'short'])
        finally:
            ssh.close()
        linhas = saida.splitlines()

        for linha in linhas:
            if '[sudo]' in linha or linha.startswith('--') or not linha.strip():
                continue
            
            # Formato standard do journal: Mês Dia Hora Hostname Mensagem/Serviço
            partes = linha.split(None, 4)
            if len(partes) >= 4:
                data_hora = f"{partes[0]} {partes[1]} {partes[2]}"
                origem_servico = partes[3]
                mensagem = partes[4] if len(partes) > 4 else ""
            else:
                data_hora = datetime.now().strftime('%b %d %H:%M:%S')
                origem_servico = "Sistema"
                mensagem = linha

            # Identificação automática da categoria com base no conteúdo da linha para aplicar as cores
            linha_lower = linha.lower()
            if 'apache' in linha_lower or 'httpd' in linha_lower:
                tipo = 'apache'
            elif 'vsftpd' in linha_lower or 'ftp' in linha_lower:
                tipo = 'ftp'
            elif 'postfix' in linha_lower:
                tipo = 'postfix'
            elif 'dovecot' in linha_lower:
                tipo = 'dovecot'
            elif 'ssh' in linha_lower or 'sshd' in linha_lower:
                tipo = 'ssh'
            elif 'kernel' in linha_lower or 'ip' in linha_lower or 'eth' in linha_lower:
                tipo = 'ip'
            else:
                tipo = 'core'

            logs_combinados.append({
                'tipo': tipo,
                'data_hora': data_hora,
                'origem': origem_servico,
                'mensagem': mensagem
            })

        # Inverte para mostrar os eventos mais recentes no topo da tabela
        logs_combinados.reverse()

    except Exception as e:
        logs_combinados.append({
            'tipo': 'core',
            'data_hora': datetime.now().strftime('%H:%M:%S'),
            'origem': 'Erro',
            'mensagem': f'Detalhe: {str(e)}'
        })

    return JsonResponse({'logs': logs_combinados})

@login_required(login_url='/admin/login/')
@apenas_nao_leitores_api
def api_postfix_historico_json(request):
    """API dedicada a extrair e formatar o histórico de transações do Postfix"""
    transacoes_postfix = []

    try:
        ssh = _novo_cliente_ssh()
        ssh.connect(SSH_HOST, port=SSH_PORT, username=SSH_USER, password=SSH_PASS, timeout=4)

        try:
            _codigo, saida, _erro = _ssh_sudo(ssh, ['journalctl', '-u', 'postfix', '-n', '40', '--no-pager', '-o', 'short'])
        finally:
            ssh.close()
        linhas = saida.splitlines()

        for linha in linhas:
            if '[sudo]' in linha or linha.startswith('--') or not linha.strip():
                continue
            
            partes = linha.split(None, 4)
            if len(partes) >= 4:
                data_hora = f"{partes[0]} {partes[1]} {partes[2]}"
                sub_servico = partes[3]
                mensagem = partes[4] if len(partes) > 4 else ""
            else:
                data_hora = datetime.now().strftime('%b %d %H:%M:%S')
                sub_servico = "postfix"
                mensagem = linha

            status_cor = "secondary"
            msg_lower = mensagem.lower()
            if "status=sent" in msg_lower:
                status_cor = "success"
            elif "status=bounced" in msg_lower or "status=rejected" in msg_lower:
                status_cor = "danger"
            elif "connect" in msg_lower:
                status_cor = "info"
            elif "disconnect" in msg_lower:
                status_cor = "warning"

            transacoes_postfix.append({
                'data_hora': data_hora,
                'origem': sub_servico,
                'mensagem': mensagem,
                'status_cor': status_cor
            })

        transacoes_postfix.reverse()

    except Exception as e:
        transacoes_postfix.append({
            'data_hora': datetime.now().strftime('%H:%M:%S'),
            'origem': 'postfix/erro',
            'mensagem': f'Erro ao obter histórico do Postfix: {str(e)}',
            'status_cor': 'danger'
        })

    return JsonResponse({'historico': transacoes_postfix})

