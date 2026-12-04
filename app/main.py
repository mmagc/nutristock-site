"""NutriStock: rotas (telas) do sistema web.

Para executar:  .venv\\Scripts\\python -m uvicorn app.main:app --reload
"""
import csv
import io
import os
from contextlib import asynccontextmanager
from datetime import date, timedelta
from pathlib import Path

from fastapi import Depends, FastAPI, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from sqlalchemy import or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from starlette.middleware.sessions import SessionMiddleware

from . import services as s
from .auth import PERFIS, conferir_senha, hash_senha, pode
from .database import Base, SessionLocal, engine, get_db
from .models import Cliente, Fornecedor, Lote, Movimentacao, Pedido, Perda, Produto, Usuario
from .seed import popular

PASTA = Path(__file__).parent


@asynccontextmanager
async def ciclo_de_vida(app: FastAPI):
    Base.metadata.create_all(engine)
    with SessionLocal() as db:
        popular(db)
    yield


app = FastAPI(title="NutriStock", lifespan=ciclo_de_vida)
app.add_middleware(SessionMiddleware, secret_key=os.getenv("NUTRISTOCK_SECRET", "troque-esta-chave-em-producao"),
                   max_age=8 * 3600)
app.mount("/static", StaticFiles(directory=PASTA / "static"), name="static")
templates = Jinja2Templates(directory=PASTA / "templates")


# ---------------------------------------------------------------- formatação para as telas

def moeda(valor) -> str:
    texto = f"{valor or 0:,.2f}"
    return "R$ " + texto.replace(",", "X").replace(".", ",").replace("X", ".")


def data_br(d) -> str:
    return d.strftime("%d/%m/%Y") if d else "-"


def datahora_br(d) -> str:
    return d.strftime("%d/%m/%Y %H:%M") if d else "-"


def temperatura(t) -> str:
    return "-" if t is None else f"{t:.1f}".replace(".", ",") + "\u00a0°C"


def dias(n: int) -> str:
    return f"{n} dia" if n == 1 else f"{n} dias"


templates.env.filters.update(moeda=moeda, data=data_br, datahora=datahora_br, doc=s.formatar_documento,
                             temperatura=temperatura, dias=dias)
templates.env.globals.update(FAIXAS=s.FAIXAS, MOTIVOS=s.MOTIVOS_PERDA, STATUS_LOTE=s.STATUS_LOTE, PERFIS=PERFIS)


# ---------------------------------------------------------------- login e permissões

class NaoAutenticado(Exception):
    pass


class SemPermissao(Exception):
    pass


@app.exception_handler(NaoAutenticado)
async def _nao_autenticado(request: Request, exc):
    # Quem chega pela raiz sem login vê a apresentação; as outras telas pedem login.
    return RedirectResponse("/inicio" if request.url.path == "/" else "/login", status_code=303)


@app.exception_handler(SemPermissao)
async def _sem_permissao(request: Request, exc):
    return templates.TemplateResponse(request, "erro.html", {
        "usuario": None, "mensagens": [], "titulo": "Acesso negado",
        "texto": "Seu perfil não tem permissão para acessar esta tela."}, status_code=403)


def usuario_atual(request: Request, db: Session = Depends(get_db)) -> Usuario:
    uid = request.session.get("uid")
    usuario = db.get(Usuario, uid) if uid else None
    if not usuario or not usuario.ativo:
        request.session.clear()
        raise NaoAutenticado()
    return usuario


def exige(*areas):
    """Dependência que só deixa entrar quem tem acesso a pelo menos uma das áreas."""
    def verificar(usuario: Usuario = Depends(usuario_atual)) -> Usuario:
        if not any(pode(usuario, a) for a in areas):
            raise SemPermissao()
        return usuario
    return verificar


def avisar(request: Request, texto: str, tipo: str = "ok") -> None:
    request.session["flash"] = request.session.get("flash", []) + [[tipo, texto]]


def tela(request: Request, nome: str, usuario: Usuario | None, status_code: int = 200, **contexto):
    mensagens = request.session.pop("flash", [])
    return templates.TemplateResponse(request, nome, {
        "usuario": usuario, "pode": lambda a: pode(usuario, a), "mensagens": mensagens,
        "hoje": s.hoje(), **contexto}, status_code=status_code)


