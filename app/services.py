"""Regras de negócio do NutriStock.

Todas as regras ficam aqui, separadas das telas, para poderem ser testadas sozinhas.
O parâmetro `data_ref` permite simular "hoje" nos testes; sem ele, vale a data atual.
"""
from collections import defaultdict
from datetime import date, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .models import Cliente, ItemPedido, Lote, Movimentacao, Pedido, Perda, Produto, Usuario

FAIXAS = {
    "seco": "Seco (temperatura ambiente)",
    "refrigerado": "Refrigerado (0 a 8 °C)",
    "congelado": "Congelado (-18 °C ou menos)",
}
MOTIVOS_PERDA = {"vencimento": "Vencimento", "avaria": "Avaria", "devolucao": "Devolução"}
STATUS_LOTE = {"liberado": "Liberado", "quarentena": "Quarentena", "bloqueado": "Bloqueado"}


class RegraNegocioError(Exception):
    """Erro de regra de negócio: a mensagem é mostrada ao usuário."""


def hoje() -> date:
    return date.today()


# ---------------------------------------------------------------- CPF / CNPJ (RD06)

def so_digitos(texto: str) -> str:
    return "".join(c for c in (texto or "") if c.isdigit())


def validar_cpf(cpf: str) -> bool:
    d = so_digitos(cpf)
    if len(d) != 11 or d == d[0] * 11:
        return False
    for tamanho in (9, 10):
        soma = sum(int(d[i]) * (tamanho + 1 - i) for i in range(tamanho))
        digito = (soma * 10) % 11 % 10
        if digito != int(d[tamanho]):
            return False
    return True


def validar_cnpj(cnpj: str) -> bool:
    d = so_digitos(cnpj)
    if len(d) != 14 or d == d[0] * 14:
        return False
    pesos1 = [5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2]
    pesos2 = [6] + pesos1
    for pesos, pos in ((pesos1, 12), (pesos2, 13)):
        soma = sum(int(d[i]) * pesos[i] for i in range(pos))
        resto = soma % 11
        digito = 0 if resto < 2 else 11 - resto
        if digito != int(d[pos]):
            return False
    return True


def validar_documento(texto: str) -> str:
    """Aceita CPF ou CNPJ, com ou sem pontuação. Devolve só os dígitos."""
    d = so_digitos(texto)
    if len(d) == 11 and validar_cpf(d):
        return d
    if len(d) == 14 and validar_cnpj(d):
        return d
    raise RegraNegocioError("CPF ou CNPJ inválido. Confira os dígitos (RD06).")


def formatar_documento(d: str) -> str:
    if len(d) == 11:
        return f"{d[:3]}.{d[3:6]}.{d[6:9]}-{d[9:]}"
    if len(d) == 14:
        return f"{d[:2]}.{d[2:5]}.{d[5:8]}/{d[8:12]}-{d[12:]}"
    return d


# ---------------------------------------------------------------- histórico (RF15)

def registrar_mov(db: Session, tipo: str, lote: Lote | None, quantidade: int, descricao: str,
                  usuario: Usuario | None) -> None:
    db.add(Movimentacao(tipo=tipo, lote=lote, quantidade=quantidade, descricao=descricao,
                        usuario_id=usuario.id if usuario else None))


# ---------------------------------------------------------------- produtos

def buscar_produto(db: Session, texto: str) -> Produto | None:
    """Encontra um produto pelo código, pelo EAN (leitor de código de barras) ou por "código - nome"."""
    texto = (texto or "").strip()
    if not texto:
        return None
    codigo = texto.split(" - ")[0].strip()
    p = db.scalar(select(Produto).where(Produto.codigo == codigo))
    if p:
        return p
    p = db.scalar(select(Produto).where(Produto.ean == texto))
    if p:
        return p
    return db.scalar(select(Produto).where(func.lower(Produto.nome) == texto.lower()))


# ---------------------------------------------------------------- entrada de mercadoria (RF04)

def temperatura_ok(faixa: str, temperatura: float | None) -> bool:
    """RD04: refrigerados de 0 a 8 °C, congelados a -18 °C ou menos."""
    if faixa == "refrigerado":
        return temperatura is not None and 0 <= temperatura <= 8
    if faixa == "congelado":
        return temperatura is not None and temperatura <= -18
    return True


