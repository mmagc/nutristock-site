"""Senhas e perfis de acesso (RF01, RNF05, RNF06)."""
import bcrypt

PERFIS = {
    "admin": "Administrador",
    "compras": "Compras",
    "armazem": "Armazém",
    "vendas": "Vendas",
    "qualidade": "Qualidade",
    "diretoria": "Diretoria",
}

# Áreas do sistema que cada perfil pode acessar. O administrador acessa tudo.
PERMISSOES = {
    "compras": {"produtos", "fornecedores", "entrada", "estoque", "relatorios"},
    "armazem": {"entrada", "estoque", "expedicao", "perdas", "inventario"},
    "vendas": {"clientes", "pedidos", "estoque"},
    "qualidade": {"estoque", "qualidade", "perdas", "relatorios"},
    "diretoria": {"estoque", "relatorios"},
}


def hash_senha(senha: str) -> str:
    return bcrypt.hashpw(senha.encode(), bcrypt.gensalt()).decode()


def conferir_senha(senha: str, senha_hash: str) -> bool:
    try:
        return bcrypt.checkpw(senha.encode(), senha_hash.encode())
    except ValueError:
        return False


def pode(usuario, area: str) -> bool:
    if usuario is None:
        return False
    return usuario.perfil == "admin" or area in PERMISSOES.get(usuario.perfil, set())
