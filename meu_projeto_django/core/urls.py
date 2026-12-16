from django.contrib import admin
from django.urls import path
from core.views import (
    dashboard_view, arquivos_view, api_system_stats, servicos_view, 
    baixar_arquivo_view, ssh_view, email_view, ler_email_view, 
    logs_tecnicos_view, api_logs_tecnicos_json, login_personalizado_view,
    api_postfix_historico_json
)
from dns_manager.views import dns_console
from core.drift_views import drift_page
from core.labs_views import labs_page
from django.urls import include, path

urlpatterns = [
    path('admin/', admin.site.urls),
    
    # Rota raiz agora aponta diretamente para a nossa tela de login personalizada
    path('', login_personalizado_view, name='login'),
    path('login/', login_personalizado_view, name='login_personalizado'),
    
    # Painel e Gestão
    path('dashboard/', dashboard_view, name='dashboard'),
    path('arquivos/', arquivos_view, name='arquivos'),
    path('servicos/', servicos_view, name='servicos'),
    path('baixar/<str:filename>/', baixar_arquivo_view, name='baixar_arquivo'),
    path('ssh/', ssh_view, name='ssh_view'),
    
    # E-mail e Histórico Postfix
    path('email/', email_view, name='email_view'),
    path('email/ler/<str:email_id>/', ler_email_view, name='ler_email'),
    path('api/postfix/historico/', api_postfix_historico_json, name='api_postfix_historico'),
    
    # Logs e APIs do Sistema
    path('logs/', logs_tecnicos_view, name='logs_tecnicos'),
    path('api/logs/', api_logs_tecnicos_json, name='api_logs_tecnicos'),
    path('api/stats/', api_system_stats, name='api_stats'),
    path("dns/", dns_console, name="dns_console"),
    path("dhcp/", include("dhcp_manager.urls", namespace="dhcp_manager")),
    path("integridade/", drift_page, name="drift_page"),
    path("labs/", labs_page, name="labs_page"),
]