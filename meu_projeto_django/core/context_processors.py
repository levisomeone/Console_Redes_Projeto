from .perfis import perfil_de


def perfil(request):
    """Disponibiliza {{ perfil }} ('admin', 'operador', 'leitor') em todos os templates."""
    return {"perfil": perfil_de(getattr(request, "user", None))}