def voltar(url: str) -> RedirectResponse:
    return RedirectResponse(url, status_code=303)


def para_int(texto, padrao=None):
    try:
        return int(str(texto).strip())
    except (TypeError, ValueError):
        return padrao


def para_float(texto):
    texto = (texto or "").strip().replace(",", ".")
    if not texto:
        return None
    try:
        return float(texto)
    except ValueError:
        raise s.RegraNegocioError("Número inválido: use apenas dígitos, vírgula ou ponto.")


def para_data(texto):
    try:
        return date.fromisoformat(texto) if texto else None
    except ValueError:
        return None


@app.get("/inicio", response_class=HTMLResponse)
def inicio(request: Request):
    return templates.TemplateResponse(request, "landing.html")


@app.get("/login", response_class=HTMLResponse)
def login_form(request: Request):
    return tela(request, "login.html", None)


@app.post("/login")
def login(request: Request, login: str = Form(...), senha: str = Form(...), db: Session = Depends(get_db)):
    u = db.scalar(select(Usuario).where(Usuario.login == login.strip().lower()))
    if not u or not u.ativo or not conferir_senha(senha, u.senha_hash):
        return tela(request, "login.html", None, status_code=401, erro="Usuário ou senha incorretos.",
                    login=login)
    request.session.clear()
    request.session["uid"] = u.id
    return voltar("/")


@app.get("/logout")
def logout(request: Request):
    request.session.clear()
    return voltar("/login")


# ---------------------------------------------------------------- painel (RF08, RF09)

@app.get("/", response_class=HTMLResponse)
def painel(request: Request, usuario: Usuario = Depends(usuario_atual), db: Session = Depends(get_db)):
    a = s.alertas(db)
    pendentes = db.scalars(select(Pedido).where(Pedido.status == "reservado").order_by(Pedido.data)).all()
    return tela(request, "painel.html", usuario, alertas=a, pendentes=pendentes)


# ---------------------------------------------------------------- produtos (RF02)

@app.get("/produtos", response_class=HTMLResponse)
def produtos(request: Request, q: str = "", usuario=Depends(exige("produtos")), db: Session = Depends(get_db)):
    consulta = select(Produto).order_by(Produto.nome)
    if q:
        termo = f"%{q.strip()}%"
        consulta = consulta.where(or_(Produto.nome.ilike(termo), Produto.codigo.ilike(termo), Produto.ean == q.strip()))
    lista = db.scalars(consulta).all()
    saldos = {p.id: s.saldo_disponivel(db, p.id) for p in lista}
    return tela(request, "produtos.html", usuario, produtos=lista, saldos=saldos, q=q)


def _form_produto(form) -> dict:
    return {k: (form.get(k) or "").strip() for k in
            ("codigo", "nome", "ean", "categoria", "unidade", "faixa_temperatura", "estoque_minimo", "preco")}


def _aplicar_produto(p: Produto, dados: dict) -> None:
    if not dados["codigo"] or not dados["nome"]:
        raise s.RegraNegocioError("Código e nome são obrigatórios.")
    if dados["faixa_temperatura"] not in s.FAIXAS:
        raise s.RegraNegocioError("Escolha a faixa de temperatura.")
    minimo = para_int(dados["estoque_minimo"], -1)
    preco = para_float(dados["preco"])
    if minimo < 0 or preco is None or preco < 0:
        raise s.RegraNegocioError("Estoque mínimo e preço devem ser números maiores ou iguais a zero.")
    if dados["ean"] and (not dados["ean"].isdigit() or len(dados["ean"]) not in (8, 12, 13, 14)):
        raise s.RegraNegocioError("EAN deve ter 8, 12, 13 ou 14 dígitos.")
    p.codigo = dados["codigo"].upper()
    p.nome = dados["nome"]
    p.ean = dados["ean"] or None
    p.categoria = dados["categoria"] or "Geral"
    p.unidade = (dados["unidade"] or "UN").upper()
    p.faixa_temperatura = dados["faixa_temperatura"]
    p.estoque_minimo = minimo
    p.preco = preco


