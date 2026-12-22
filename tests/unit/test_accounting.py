from datetime import date
from decimal import Decimal as D

import pytest

from tapiceria.core import permissions
from tapiceria.core.errors import (ConflictError, NotFoundError, PermissionDenied,
                                   ValidationError)
from tapiceria.core.models import User
from tapiceria.domain.accounting import StatementLine, build_statement
from tapiceria.domain.party import Party
from tapiceria.domain.product import Product
from tapiceria.domain.purchases import PurchaseLine, PurchaseOrder
from tapiceria.domain.sales import DocLine, SalesDocument
from tapiceria.services.accounting import AccountingService
from tapiceria.services.catalog import CatalogService
from tapiceria.services.inventory import InventoryService
from tapiceria.services.parties import PartiesService
from tapiceria.services.purchases import PurchasesService
from tapiceria.services.sales import SalesService
from tests.fakes import ADDRESS, FakeUow, fill_company

ADMIN = User(1, "admin", "Admin", permissions.ADMIN)
VEND = User(2, "v", "Vendedor", permissions.VENDEDOR)
ALM = User(3, "al", "Almacén", permissions.ALMACEN)
CONTA = User(4, "c", "Conta", permissions.CONTABILIDAD)


class Env:
    pass


@pytest.fixture
def env():
    e = Env()
    e.uow = FakeUow()
    fill_company(e.uow)
    for u in (ADMIN, VEND, ALM, CONTA):
        e.uow.users.rows[u.id] = u
    e.today = [date(2026, 3, 10)]
    t = lambda: e.today[0]
    e.acc = AccountingService(e.uow, today=t)
    e.sales, e.purch = SalesService(e.uow, today=t), PurchasesService(e.uow, today=t)
    e.cust = PartiesService(e.uow, "customer").create(
        ADMIN, Party(name="Ana", tax_id="12345678Z", payment_terms_days=30, **ADDRESS))
    e.cust2 = PartiesService(e.uow, "customer").create(ADMIN, Party(name="Berta"))
    e.sup = PartiesService(e.uow, "supplier").create(
        ADMIN, Party(name="Telas SA", payment_terms_days=15))
    e.tela = CatalogService(e.uow).create(
        ADMIN, Product(reference="T1", name="Tela", unit="m", sale_price=D("10")))
    InventoryService(e.uow).register_entry(ADMIN, e.tela, "1000")

    def invoice(qty="10", price="10", customer=None):      # 10 x 10 + 21 % = 121,00
        d = e.sales.save_draft(ADMIN, SalesDocument(
            doc_type="factura", customer_id=customer or e.cust,
            lines=[DocLine("Tela", D(qty), D(price), vat_rate=D("21"), product_id=e.tela)]))
        return e.sales.issue(ADMIN, d)
    e.invoice = invoice

    def received_order(qty="100", cost="4.00", receive="100"):   # 100 x 4 + 21 % = 484,00
        o = e.purch.send(ADMIN, e.purch.save_draft(ADMIN, PurchaseOrder(
            supplier_id=e.sup, lines=[PurchaseLine(e.tela, D(qty), D(cost), D("21"))])))
        e.purch.receive(ADMIN, o.id, {e.purch.get(ADMIN, o.id).lines[0].id: receive})
        return e.purch.get(ADMIN, o.id)
    e.order = received_order
    bal = lambda rows, pid: next((r for r in rows if r.party_id == pid), None)
    e.cbal = lambda pid=e.cust: bal(e.acc.customer_balances(CONTA, True), pid)
    e.sbal = lambda: bal(e.acc.supplier_balances(CONTA, True), e.sup)
    return e


# ---------------- cobros ----------------
def test_cobro_imputado_reduce_el_pendiente(env):
    inv = env.invoice()
    assert inv.total == D("121.00")
    assert [(i.number, i.pending) for i in env.acc.open_invoices(CONTA)] == \
        [("F-2026-0001", D("121.00"))]
    env.acc.register_collection(CONTA, env.cust, "50", "efectivo", sales_document_id=inv.id)
    assert env.acc.open_invoices(CONTA)[0].pending == D("71.00")
    assert (env.cbal().billed, env.cbal().paid, env.cbal().balance) == \
        (D("121.00"), D("50.00"), D("71.00"))
    env.acc.register_collection(CONTA, env.cust, "71", "transferencia", sales_document_id=inv.id)
    assert env.acc.open_invoices(CONTA) == [] and env.cbal().balance == 0


def test_no_se_puede_cobrar_mas_de_lo_pendiente(env):
    inv = env.invoice()
    with pytest.raises(ConflictError, match="supera el pendiente.*121,00"):
        env.acc.register_collection(CONTA, env.cust, "121.01", "efectivo", sales_document_id=inv.id)
    env.acc.register_collection(CONTA, env.cust, "100", "efectivo", sales_document_id=inv.id)
    with pytest.raises(ConflictError, match="supera el pendiente.*21,00"):
        env.acc.register_collection(CONTA, env.cust, "21.01", "efectivo", sales_document_id=inv.id)
    assert env.cbal().paid == D("100.00")             # el rechazo no dejó nada registrado


