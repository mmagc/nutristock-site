"""Ponte entre o navegador e o app FastAPI rodando no Pyodide.

O index.html carrega este arquivo e chama `chamar()` a cada clique ou envio de formulário.
"""
import os
import sys
from contextlib import asynccontextmanager

os.environ.setdefault("DATABASE_URL", "sqlite:////dados/nutristock.db")
os.environ.setdefault("NUTRISTOCK_SECRET", "versao-navegador")
sys.path.insert(0, "/home/pyodide")

import bcrypt  # noqa: E402

_gensalt = bcrypt.gensalt
bcrypt.gensalt = lambda rounds=12, prefix=b"2b": _gensalt(4, prefix)  # shortcut: custo baixo para o navegador não travar; o servidor real usa 12

from app.database import Base, SessionLocal, engine  # noqa: E402
from app.main import app  # noqa: E402
from app.seed import popular  # noqa: E402


# O navegador não tem threads: as rotas síncronas do FastAPI rodam direto, sem threadpool.
async def _direto(func, *args, **kwargs):
    return func(*args, **kwargs)


@asynccontextmanager
async def _cm_direto(cm):
    try:
        yield cm.__enter__()
    except Exception as e:
        if not cm.__exit__(type(e), e, e.__traceback__):
            raise
    else:
        cm.__exit__(None, None, None)


for _m in list(sys.modules.values()):
    if getattr(_m, "__name__", "").startswith(("fastapi", "starlette")):
        if hasattr(_m, "run_in_threadpool"):
            _m.run_in_threadpool = _direto
        if hasattr(_m, "contextmanager_in_threadpool"):
            _m.contextmanager_in_threadpool = _cm_direto

Base.metadata.create_all(engine)
with SessionLocal() as _db:
    popular(_db)

cookies = {}


async def chamar(metodo, caminho, consulta, corpo, tipo):
    """Entrega uma requisição ao app e devolve [status, location, content-type, content-disposition, corpo]."""
    corpo = corpo.encode()
    cabecalhos = [(b"host", b"nutristock"), (b"content-length", str(len(corpo)).encode())]
    if tipo:
        cabecalhos.append((b"content-type", tipo.encode()))
    if cookies:
        cabecalhos.append((b"cookie", "; ".join(f"{k}={v}" for k, v in cookies.items()).encode()))
    scope = {"type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": metodo,
             "scheme": "http", "path": caminho, "raw_path": caminho.encode(), "query_string": consulta.encode(),
             "root_path": "", "headers": cabecalhos, "client": ("127.0.0.1", 0), "server": ("nutristock", 80)}
    entregue = False

    async def receive():
        nonlocal entregue
        if entregue:
            return {"type": "http.disconnect"}
        entregue = True
        return {"type": "http.request", "body": corpo, "more_body": False}

    resposta = {"status": 500, "headers": [], "body": b""}

    async def send(msg):
        if msg["type"] == "http.response.start":
            resposta["status"], resposta["headers"] = msg["status"], msg.get("headers", [])
        elif msg["type"] == "http.response.body":
            resposta["body"] += msg.get("body", b"")

    await app(scope, receive, send)
    h = {}
    for k, v in resposta["headers"]:
        k, v = k.decode().lower(), v.decode("latin-1")
        if k == "set-cookie":
            nome, valor = v.split(";", 1)[0].split("=", 1)
            if "1970" in v:  # o Starlette apaga a sessão mandando uma data de 1970
                cookies.pop(nome, None)
            else:
                cookies[nome] = valor
        else:
            h[k] = v
    return [resposta["status"], h.get("location", ""), h.get("content-type", ""),
            h.get("content-disposition", ""), resposta["body"].decode("utf-8")]
