"""Testa a ponte do navegador no Python normal: login, cookie de sessão, redirecionamento e logout.

Rodar na pasta nutristock-site:  ..\\nutristock\\.venv\\Scripts\\python -m pytest tests
"""
import asyncio
import os
import sys
from pathlib import Path

os.environ["DATABASE_URL"] = "sqlite:///:memory:"
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import ponte  # noqa: E402


def chamar(*args):
    return asyncio.run(ponte.chamar(*args))


def test_login_guarda_cookie_e_logout_apaga():
    ponte.cookies.clear()
    status, local, *_ = chamar("GET", "/", "", "", "")
    assert (status, local) == (303, "/login")

    status, local, *_ = chamar("POST", "/login", "", "login=admin&senha=admin123",
                               "application/x-www-form-urlencoded")
    assert (status, local) == (303, "/") and "session" in ponte.cookies

    status, _, tipo, _, html = chamar("GET", "/estoque", "q=iogurte", "", "")
    assert status == 200 and tipo.startswith("text/html") and "IOG-" in html

    chamar("GET", "/logout", "", "", "")
    assert "session" not in ponte.cookies


def test_senha_errada_nao_entra():
    ponte.cookies.clear()
    status, *_ = chamar("POST", "/login", "", "login=admin&senha=errada", "application/x-www-form-urlencoded")
    assert status == 401 and not ponte.cookies