def registrar_entrada(db: Session, *, produto: Produto, fornecedor, numero_lote: str, nota_fiscal: str,
                      fabricacao: date | None, validade: date | None, quantidade: int,
                      temperatura: float | None, usuario: Usuario | None,
                      data_ref: date | None = None) -> Lote:
    data_ref = data_ref or hoje()
    if not produto.ativo:
        raise RegraNegocioError("Produto inativo não pode receber mercadoria.")
    if not (numero_lote or "").strip() or fabricacao is None or validade is None:
        raise RegraNegocioError("Lote, fabricação e validade são obrigatórios (RD01).")
    if validade <= fabricacao:
        raise RegraNegocioError("A validade deve ser posterior à data de fabricação.")
    if fabricacao > data_ref:
        raise RegraNegocioError("A data de fabricação não pode estar no futuro.")
    if validade < data_ref:
        raise RegraNegocioError("Produto vencido não pode entrar no estoque (RD02).")
    if quantidade <= 0:
        raise RegraNegocioError("A quantidade deve ser maior que zero.")
    if produto.faixa_temperatura in ("refrigerado", "congelado") and temperatura is None:
        raise RegraNegocioError("Informe a temperatura medida no recebimento (RD04).")

    status = "liberado" if temperatura_ok(produto.faixa_temperatura, temperatura) else "quarentena"
    lote = Lote(produto=produto, fornecedor=fornecedor, numero=numero_lote.strip(),
                nota_fiscal=(nota_fiscal or "").strip(), fabricacao=fabricacao, validade=validade,
                quantidade_recebida=quantidade, quantidade=quantidade, reservado=0,
                temperatura=temperatura, status=status)
    db.add(lote)
    db.flush()
    descricao = f"Entrada NF {lote.nota_fiscal or '-'} de {fornecedor.razao_social}"
    if status == "quarentena":
        descricao += f" | QUARENTENA: temperatura {temperatura} °C fora da faixa"
    registrar_mov(db, "entrada", lote, quantidade, descricao, usuario)
    return lote


# ---------------------------------------------------------------- saldo e FEFO (RF06, RD03)

def lotes_disponiveis(db: Session, produto_id: int, data_ref: date | None = None) -> list[Lote]:
    """Lotes que podem ser vendidos, do que vence primeiro para o último (FEFO)."""
    data_ref = data_ref or hoje()
    return list(db.scalars(
        select(Lote)
        .where(Lote.produto_id == produto_id, Lote.status == "liberado",
               Lote.validade >= data_ref, Lote.quantidade > Lote.reservado)
        .order_by(Lote.validade, Lote.id)
    ))


def saldo_disponivel(db: Session, produto_id: int, data_ref: date | None = None) -> int:
    return sum(l.livre for l in lotes_disponiveis(db, produto_id, data_ref))


def situacao_lote(lote: Lote, data_ref: date | None = None) -> str:
    data_ref = data_ref or hoje()
    if lote.validade < data_ref and lote.quantidade > 0:
        return "vencido"
    return lote.status


# ---------------------------------------------------------------- pedidos (RF05, RF06, RF07)

def criar_pedido(db: Session, *, cliente: Cliente, itens: list[tuple[Produto, int]], usuario: Usuario | None,
                 data_ref: date | None = None) -> Pedido:
    data_ref = data_ref or hoje()
    if not itens:
        raise RegraNegocioError("Inclua pelo menos um produto no pedido.")

    # junta linhas repetidas do mesmo produto
    quantidades: dict[int, int] = defaultdict(int)
    produtos: dict[int, Produto] = {}
    for produto, qtd in itens:
        if qtd <= 0:
            raise RegraNegocioError(f"Quantidade inválida para {produto.nome}.")
        if not produto.ativo:
            raise RegraNegocioError(f"{produto.nome} está inativo.")
        quantidades[produto.id] += qtd
        produtos[produto.id] = produto

    # 1º confere tudo, depois reserva (assim não fica reserva pela metade)
    for pid, qtd in quantidades.items():
        disp = saldo_disponivel(db, pid, data_ref)
        if disp < qtd:
            raise RegraNegocioError(
                f"Estoque insuficiente de {produtos[pid].nome}: pedido {qtd}, disponível {disp}.")

    pedido = Pedido(cliente=cliente, usuario_id=usuario.id if usuario else None, status="reservado")
    db.add(pedido)
    db.flush()
    for pid, qtd in quantidades.items():
        restante = qtd
        for lote in lotes_disponiveis(db, pid, data_ref):
            usar = min(restante, lote.livre)
            lote.reservado += usar
            pedido.itens.append(ItemPedido(produto=produtos[pid], lote=lote, quantidade=usar,
                                           preco_unitario=produtos[pid].preco))
            registrar_mov(db, "reserva", lote, usar, f"Reserva para o pedido {pedido.id}", usuario)
            restante -= usar
            if restante == 0:
                break
    db.flush()
    return pedido