def test_cobro_a_cuenta_sin_factura(env):
    env.acc.register_collection(CONTA, env.cust, "200", "efectivo", notes="Señal sofá")
    assert env.cbal().balance == D("-200.00")         # saldo a favor del cliente
    inv = env.invoice()
    assert env.cbal().balance == D("-79.00")
    assert env.acc.payments(CONTA, "cobro")[0].notes == "Señal sofá"
    assert inv.id and env.acc.open_invoices(CONTA)[0].pending == D("121.00")  # no imputado


def test_validaciones_de_importe_fecha_y_forma(env):
    for bad in ("0", "-5", "abc", "NaN"):
        with pytest.raises(ValidationError):
            env.acc.register_collection(CONTA, env.cust, bad, "efectivo")
    with pytest.raises(ValidationError, match="Forma de pago"):
        env.acc.register_collection(CONTA, env.cust, "1", "bizum")
    with pytest.raises(ValidationError, match="futura"):
        env.acc.register_collection(CONTA, env.cust, "1", "efectivo", paid_on=date(2026, 3, 11))
    env.acc.register_collection(CONTA, env.cust, "10.005", "efectivo")
    assert env.acc.payments(CONTA)[0].amount == D("10.01")     # redondeo al céntimo


def test_validaciones_de_imputacion(env):
    inv = env.invoice()
    with pytest.raises(ValidationError, match="no pertenece"):
        env.acc.register_collection(CONTA, env.cust2, "1", "efectivo", sales_document_id=inv.id)
    with pytest.raises(ValidationError, match="anterior a la de la factura"):
        env.acc.register_collection(CONTA, env.cust, "1", "efectivo", paid_on=date(2026, 3, 9),
                                    sales_document_id=inv.id)
    with pytest.raises(ValidationError, match="cliente"):
        env.acc.register_collection(CONTA, 999, "1", "efectivo")
    draft = env.sales.save_draft(ADMIN, SalesDocument(doc_type="factura", customer_id=env.cust,
        lines=[DocLine("x", D("1"), D("1"), product_id=None)]))
    with pytest.raises(ConflictError, match="emitidas"):
        env.acc.register_collection(CONTA, env.cust, "1", "efectivo", sales_document_id=draft)


def test_rectificar_una_factura_cobrada_deja_saldo_a_favor(env):
    inv = env.invoice()
    env.acc.register_collection(CONTA, env.cust, "40", "efectivo", sales_document_id=inv.id)
    env.sales.rectify(ADMIN, inv.id, "Error")
    assert env.cbal().billed == 0 and env.cbal().balance == D("-40.00")   # hay que devolver 40
    assert env.acc.open_invoices(CONTA) == []
    with pytest.raises(ConflictError, match="emitidas"):
        env.acc.register_collection(CONTA, env.cust, "1", "efectivo", sales_document_id=inv.id)


# ---------------- anulación ----------------
def test_anular_un_cobro_restaura_pendiente_y_saldo(env):
    inv = env.invoice()
    pid = env.acc.register_collection(CONTA, env.cust, "121", "efectivo", sales_document_id=inv.id)
    assert env.acc.open_invoices(CONTA) == []
    with pytest.raises(ValidationError, match="motivo"):
        env.acc.void_payment(CONTA, pid, " ")
    env.acc.void_payment(CONTA, pid, "Cheque devuelto")
    assert env.acc.open_invoices(CONTA)[0].pending == D("121.00") and env.cbal().balance == D("121.00")
    assert env.acc.payments(CONTA) == []                               # no aparece por defecto
    voided = env.acc.payments(CONTA, include_voided=True)[0]
    assert voided.voided and voided.void_reason == "Cheque devuelto"
    with pytest.raises(ConflictError, match="ya está anulado"):
        env.acc.void_payment(CONTA, pid, "otra vez")
    with pytest.raises(NotFoundError):
        env.acc.void_payment(CONTA, 999, "x")
    env.acc.register_collection(CONTA, env.cust, "121", "tarjeta", sales_document_id=inv.id)  # se puede recobrar


# ---------------- vencidas ----------------
def test_facturas_vencidas(env):
    env.invoice()                                        # vence el 09/04/2026
    assert env.acc.open_invoices(CONTA, overdue_only=True) == []
    env.today[0] = date(2026, 4, 20)
    late = env.acc.open_invoices(CONTA, overdue_only=True)
    assert [i.days_overdue(date(2026, 4, 20)) for i in late] == [11]