@app.get("/produtos/novo", response_class=HTMLResponse)
def produto_novo_form(request: Request, usuario=Depends(exige("produtos"))):
    return tela(request, "produto_form.html", usuario, produto=None, dados={"faixa_temperatura": "seco"})


@app.post("/produtos/novo")
async def produto_novo(request: Request, usuario=Depends(exige("produtos")), db: Session = Depends(get_db)):
    dados = _form_produto(await request.form())
    p = Produto()
    try:
        _aplicar_produto(p, dados)
        db.add(p)
        db.commit()
    except s.RegraNegocioError as e:
        db.rollback()
        return tela(request, "produto_form.html", usuario, 400, produto=None, dados=dados, erro=str(e))
    except IntegrityError:
        db.rollback()
        return tela(request, "produto_form.html", usuario, 400, produto=None, dados=dados,
                    erro="Já existe um produto com este código.")
    avisar(request, f"Produto {p.nome} cadastrado.")
    return voltar("/produtos")


@app.get("/produtos/{pid}/editar", response_class=HTMLResponse)
def produto_editar_form(pid: int, request: Request, usuario=Depends(exige("produtos")), db: Session = Depends(get_db)):
    p = db.get(Produto, pid)
    if not p:
        return voltar("/produtos")
    dados = {"codigo": p.codigo, "nome": p.nome, "ean": p.ean or "", "categoria": p.categoria,
             "unidade": p.unidade, "faixa_temperatura": p.faixa_temperatura,
             "estoque_minimo": p.estoque_minimo, "preco": f"{p.preco:.2f}"}
    return tela(request, "produto_form.html", usuario, produto=p, dados=dados)


@app.post("/produtos/{pid}/editar")
async def produto_editar(pid: int, request: Request, usuario=Depends(exige("produtos")), db: Session = Depends(get_db)):
    p = db.get(Produto, pid)
    if not p:
        return voltar("/produtos")
    dados = _form_produto(await request.form())
    try:
        _aplicar_produto(p, dados)
        db.commit()
    except (s.RegraNegocioError, IntegrityError) as e:
        db.rollback()
        erro = str(e) if isinstance(e, s.RegraNegocioError) else "Já existe um produto com este código."
        return tela(request, "produto_form.html", usuario, 400, produto=p, dados=dados, erro=erro)
    avisar(request, f"Produto {p.nome} atualizado.")
    return voltar("/produtos")


@app.post("/produtos/{pid}/ativo")
def produto_ativo(pid: int, request: Request, usuario=Depends(exige("produtos")), db: Session = Depends(get_db)):
    p = db.get(Produto, pid)
    if p:
        p.ativo = not p.ativo
        db.commit()
        avisar(request, f"Produto {p.nome} {'reativado' if p.ativo else 'inativado'}.")
    return voltar("/produtos")


# ---------------------------------------------------------------- fornecedores e clientes (RF03)

@app.get("/fornecedores", response_class=HTMLResponse)
def fornecedores(request: Request, editar: int | None = None, usuario=Depends(exige("fornecedores")),
                 db: Session = Depends(get_db)):
    lista = db.scalars(select(Fornecedor).order_by(Fornecedor.razao_social)).all()
    f = db.get(Fornecedor, editar) if editar else None
    dados = {"cnpj": s.formatar_documento(f.cnpj), "razao_social": f.razao_social, "contato": f.contato,
             "fid": str(f.id)} if f else {}
    return tela(request, "fornecedores.html", usuario, fornecedores=lista, dados=dados)


