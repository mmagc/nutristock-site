"""Tabelas do banco de dados (modelo de dados do NutriStock)."""
from datetime import date, datetime

from sqlalchemy import Date, DateTime, Float, ForeignKey, Integer, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .database import Base


class Usuario(Base):
    __tablename__ = "usuarios"

    id: Mapped[int] = mapped_column(primary_key=True)
    nome: Mapped[str] = mapped_column(String(100))
    login: Mapped[str] = mapped_column(String(50), unique=True)
    senha_hash: Mapped[str] = mapped_column(String(100))
    perfil: Mapped[str] = mapped_column(String(20))  # admin, compras, armazem, vendas, qualidade, diretoria
    ativo: Mapped[bool] = mapped_column(default=True)


class Produto(Base):
    __tablename__ = "produtos"

    id: Mapped[int] = mapped_column(primary_key=True)
    codigo: Mapped[str] = mapped_column(String(20), unique=True)
    nome: Mapped[str] = mapped_column(String(120))
    ean: Mapped[str | None] = mapped_column(String(14), nullable=True)
    categoria: Mapped[str] = mapped_column(String(50))
    unidade: Mapped[str] = mapped_column(String(10))
    faixa_temperatura: Mapped[str] = mapped_column(String(15))  # seco, refrigerado, congelado
    estoque_minimo: Mapped[int] = mapped_column(Integer, default=0)
    preco: Mapped[float] = mapped_column(Float, default=0.0)
    ativo: Mapped[bool] = mapped_column(default=True)

    lotes: Mapped[list["Lote"]] = relationship(back_populates="produto")


class Fornecedor(Base):
    __tablename__ = "fornecedores"

    id: Mapped[int] = mapped_column(primary_key=True)
    cnpj: Mapped[str] = mapped_column(String(14), unique=True)
    razao_social: Mapped[str] = mapped_column(String(120))
    contato: Mapped[str] = mapped_column(String(120), default="")


class Cliente(Base):
    __tablename__ = "clientes"

    id: Mapped[int] = mapped_column(primary_key=True)
    documento: Mapped[str] = mapped_column(String(14), unique=True)  # CPF ou CNPJ, só dígitos
    nome: Mapped[str] = mapped_column(String(120))
    endereco: Mapped[str] = mapped_column(String(200), default="")
    tipo: Mapped[str] = mapped_column(String(15))  # varejo, restaurante


class Lote(Base):
    __tablename__ = "lotes"

    id: Mapped[int] = mapped_column(primary_key=True)
    produto_id: Mapped[int] = mapped_column(ForeignKey("produtos.id"))
    fornecedor_id: Mapped[int] = mapped_column(ForeignKey("fornecedores.id"))
    numero: Mapped[str] = mapped_column(String(30))
    nota_fiscal: Mapped[str] = mapped_column(String(20), default="")
    fabricacao: Mapped[date] = mapped_column(Date)
    validade: Mapped[date] = mapped_column(Date)
    quantidade_recebida: Mapped[int] = mapped_column(Integer)
    quantidade: Mapped[int] = mapped_column(Integer)  # saldo físico no armazém
    reservado: Mapped[int] = mapped_column(Integer, default=0)  # parte do saldo presa a pedidos
    temperatura: Mapped[float | None] = mapped_column(Float, nullable=True)
    status: Mapped[str] = mapped_column(String(15), default="liberado")  # liberado, quarentena, bloqueado
    data_entrada: Mapped[datetime] = mapped_column(DateTime, default=datetime.now)

    produto: Mapped[Produto] = relationship(back_populates="lotes")
    fornecedor: Mapped[Fornecedor] = relationship()

    @property
    def livre(self) -> int:
        """Quantidade física que não está reservada para nenhum pedido."""
        return self.quantidade - self.reservado


class Pedido(Base):
    __tablename__ = "pedidos"

    id: Mapped[int] = mapped_column(primary_key=True)
    cliente_id: Mapped[int] = mapped_column(ForeignKey("clientes.id"))
    usuario_id: Mapped[int | None] = mapped_column(ForeignKey("usuarios.id"), nullable=True)
    data: Mapped[datetime] = mapped_column(DateTime, default=datetime.now)
    data_expedicao: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    status: Mapped[str] = mapped_column(String(15), default="reservado")  # reservado, expedido, cancelado

    cliente: Mapped[Cliente] = relationship()
    usuario: Mapped[Usuario | None] = relationship()
    itens: Mapped[list["ItemPedido"]] = relationship(back_populates="pedido", cascade="all, delete-orphan")

    @property
    def total(self) -> float:
        return round(sum(i.quantidade * i.preco_unitario for i in self.itens), 2)


class ItemPedido(Base):
    """Cada linha guarda de qual lote saiu a mercadoria (rastreabilidade)."""

    __tablename__ = "itens_pedido"

    id: Mapped[int] = mapped_column(primary_key=True)
    pedido_id: Mapped[int] = mapped_column(ForeignKey("pedidos.id"))
    produto_id: Mapped[int] = mapped_column(ForeignKey("produtos.id"))
    lote_id: Mapped[int] = mapped_column(ForeignKey("lotes.id"))
    quantidade: Mapped[int] = mapped_column(Integer)
    preco_unitario: Mapped[float] = mapped_column(Float)

    pedido: Mapped[Pedido] = relationship(back_populates="itens")
    produto: Mapped[Produto] = relationship()
    lote: Mapped[Lote] = relationship()


class Perda(Base):
    __tablename__ = "perdas"

    id: Mapped[int] = mapped_column(primary_key=True)
    data: Mapped[datetime] = mapped_column(DateTime, default=datetime.now)
    lote_id: Mapped[int] = mapped_column(ForeignKey("lotes.id"))
    quantidade: Mapped[int] = mapped_column(Integer)
    motivo: Mapped[str] = mapped_column(String(15))  # vencimento, avaria, devolucao
    observacao: Mapped[str] = mapped_column(String(200), default="")
    usuario_id: Mapped[int | None] = mapped_column(ForeignKey("usuarios.id"), nullable=True)

    lote: Mapped[Lote] = relationship()
    usuario: Mapped[Usuario | None] = relationship()


class Movimentacao(Base):
    """Histórico de tudo o que acontece no estoque (RF15)."""

    __tablename__ = "movimentacoes"

    id: Mapped[int] = mapped_column(primary_key=True)
    data: Mapped[datetime] = mapped_column(DateTime, default=datetime.now)
    usuario_id: Mapped[int | None] = mapped_column(ForeignKey("usuarios.id"), nullable=True)
    tipo: Mapped[str] = mapped_column(String(15))
    lote_id: Mapped[int | None] = mapped_column(ForeignKey("lotes.id"), nullable=True)
    quantidade: Mapped[int] = mapped_column(Integer, default=0)
    descricao: Mapped[str] = mapped_column(String(250), default="")

    usuario: Mapped[Usuario | None] = relationship()
    lote: Mapped[Lote | None] = relationship()