# ---------------- proveedores ----------------
def test_pago_a_proveedor_sobre_lo_recibido(env):
    o = env.order(qty="100", receive="50")               # solo recibido 50 x 4 + IVA = 242,00
    assert env.sbal().billed == D("242.00")
    with pytest.raises(ConflictError, match="supera lo pendiente.*242,00"):
        env.acc.register_payment(CONTA, env.sup, "242.01", "transferencia", purchase_order_id=o.id)
    env.acc.register_payment(CONTA, env.sup, "100", "transferencia", purchase_order_id=o.id)
    assert env.acc.open_purchases(CONTA)[0].pending == D("142.00")
    assert env.sbal().balance == D("142.00")
    env.purch.receive(ADMIN, o.id, {o.lines[0].id: "50"})     # llega el resto
    assert env.acc.open_purchases(CONTA)[0].pending == D("384.00")
    env.acc.register_payment(CONTA, env.sup, "384", "transferencia", purchase_order_id=o.id)
    assert env.acc.open_purchases(CONTA) == [] and env.sbal().balance == 0


def test_pago_de_pedido_sin_recibir_o_ajeno(env):
    o = env.purch.send(ADMIN, env.purch.save_draft(ADMIN, PurchaseOrder(
        supplier_id=env.sup, lines=[PurchaseLine(env.tela, D("1"), D("1"))])))
    with pytest.raises(ConflictError, match="aún no tiene mercancía"):
        env.acc.register_payment(CONTA, env.sup, "1", "efectivo", purchase_order_id=o.id)
    other = PartiesService(env.uow, "supplier").create(ADMIN, Party(name="Otro"))
    with pytest.raises(ValidationError, match="no pertenece"):
        env.acc.register_payment(CONTA, other, "1", "efectivo", purchase_order_id=o.id)
    with pytest.raises(ValidationError, match="proveedor"):
        env.acc.register_payment(CONTA, 999, "1", "efectivo")


# ---------------- extractos ----------------
def test_extracto_de_cliente_con_saldo_acumulado(env):
    inv = env.invoice()
    env.acc.register_collection(CONTA, env.cust, "21", "efectivo", sales_document_id=inv.id)
    env.sales.rectify(ADMIN, inv.id, "Devolución")
    st = env.acc.customer_statement(CONTA, env.cust)
    assert [(s.concept.split()[0], s.debit, s.credit, s.balance) for s in st] == [
        ("Factura", D("121.00"), D("0.00"), D("121.00")),
        ("Cobro", D("0.00"), D("21.00"), D("100.00")),
        ("Rectificativa", D("0.00"), D("121.00"), D("-21.00"))]   # el cliente tiene 21 a favor
    assert st[-1].balance == env.cbal().balance


def test_extracto_de_proveedor(env):
    o = env.order()
    env.acc.register_payment(CONTA, env.sup, "84", "transferencia", purchase_order_id=o.id)
    st = env.acc.supplier_statement(CONTA, env.sup)
    assert [s.balance for s in st] == [D("484.00"), D("400.00")]


def test_orden_del_extracto_cargos_antes_que_abonos_el_mismo_dia():
    d = date(2026, 1, 1)
    lines = [StatementLine(d, "abono", D("0"), D("30")), StatementLine(d, "cargo", D("50"), D("0"))]
    assert [(x.concept, x.balance) for x in build_statement(lines)] == \
        [("cargo", D("50")), ("abono", D("20"))]


# ---------------- listados y permisos ----------------
def test_saldos_a_cero_se_ocultan_por_defecto(env):
    assert env.acc.customer_balances(CONTA) == []
    env.invoice()
    assert [r.name for r in env.acc.customer_balances(CONTA)] == ["Ana"]
    assert {r.name for r in env.acc.customer_balances(CONTA, include_zero=True)} == {"Ana", "Berta"}


def test_filtros_de_movimientos(env):
    inv = env.invoice()
    o = env.order()
    env.acc.register_collection(CONTA, env.cust, "10", "efectivo", sales_document_id=inv.id)
    env.acc.register_payment(CONTA, env.sup, "20", "cheque", purchase_order_id=o.id)
    assert [p.direction for p in env.acc.payments(CONTA)] == ["pago", "cobro"] or \
        {p.direction for p in env.acc.payments(CONTA)} == {"cobro", "pago"}
    assert [p.amount for p in env.acc.payments(CONTA, "cobro", env.cust)] == [D("10.00")]
    assert env.acc.payments(CONTA, "pago", 999) == []
    assert env.acc.payments(CONTA, date_from=date(2026, 3, 11)) == []


def test_permisos(env):
    inv = env.invoice()
    for who in (VEND, ALM):
        with pytest.raises(PermissionDenied):
            env.acc.customer_balances(who)
        with pytest.raises(PermissionDenied):
            env.acc.register_collection(who, env.cust, "1", "efectivo")
    assert env.acc.open_invoices(ADMIN) and env.acc.open_invoices(CONTA)
    env.acc.register_collection(ADMIN, env.cust, "1", "efectivo", sales_document_id=inv.id)