@app.post("/fornecedores")
def fornecedor_salvar(request: Request, cnpj: str = Form(""), razao_social: str = Form(""), contato: str = Form(""),
                      fid: str = Form(""), usuario=Depends(exige("fornecedores")), db: Session = Depends(get_db)):
    dados = {"cnpj": cnpj, "razao_social": razao_social, "contato": contato, "fid": fid}
    try:
        if not s.validar_cnpj(cnpj):
            raise s.RegraNegocioError("CNPJ inválido (RD06).")
        if not razao_social.strip():
            raise s.RegraNegocioError("Informe a razão social.")
        f = db.get(Fornecedor, int(fid)) if fid else Fornecedor()
        f.cnpj, f.razao_social, f.contato = s.so_digitos(cnpj), razao_social.strip(), contato.strip()
        db.add(f)
        db.commit()
    except (s.RegraNegocioError, IntegrityError) as e:
        db.rollback()
        erro = str(e) if isinstance(e, s.RegraNegocioError) else "CNPJ já cadastrado."
        lista = db.scalars(select(Fornecedor).order_by(Fornecedor.razao_social)).all()
        return tela(request, "fornecedores.html", usuario, 400, fornecedores=lista, dados=dados, erro=erro)
    avisar(request, f"Fornecedor {f.razao_social} salvo.")
    return voltar("/fornecedores")


@app.get("/clientes", response_class=HTMLResponse)
def clientes(request: Request, q: str = "", editar: int | None = None, usuario=Depends(exige("clientes")),
             db: Session = Depends(get_db)):
    consulta = select(Cliente).order_by(Cliente.nome)
    if q:
        consulta = consulta.where(or_(Cliente.nome.ilike(f"%{q}%"), Cliente.documento == s.so_digitos(q)))
    c = db.get(Cliente, editar) if editar else None
    dados = {"documento": s.formatar_documento(c.documento), "nome": c.nome, "endereco": c.endereco,
             "tipo": c.tipo, "cid": str(c.id)} if c else {}
    return tela(request, "clientes.html", usuario, clientes=db.scalars(consulta).all(), dados=dados, q=q)


@app.post("/clientes")
def cliente_salvar(request: Request, documento: str = Form(""), nome: str = Form(""), endereco: str = Form(""),
                   tipo: str = Form("varejo"), cid: str = Form(""), usuario=Depends(exige("clientes")),
                   db: Session = Depends(get_db)):
    dados = {"documento": documento, "nome": nome, "endereco": endereco, "tipo": tipo, "cid": cid}
    try:
        doc = s.validar_documento(documento)
        if not nome.strip():
            raise s.RegraNegocioError("Informe o nome do cliente.")
        if tipo not in ("varejo", "restaurante"):
            raise s.RegraNegocioError("Tipo de cliente inválido.")
        c = db.get(Cliente, int(cid)) if cid else Cliente()
        c.documento, c.nome, c.endereco, c.tipo = doc, nome.strip(), endereco.strip(), tipo
        db.add(c)
        db.commit()
    except (s.RegraNegocioError, IntegrityError) as e:
        db.rollback()
        erro = str(e) if isinstance(e, s.RegraNegocioError) else "CPF/CNPJ já cadastrado."
        lista = db.scalars(select(Cliente).order_by(Cliente.nome)).all()
        return tela(request, "clientes.html", usuario, 400, clientes=lista, dados=dados, erro=erro, q="")
    avisar(request, f"Cliente {c.nome} salvo.")
    return voltar("/clientes")


# ---------------------------------------------------------------- entrada de mercadoria (RF04)

def _contexto_entrada(db: Session) -> dict:
    return {
        "produtos": db.scalars(select(Produto).where(Produto.ativo).order_by(Produto.nome)).all(),
        "fornecedores": db.scalars(select(Fornecedor).order_by(Fornecedor.razao_social)).all(),
        "ultimas": db.scalars(select(Lote).order_by(Lote.data_entrada.desc(), Lote.id.desc()).limit(10)).all(),
    }


@app.get("/entrada", response_class=HTMLResponse)
def entrada_form(request: Request, usuario=Depends(exige("entrada")), db: Session = Depends(get_db)):
    return tela(request, "entrada.html", usuario, dados={}, **_contexto_entrada(db))