def expedir_pedido(db: Session, pedido: Pedido, usuario: Usuario | None, data_ref: date | None = None) -> None:
    data_ref = data_ref or hoje()
    if pedido.status != "reservado":
        raise RegraNegocioError("Só pedidos reservados podem ser expedidos.")
    for item in pedido.itens:
        if item.lote.status == "bloqueado":
            raise RegraNegocioError(
                f"O lote {item.lote.numero} foi bloqueado (recall). Cancele e refaça o pedido.")
        if item.lote.validade < data_ref:
            raise RegraNegocioError(
                f"O lote {item.lote.numero} venceu. Cancele e refaça o pedido (RD02).")
    for item in pedido.itens:
        item.lote.reservado -= item.quantidade
        item.lote.quantidade -= item.quantidade
        registrar_mov(db, "expedicao", item.lote, item.quantidade,
                      f"Expedição do pedido {pedido.id} para {pedido.cliente.nome}", usuario)
    pedido.status = "expedido"
    pedido.data_expedicao = datetime.now()


def cancelar_pedido(db: Session, pedido: Pedido, usuario: Usuario | None) -> None:
    if pedido.status != "reservado":
        raise RegraNegocioError("Só pedidos reservados podem ser cancelados.")
    for item in pedido.itens:
        item.lote.reservado -= item.quantidade
        registrar_mov(db, "cancelamento", item.lote, item.quantidade,
                      f"Cancelamento do pedido {pedido.id}", usuario)
    pedido.status = "cancelado"


# ---------------------------------------------------------------- qualidade (RF12)

def bloquear_lote(db: Session, lote: Lote, motivo: str, usuario: Usuario | None) -> None:
    if lote.status == "bloqueado":
        raise RegraNegocioError("Este lote já está bloqueado.")
    if not (motivo or "").strip():
        raise RegraNegocioError("Informe o motivo do bloqueio.")
    lote.status = "bloqueado"
    registrar_mov(db, "bloqueio", lote, 0, f"Bloqueio: {motivo.strip()}", usuario)


def liberar_lote(db: Session, lote: Lote, usuario: Usuario | None) -> None:
    if lote.status == "liberado":
        raise RegraNegocioError("Este lote já está liberado.")
    anterior = lote.status
    lote.status = "liberado"
    registrar_mov(db, "liberacao", lote, 0, f"Liberado pela Qualidade (estava em {anterior})", usuario)


# ---------------------------------------------------------------- perdas (RF10) e inventário (RF14)

def registrar_perda(db: Session, lote: Lote, quantidade: int, motivo: str, observacao: str,
                    usuario: Usuario | None) -> Perda:
    if motivo not in MOTIVOS_PERDA:
        raise RegraNegocioError("Motivo de perda inválido.")
    if quantidade <= 0:
        raise RegraNegocioError("A quantidade deve ser maior que zero.")
    if quantidade > lote.livre:
        raise RegraNegocioError(
            f"Quantidade maior que o saldo livre do lote ({lote.livre}). Itens reservados não podem ser baixados.")
    lote.quantidade -= quantidade
    perda = Perda(lote=lote, quantidade=quantidade, motivo=motivo, observacao=(observacao or "").strip(),
                  usuario_id=usuario.id if usuario else None)
    db.add(perda)
    registrar_mov(db, "perda", lote, quantidade, f"Perda por {MOTIVOS_PERDA[motivo].lower()}", usuario)
    return perda


def registrar_inventario(db: Session, lote: Lote, contagem: int, usuario: Usuario | None) -> int:
    """Ajusta o saldo à contagem física. Devolve a diferença (positiva = sobra)."""
    if contagem < 0:
        raise RegraNegocioError("A contagem não pode ser negativa.")
    if contagem < lote.reservado:
        raise RegraNegocioError(
            f"A contagem ({contagem}) é menor que o reservado para pedidos ({lote.reservado}). Verifique.")
    diferenca = contagem - lote.quantidade
    if diferenca != 0:
        lote.quantidade = contagem
        registrar_mov(db, "ajuste", lote, diferenca,
                      f"Inventário: sistema tinha {contagem - diferenca}, contado {contagem}", usuario)
    return diferenca


# ---------------------------------------------------------------- alertas (RF08, RF09)

