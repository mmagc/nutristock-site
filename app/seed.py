"""Dados de exemplo para demonstração e homologação.

Roda sozinho na primeira execução (banco vazio). Para recriar do zero:
    apague o arquivo nutristock.db e inicie o sistema de novo.

Usuários de teste (login / senha):
    admin / admin123        compras / compras123      armazem / armazem123
    vendas / vendas123      qualidade / qualidade123  diretoria / diretoria123
"""
from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import services as s
from .auth import hash_senha
from .models import Cliente, Fornecedor, Produto, Usuario


def _com_digitos_cnpj(base12: str) -> str:
    pesos1 = [5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2]
    pesos2 = [6] + pesos1
    d = base12
    for pesos in (pesos1, pesos2):
        resto = sum(int(d[i]) * pesos[i] for i in range(len(d))) % 11
        d += str(0 if resto < 2 else 11 - resto)
    return d


def _com_digitos_cpf(base9: str) -> str:
    d = base9
    for tamanho in (9, 10):
        soma = sum(int(d[i]) * (tamanho + 1 - i) for i in range(tamanho))
        d += str((soma * 10) % 11 % 10)
    return d


def popular(db: Session) -> None:
    if db.scalar(select(Usuario)):
        return  # já tem dados

    usuarios = {}
    for login, nome, perfil in [
        ("admin", "Administrador do Sistema", "admin"),
        ("compras", "Paulo Souza (Compras)", "compras"),
        ("armazem", "Jéssica Lima (Armazém)", "armazem"),
        ("vendas", "Marcos Alves (Vendas)", "vendas"),
        ("qualidade", "Ana Ribeiro (Qualidade)", "qualidade"),
        ("diretoria", "Renata Moreira (Diretoria)", "diretoria"),
    ]:
        u = Usuario(login=login, nome=nome, perfil=perfil, senha_hash=hash_senha(f"{login}123"))
        db.add(u)
        usuarios[login] = u
    db.flush()
    admin = usuarios["admin"]

    produtos = {}
    for codigo, nome, ean, cat, un, faixa, minimo, preco in [
        ("P001", "Arroz Tipo 1 5 kg", "7891000100011", "Grãos", "PCT", "seco", 100, 24.90),
        ("P002", "Feijão Carioca 1 kg", "7891000100028", "Grãos", "PCT", "seco", 80, 8.50),
        ("P003", "Óleo de Soja 900 ml", "7891000100035", "Mercearia", "UN", "seco", 120, 7.20),
        ("P004", "Iogurte Natural 170 g", "7891000100042", "Laticínios", "UN", "refrigerado", 60, 2.80),
        ("P005", "Queijo Mussarela", "7891000100059", "Frios", "KG", "refrigerado", 40, 38.90),
        ("P006", "Presunto Cozido", "7891000100066", "Frios", "KG", "refrigerado", 30, 29.90),
        ("P007", "Manteiga com Sal 200 g", "7891000100073", "Laticínios", "UN", "refrigerado", 50, 12.40),
        ("P008", "Batata Pré-Frita 2 kg", "7891000100080", "Congelados", "PCT", "congelado", 40, 22.50),
        ("P009", "Hambúrguer Bovino cx 36 un", "7891000100097", "Congelados", "CX", "congelado", 20, 89.00),
        ("P010", "Molho de Tomate 340 g", "7891000100103", "Mercearia", "UN", "seco", 150, 3.10),
    ]:
        p = Produto(codigo=codigo, nome=nome, ean=ean, categoria=cat, unidade=un,
                    faixa_temperatura=faixa, estoque_minimo=minimo, preco=preco)
        db.add(p)
        produtos[codigo] = p

    f1 = Fornecedor(cnpj=_com_digitos_cnpj("112223330001"), razao_social="Cerealista Bom Grão Ltda.",
                    contato="vendas@bomgrao.exemplo")
    f2 = Fornecedor(cnpj=_com_digitos_cnpj("445556660001"), razao_social="Laticínios Serra Azul S.A.",
                    contato="(35) 3333-0000")
    f3 = Fornecedor(cnpj=_com_digitos_cnpj("778889990001"), razao_social="FrigoSul Congelados Ltda.",
                    contato="pedidos@frigosul.exemplo")
    db.add_all([f1, f2, f3])

    clientes = [
        Cliente(documento=_com_digitos_cnpj("123123120001"), nome="Mercadinho Vila Nova",
                endereco="R. das Flores, 120 - Guarulhos", tipo="varejo"),
        Cliente(documento=_com_digitos_cnpj("321321320001"), nome="Padaria Pão Dourado",
                endereco="Av. Tiradentes, 900 - Guarulhos", tipo="varejo"),
        Cliente(documento=_com_digitos_cnpj("456456450001"), nome="Restaurante Sabor Caseiro",
                endereco="R. Augusta, 45 - São Paulo", tipo="restaurante"),
        Cliente(documento=_com_digitos_cnpj("654654650001"), nome="Lanchonete do Zé",
                endereco="R. Voluntários, 300 - São Paulo", tipo="restaurante"),
        Cliente(documento=_com_digitos_cpf("123456789"), nome="José Pereira (MEI, feirante)",
                endereco="Feira livre de Itaquera", tipo="varejo"),
    ]
    db.add_all(clientes)
    db.flush()

    hoje = s.hoje()
    d = lambda dias: hoje + timedelta(days=dias)  # noqa: E731

    def entrada(cod, forn, lote, fab, val, qtd, temp):
        return s.registrar_entrada(db, produto=produtos[cod], fornecedor=forn, numero_lote=lote,
                                   nota_fiscal=f"NF{lote[-4:]}", fabricacao=fab, validade=val,
                                   quantidade=qtd, temperatura=temp, usuario=admin)

    entrada("P001", f1, "ARZ-2601", d(-60), d(300), 250, None)
    entrada("P002", f1, "FEI-2602", d(-40), d(200), 60, None)          # abaixo do mínimo (80)
    entrada("P003", f1, "OLE-2603", d(-30), d(330), 200, None)
    entrada("P004", f2, "IOG-2604", d(-20), d(5), 40, 4.0)              # vence em 5 dias
    entrada("P004", f2, "IOG-2605", d(-5), d(25), 80, 5.0)              # vence em 25 dias
    entrada("P004", f2, "IOG-2606", d(-2), d(30), 50, 12.0)             # quarentena (12 °C)
    entrada("P005", f2, "MUS-2607", d(-15), d(12), 35, 6.0)             # vence em 12 dias
    entrada("P006", f2, "PRE-2608", d(-10), d(45), 60, 3.0)
    entrada("P007", f2, "MAN-2609", d(-30), d(90), 70, 4.0)
    entrada("P008", f3, "BAT-2610", d(-90), d(270), 100, -20.0)
    entrada("P009", f3, "HAM-2611", d(-60), d(180), 15, -19.0)          # abaixo do mínimo (20)
    entrada("P010", f1, "MOL-2612", d(-100), d(400), 300, None)
    vencido = entrada("P002", f1, "FEI-2550", d(-200), d(200), 10, None)
    vencido.validade = d(-3)                                            # lote que venceu há 3 dias
    db.flush()

    vend = usuarios["vendas"]
    arm = usuarios["armazem"]
    pedidos = [
        (clientes[0], [("P001", 40), ("P002", 20), ("P010", 60)]),
        (clientes[2], [("P005", 10), ("P006", 15), ("P008", 30), ("P004", 30)]),
        (clientes[3], [("P009", 5), ("P008", 20), ("P003", 24)]),
        (clientes[1], [("P007", 12), ("P004", 20)]),
    ]
    criados = []
    for cliente, itens in pedidos:
        criados.append(s.criar_pedido(db, cliente=cliente, usuario=vend,
                                      itens=[(produtos[c], q) for c, q in itens]))
    for p in criados[:3]:
        s.expedir_pedido(db, p, arm)

    s.registrar_perda(db, db.get(type(vencido), vencido.id), 4, "avaria", "Embalagens rasgadas na descarga", arm)
    db.commit()