@app.post("/entrada")
async def entrada(request: Request, usuario=Depends(exige("entrada")), db: Session = Depends(get_db)):
    form = await request.form()
    dados = {k: (form.get(k) or "").strip() for k in
             ("produto", "fornecedor_id", "numero_lote", "nota_fiscal", "fabricacao", "validade",
              "quantidade", "temperatura")}
    try:
        produto = s.buscar_produto(db, dados["produto"])
        if not produto:
            raise s.RegraNegocioError("Produto não encontrado. Digite o código, o nome ou leia o código de barras.")
        fornecedor = db.get(Fornecedor, para_int(dados["fornecedor_id"], 0))
        if not fornecedor:
            raise s.RegraNegocioError("Escolha o fornecedor.")
        lote = s.registrar_entrada(
            db, produto=produto, fornecedor=fornecedor, numero_lote=dados["numero_lote"],
            nota_fiscal=dados["nota_fiscal"], fabricacao=para_data(dados["fabricacao"]),
            validade=para_data(dados["validade"]), quantidade=para_int(dados["quantidade"], 0),
            temperatura=para_float(dados["temperatura"]), usuario=usuario)
        db.commit()
    except s.RegraNegocioError as e:
        db.rollback()
        return tela(request, "entrada.html", usuario, 400, dados=dados, erro=str(e), **_contexto_entrada(db))
    if lote.status == "quarentena":
        avisar(request, f"Lote {lote.numero} recebido, mas ficou em QUARENTENA: temperatura fora da faixa. "
                        "A Qualidade precisa avaliar.", "alerta")
    else:
        avisar(request, f"Entrada registrada: {lote.quantidade} {produto.unidade} de {produto.nome}, lote {lote.numero}.")
    return voltar("/entrada")


# ---------------------------------------------------------------- estoque, lotes e rastreio (RF11, RF12, RF14)

@app.get("/estoque", response_class=HTMLResponse)
def estoque(request: Request, q: str = "", situacao: str = "", todos: str = "",
            usuario=Depends(exige("estoque")), db: Session = Depends(get_db)):
    consulta = select(Lote).join(Produto).order_by(Produto.nome, Lote.validade)
    if not todos:
        consulta = consulta.where(Lote.quantidade > 0)
    if q:
        consulta = consulta.where(or_(Produto.nome.ilike(f"%{q}%"), Produto.codigo.ilike(f"%{q}%"),
                                      Lote.numero.ilike(f"%{q}%"), Produto.ean == q.strip()))
    lotes = db.scalars(consulta).all()
    hoje = s.hoje()
    if situacao:
        lotes = [l for l in lotes if s.situacao_lote(l, hoje) == situacao]
    return tela(request, "estoque.html", usuario, lotes=lotes, q=q, situacao=situacao, todos=todos,
                situacao_lote=s.situacao_lote)


@app.get("/lotes/{lid}", response_class=HTMLResponse)
def lote_detalhe(lid: int, request: Request, usuario=Depends(exige("estoque")), db: Session = Depends(get_db)):
    lote = db.get(Lote, lid)
    if not lote:
        return voltar("/estoque")
    movs = db.scalars(select(Movimentacao).where(Movimentacao.lote_id == lid).order_by(Movimentacao.data.desc())).all()
    return tela(request, "lote.html", usuario, lote=lote, destinos=s.rastrear_lote(db, lote), movs=movs,
                situacao=s.situacao_lote(lote))


@app.post("/lotes/{lid}/bloquear")
def lote_bloquear(lid: int, request: Request, motivo: str = Form(""), usuario=Depends(exige("qualidade")),
                  db: Session = Depends(get_db)):
    lote = db.get(Lote, lid)
    try:
        s.bloquear_lote(db, lote, motivo, usuario)
        db.commit()
        avisar(request, f"Lote {lote.numero} bloqueado. Ele não pode mais ser vendido.", "alerta")
    except s.RegraNegocioError as e:
        db.rollback()
        avisar(request, str(e), "erro")
    return voltar(f"/lotes/{lid}")


@app.post("/lotes/{lid}/liberar")
def lote_liberar(lid: int, request: Request, usuario=Depends(exige("qualidade")), db: Session = Depends(get_db)):
    lote = db.get(Lote, lid)
    try:
        s.liberar_lote(db, lote, usuario)
        db.commit()
        avisar(request, f"Lote {lote.numero} liberado para venda.")
    except s.RegraNegocioError as e:
        db.rollback()
        avisar(request, str(e), "erro")
    return voltar(f"/lotes/{lid}")


