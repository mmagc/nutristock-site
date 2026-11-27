"""Conexão com o banco de dados.

Por padrão usa SQLite (arquivo nutristock.db), que não precisa de instalação.
Em produção, defina a variável de ambiente DATABASE_URL para o PostgreSQL, por exemplo:
    postgresql+psycopg://usuario:senha@servidor:5432/nutristock
"""
import os
from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, sessionmaker
from sqlalchemy.pool import StaticPool

_ARQUIVO_PADRAO = Path(__file__).resolve().parents[1] / "nutristock.db"
DATABASE_URL = os.getenv("DATABASE_URL", f"sqlite:///{_ARQUIVO_PADRAO.as_posix()}")

_opcoes = {}
if DATABASE_URL.startswith("sqlite"):
    _opcoes["connect_args"] = {"check_same_thread": False}
    if ":memory:" in DATABASE_URL:
        _opcoes["poolclass"] = StaticPool  # mesmo banco em memória para todas as conexões (testes)

engine = create_engine(DATABASE_URL, **_opcoes)
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


class Base(DeclarativeBase):
    pass


def get_db():
    """Abre uma sessão por requisição e fecha ao final."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
