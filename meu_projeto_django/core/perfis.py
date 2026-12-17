"""Perfis de acesso do console: admin, operador e leitor.

O perfil vem dos grupos do Django ("admin", "operador", "leitor"; também
aceita "Administrador", "Operador", "Leitor"). Superusuário é sempre admin.
Para não quebrar o laboratório já montado, os usuários antigos sem grupo
(pedro2admin, operador1, leitor1) continuam com o perfil de antes.
Qualquer outro usuário sem grupo é tratado como leitor (o mais restrito).

Criar um operador novo:
    python manage.py shell -c "from django.contrib.auth.models import User, Group; \
g,_=Group.objects.get_or_create(name='operador'); User.objects.get(username='maria').groups.add(g)"
"""

GRUPOS = {
    "admin": ("admin", "Administrador"),
    "operador": ("operador", "Operador"),
    "leitor": ("leitor", "Leitor"),
}

USUARIOS_LEGADOS = {
    "pedro2admin": "admin",
    "admin": "admin",
    "operador1": "operador",
    "leitor1": "leitor",
}


def perfil_de(user):
    """Devolve 'admin', 'operador' ou 'leitor' (None se não estiver logado)."""
    if not getattr(user, "is_authenticated", False):
        return None
    if user.is_superuser:
        return "admin"
    nomes = set(user.groups.values_list("name", flat=True))
    for perfil, grupos in GRUPOS.items():
        if nomes.intersection(grupos):
            return perfil
    return USUARIOS_LEGADOS.get(user.username, "leitor")