@app.post("/lotes/{lid}/inventario")
def lote_inventario(lid: int, request: Request, contagem: str = Form(""), usuario=Depends(exige("inventario")),
                    db: Session = Depends(get_db)):
    lote = db.get(Lote, lid)
    try:
        dif = s.registrar_inventario(db, lote, para_int(contagem, -1), usuario)
        db.commit()
        avisar(request, "Contagem confere com o sistema." if dif == 0 else
               f"Saldo ajustado em {dif:+d}. Diferença registrada no histórico.", "ok" if dif == 0 else "alerta")
    except s.RegraNegocioError as e:
        db.rollback()
        avisar(request, str(e), "erro")
    return voltar(f"/lotes/{lid}")


# ---------------------------------------------------------------- perdas (RF10)

def _contexto_perdas(db: Session) -> dict:
    return {
        "lotes": db.scalars(select(Lote).join(Produto).where(Lote.quantidade > Lote.reservado)
                            .order_by(Lote.validade)).all(),
        "perdas": db.scalars(select(Perda).order_by(Perda.data.desc()).limit(30)).all(),
    }


@app.get("/perdas", response_class=HTMLResponse)
def perdas(request: Request, lote: int | None = None, usuario=Depends(exige("perdas")), db: Session = Depends(get_db)):
    return tela(request, "perdas.html", usuario, dados={"lote_id": str(lote or "")}, **_contexto_perdas(db))


@app.post("/perdas")
def perda_registrar(request: Request, lote_id: str = Form(""), quantidade: str = Form(""), motivo: str = Form(""),
                    observacao: str = Form(""), usuario=Depends(exige("perdas")), db: Session = Depends(get_db)):
    dados = {"lote_id": lote_id, "quantidade": quantidade, "motivo": motivo, "observacao": observacao}
    try:
        lote = db.get(Lote, para_int(lote_id, 0))
        if not lote:
            raise s.RegraNegocioError("Escolha o lote.")
        s.registrar_perda(db, lote, para_int(quantidade, 0), motivo, observacao, usuario)
        db.commit()
    except s.RegraNegocioError as e:
        db.rollback()
        return tela(request, "perdas.html", usuario, 400, dados=dados, erro=str(e), **_contexto_perdas(db))
    avisar(request, f"Perda registrada no lote {lote.numero}.")
    return voltar("/perdas")


# ---------------------------------------------------------------- pedidos (RF05, RF06, RF07)

@app.get("/pedidos", response_class=HTMLResponse)
def pedidos(request: Request, status: str = "", usuario=Depends(exige("pedidos", "expedicao")),
            db: Session = Depends(get_db)):
    consulta = select(Pedido).order_by(Pedido.id.desc()).limit(100)
    if status:
        consulta = consulta.where(Pedido.status == status)
    return tela(request, "pedidos.html", usuario, pedidos=db.scalars(consulta).all(), status=status)


def _contexto_pedido(db: Session) -> dict:
    return {
        "clientes": db.scalars(select(Cliente).order_by(Cliente.nome)).all(),
        "produtos": db.scalars(select(Produto).where(Produto.ativo).order_by(Produto.nome)).all(),
    }


@app.get("/pedidos/novo", response_class=HTMLResponse)
def pedido_novo_form(request: Request, usuario=Depends(exige("pedidos")), db: Session = Depends(get_db)):
    return tela(request, "pedido_novo.html", usuario, dados={"cliente_id": "", "linhas": [("", "")] * 6},
                **_contexto_pedido(db))