def alertas(db: Session, data_ref: date | None = None) -> dict:
    data_ref = data_ref or hoje()
    estoque_baixo = []
    for p in db.scalars(select(Produto).where(Produto.ativo).order_by(Produto.nome)):
        disp = saldo_disponivel(db, p.id, data_ref)
        if disp < p.estoque_minimo:
            estoque_baixo.append({"produto": p, "disponivel": disp})

    com_saldo = list(db.scalars(select(Lote).where(Lote.quantidade > 0).order_by(Lote.validade)))
    vencendo, vencidos = [], []
    for l in com_saldo:
        dias = (l.validade - data_ref).days
        if dias < 0:
            vencidos.append({"lote": l, "dias": -dias})
        elif dias <= 30 and l.status != "bloqueado":
            nivel = "critico" if dias <= 7 else ("atencao" if dias <= 15 else "aviso")
            vencendo.append({"lote": l, "dias": dias, "nivel": nivel})
    quarentena = [l for l in com_saldo if l.status == "quarentena"]
    return {"estoque_baixo": estoque_baixo, "vencendo": vencendo, "vencidos": vencidos,
            "quarentena": quarentena}


# ---------------------------------------------------------------- rastreabilidade (RF11, RD05)

def rastrear_lote(db: Session, lote: Lote) -> list[ItemPedido]:
    return list(db.scalars(
        select(ItemPedido).join(Pedido)
        .where(ItemPedido.lote_id == lote.id, Pedido.status != "cancelado")
        .order_by(Pedido.data)
    ))


# ---------------------------------------------------------------- relatórios (RF13)

def posicao_estoque(db: Session, data_ref: date | None = None) -> list[dict]:
    data_ref = data_ref or hoje()
    linhas = []
    for p in db.scalars(select(Produto).where(Produto.ativo).order_by(Produto.nome)):
        lotes = [l for l in p.lotes if l.quantidade > 0]
        fisico = sum(l.quantidade for l in lotes)
        reservado = sum(l.reservado for l in lotes)
        indisponivel = sum(l.livre for l in lotes
                           if l.status != "liberado" or l.validade < data_ref)
        linhas.append({
            "produto": p, "fisico": fisico, "reservado": reservado,
            "indisponivel": indisponivel, "disponivel": saldo_disponivel(db, p.id, data_ref),
            "valor": round(fisico * p.preco, 2),
        })
    return linhas


def perdas_periodo(db: Session, inicio: date, fim: date) -> dict:
    perdas = list(db.scalars(
        select(Perda).where(Perda.data >= datetime.combine(inicio, datetime.min.time()),
                            Perda.data < datetime.combine(fim + timedelta(days=1), datetime.min.time()))
        .order_by(Perda.data.desc())
    ))
    por_motivo = {m: {"quantidade": 0, "valor": 0.0} for m in MOTIVOS_PERDA}
    for x in perdas:
        por_motivo[x.motivo]["quantidade"] += x.quantidade
        por_motivo[x.motivo]["valor"] += x.quantidade * x.lote.produto.preco
    total = round(sum(v["valor"] for v in por_motivo.values()), 2)
    return {"perdas": perdas, "por_motivo": por_motivo, "total": total}


def curva_abc(db: Session, inicio: date, fim: date) -> list[dict]:
    """Classe A: produtos que somam os primeiros 80% do valor vendido; B: até 95%; C: o resto."""
    vendas: dict[int, dict] = {}
    pedidos = db.scalars(
        select(Pedido).where(Pedido.status == "expedido",
                             Pedido.data_expedicao >= datetime.combine(inicio, datetime.min.time()),
                             Pedido.data_expedicao < datetime.combine(fim + timedelta(days=1), datetime.min.time()))
    )
    for ped in pedidos:
        for it in ped.itens:
            v = vendas.setdefault(it.produto_id, {"produto": it.produto, "quantidade": 0, "valor": 0.0})
            v["quantidade"] += it.quantidade
            v["valor"] += it.quantidade * it.preco_unitario
    linhas = sorted(vendas.values(), key=lambda v: v["valor"], reverse=True)
    total = sum(v["valor"] for v in linhas) or 1
    acumulado = 0.0
    for v in linhas:
        anterior = acumulado
        acumulado += v["valor"] / total * 100
        v["percentual"] = round(v["valor"] / total * 100, 1)
        v["acumulado"] = round(acumulado, 1)
        v["classe"] = "A" if anterior < 80 else ("B" if anterior < 95 else "C")
        v["valor"] = round(v["valor"], 2)
    return linhas