@app.post("/pedidos/novo")
async def pedido_novo(request: Request, usuario=Depends(exige("pedidos")), db: Session = Depends(get_db)):
    form = await request.form()
    linhas = list(zip(form.getlist("produto"), form.getlist("quantidade")))
    dados = {"cliente_id": form.get("cliente_id", ""), "linhas": linhas}
    try:
        cliente = db.get(Cliente, para_int(dados["cliente_id"], 0))
        if not cliente:
            raise s.RegraNegocioError("Escolha o cliente.")
        itens = []
        for texto, qtd in linhas:
            if not texto.strip() and not qtd.strip():
                continue
            produto = s.buscar_produto(db, texto)
            if not produto:
                raise s.RegraNegocioError(f"Produto não encontrado: {texto}")
            itens.append((produto, para_int(qtd, 0)))
        pedido = s.criar_pedido(db, cliente=cliente, itens=itens, usuario=usuario)
        db.commit()
    except s.RegraNegocioError as e:
        db.rollback()
        return tela(request, "pedido_novo.html", usuario, 400, dados=dados, erro=str(e), **_contexto_pedido(db))
    avisar(request, f"Pedido {pedido.id} criado e estoque reservado.")
    return voltar(f"/pedidos/{pedido.id}")


@app.get("/pedidos/{pid}", response_class=HTMLResponse)
def pedido_detalhe(pid: int, request: Request, usuario=Depends(exige("pedidos", "expedicao")),
                   db: Session = Depends(get_db)):
    p = db.get(Pedido, pid)
    if not p:
        return voltar("/pedidos")
    return tela(request, "pedido.html", usuario, pedido=p)


@app.post("/pedidos/{pid}/expedir")
def pedido_expedir(pid: int, request: Request, usuario=Depends(exige("expedicao")), db: Session = Depends(get_db)):
    p = db.get(Pedido, pid)
    try:
        s.expedir_pedido(db, p, usuario)
        db.commit()
        avisar(request, f"Pedido {p.id} expedido. Estoque baixado.")
    except s.RegraNegocioError as e:
        db.rollback()
        avisar(request, str(e), "erro")
    return voltar(f"/pedidos/{pid}")


@app.post("/pedidos/{pid}/cancelar")
def pedido_cancelar(pid: int, request: Request, usuario=Depends(exige("pedidos")), db: Session = Depends(get_db)):
    p = db.get(Pedido, pid)
    try:
        s.cancelar_pedido(db, p, usuario)
        db.commit()
        avisar(request, f"Pedido {p.id} cancelado. Reserva liberada.", "alerta")
    except s.RegraNegocioError as e:
        db.rollback()
        avisar(request, str(e), "erro")
    return voltar(f"/pedidos/{pid}")


# ---------------------------------------------------------------- relatórios (RF13) e histórico (RF15)

def csv_resposta(nome: str, cabecalho: list[str], linhas: list[list]) -> Response:
    """CSV com ; e BOM: abre direto no Excel em português."""
    buffer = io.StringIO()
    escritor = csv.writer(buffer, delimiter=";")
    escritor.writerow(cabecalho)
    for linha in linhas:
        escritor.writerow([str(c).replace(".", ",") if isinstance(c, float) else c for c in linha])
    return Response("﻿" + buffer.getvalue(), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="{nome}.csv"'})


def _periodo(inicio: str, fim: str) -> tuple[date, date]:
    f = para_data(fim) or s.hoje()
    i = para_data(inicio) or (f - timedelta(days=30))
    return i, f


@app.get("/relatorios", response_class=HTMLResponse)
def relatorios(request: Request, usuario=Depends(exige("relatorios"))):
    return tela(request, "relatorios.html", usuario)


@app.get("/relatorios/estoque")
def rel_estoque(request: Request, formato: str = "", usuario=Depends(exige("relatorios")),
                db: Session = Depends(get_db)):
    linhas = s.posicao_estoque(db)
    if formato == "csv":
        return csv_resposta("posicao_estoque", ["Código", "Produto", "Unidade", "Físico", "Reservado",
                                                "Indisponível", "Disponível", "Mínimo", "Valor (R$)"],
                            [[l["produto"].codigo, l["produto"].nome, l["produto"].unidade, l["fisico"],
                              l["reservado"], l["indisponivel"], l["disponivel"], l["produto"].estoque_minimo,
                              l["valor"]] for l in linhas])
    return tela(request, "rel_estoque.html", usuario, linhas=linhas, total=sum(l["valor"] for l in linhas))


@app.get("/relatorios/perdas")
def rel_perdas(request: Request, inicio: str = "", fim: str = "", formato: str = "",
               usuario=Depends(exige("relatorios")), db: Session = Depends(get_db)):
    i, f = _periodo(inicio, fim)
    r = s.perdas_periodo(db, i, f)
    if formato == "csv":
        return csv_resposta("perdas", ["Data", "Produto", "Lote", "Quantidade", "Motivo", "Valor (R$)", "Observação"],
                            [[datahora_br(p.data), p.lote.produto.nome, p.lote.numero, p.quantidade,
                              s.MOTIVOS_PERDA[p.motivo], round(p.quantidade * p.lote.produto.preco, 2), p.observacao]
                             for p in r["perdas"]])
    return tela(request, "rel_perdas.html", usuario, r=r, inicio=i, fim=f)


@app.get("/relatorios/abc")
def rel_abc(request: Request, inicio: str = "", fim: str = "", formato: str = "",
            usuario=Depends(exige("relatorios")), db: Session = Depends(get_db)):
    i, f = _periodo(inicio, fim)
    linhas = s.curva_abc(db, i, f)
    if formato == "csv":
        return csv_resposta("curva_abc", ["Classe", "Código", "Produto", "Quantidade", "Valor (R$)", "%", "% acumulado"],
                            [[l["classe"], l["produto"].codigo, l["produto"].nome, l["quantidade"], l["valor"],
                              l["percentual"], l["acumulado"]] for l in linhas])
    return tela(request, "rel_abc.html", usuario, linhas=linhas, inicio=i, fim=f)


@app.get("/historico", response_class=HTMLResponse)
def historico(request: Request, tipo: str = "", usuario=Depends(exige("relatorios", "qualidade")),
              db: Session = Depends(get_db)):
    consulta = select(Movimentacao).order_by(Movimentacao.data.desc(), Movimentacao.id.desc()).limit(300)
    if tipo:
        consulta = consulta.where(Movimentacao.tipo == tipo)
    return tela(request, "historico.html", usuario, movs=db.scalars(consulta).all(), tipo=tipo)


# ---------------------------------------------------------------- usuários (somente administrador)

@app.get("/usuarios", response_class=HTMLResponse)
def usuarios(request: Request, usuario=Depends(exige("usuarios")), db: Session = Depends(get_db)):
    return tela(request, "usuarios.html", usuario, usuarios=db.scalars(select(Usuario).order_by(Usuario.nome)).all(),
                dados={})


@app.post("/usuarios")
def usuario_criar(request: Request, nome: str = Form(""), login: str = Form(""), senha: str = Form(""),
                  perfil: str = Form(""), usuario=Depends(exige("usuarios")), db: Session = Depends(get_db)):
    dados = {"nome": nome, "login": login, "perfil": perfil}
    try:
        if not nome.strip() or not login.strip():
            raise s.RegraNegocioError("Nome e login são obrigatórios.")
        if len(senha) < 8:
            raise s.RegraNegocioError("A senha deve ter pelo menos 8 caracteres.")
        if perfil not in PERFIS:
            raise s.RegraNegocioError("Escolha o perfil.")
        db.add(Usuario(nome=nome.strip(), login=login.strip().lower(), senha_hash=hash_senha(senha), perfil=perfil))
        db.commit()
    except (s.RegraNegocioError, IntegrityError) as e:
        db.rollback()
        erro = str(e) if isinstance(e, s.RegraNegocioError) else "Este login já existe."
        return tela(request, "usuarios.html", usuario, 400,
                    usuarios=db.scalars(select(Usuario).order_by(Usuario.nome)).all(), dados=dados, erro=erro)
    avisar(request, f"Usuário {login} criado.")
    return voltar("/usuarios")


@app.post("/usuarios/{uid}/ativo")
def usuario_ativo(uid: int, request: Request, usuario=Depends(exige("usuarios")), db: Session = Depends(get_db)):
    u = db.get(Usuario, uid)
    if u and u.id != usuario.id:
        u.ativo = not u.ativo
        db.commit()
        avisar(request, f"Usuário {u.login} {'reativado' if u.ativo else 'desativado'}.")
    return voltar("/usuarios")
