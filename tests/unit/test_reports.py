from datetime import date
from decimal import Decimal as D

import pytest

from tapiceria.core import permissions
from tapiceria.core.errors import PermissionDenied, ValidationError
from tapiceria.core.models import User
from tapiceria.domain.party import Party
from tapiceria.domain.product import Product
from tapiceria.domain.purchases import PurchaseLine, PurchaseOrder
from tapiceria.domain.sales import DocLine, SalesDocument
from tapiceria.services.accounting import AccountingService
from tapiceria.services.catalog import CatalogService
from tapiceria.services.inventory import InventoryService
from tapiceria.services.parties import PartiesService
from tapiceria.services.purchases import PurchasesService
from tapiceria.services.reports import ReportsService
from tapiceria.services.sales import SalesService
from tests.fakes import ADDRESS, FakeUow, fill_company

ADMIN = User(1, "admin", "Admin", permissions.ADMIN)
CONTA = User(4, "c", "Conta", permissions.CONTABILIDAD)
VEND = User(2, "v", "Vend", permissions.VENDEDOR)
ALM = User(3, "al", "Alm", permissions.ALMACEN)


class Env:
    pass


@pytest.fixture
def env():
    e = Env()
    e.uow = FakeUow()
    fill_company(e.uow)
    for u in (ADMIN, CONTA, VEND, ALM):
        e.uow.users.rows[u.id] = u
    e.today = [date(2026, 3, 10)]
    t = lambda: e.today[0]
    e.rep = ReportsService(e.uow, today=t)
    e.sales, e.purch, e.acc = (SalesService(e.uow, today=t), PurchasesService(e.uow, today=t),
                               AccountingService(e.uow, today=t))
    parties = PartiesService(e.uow, "customer")
    e.ana = parties.create(ADMIN, Party(name="Ana", tax_id="12345678Z", payment_terms_days=30, **ADDRESS))
    e.berta = parties.create(ADMIN, Party(name="Berta", tax_id="B82846825", **ADDRESS))
    e.sup = PartiesService(e.uow, "supplier").create(ADMIN, Party(name="Telas SA"))
    cat = CatalogService(e.uow)
    e.cat = cat.create_category(ADMIN, "Telas")
    e.tela = cat.create(ADMIN, Product(reference="T1", name="Tela", unit="m", category_id=e.cat,
                                       sale_price=D("10"), cost_price=D("4")))
    e.esp = cat.create(ADMIN, Product(reference="E1", name="Espuma", unit="m2",
                                      sale_price=D("20"), cost_price=D("9.50"), vat_rate=D("10")))
    e.mo = cat.create(ADMIN, Product(reference="MO", name="Mano de obra", kind="servicio",
                                     unit="h", sale_price=D("30")))
    inv = InventoryService(e.uow)
    inv.register_entry(ADMIN, e.tela, "100")
    inv.register_entry(ADMIN, e.esp, "20")

    def invoice(customer, product, qty, price, vat, when):
        d = e.sales.save_draft(ADMIN, SalesDocument(doc_type="factura", customer_id=customer,
            lines=[DocLine("x", D(qty), D(price), vat_rate=D(vat), product_id=product)]))
        return e.sales.issue(ADMIN, d, when)
    e.invoice = invoice
    return e


# ---------------- ventas ----------------
def test_ventas_detalle_con_rectificativas_que_restan(env):
    f1 = env.invoice(env.ana, env.tela, "10", "10", "21", date(2026, 2, 5))     # 121,00
    env.invoice(env.berta, env.tela, "5", "10", "21", date(2026, 3, 1))          # 60,50
    env.sales.rectify(ADMIN, f1.id, "Error")                                     # R el 10/03
    r = env.rep.sales_report(CONTA, date(2026, 1, 1), date(2026, 3, 31))
    assert [(row[1], row[5], row[7]) for row in r.rows] == [
        ("F-2026-0001", D("100.00"), D("121.00")),
        ("F-2026-0002", D("50.00"), D("60.50")),
        ("R-2026-0001", D("-100.00"), D("-121.00"))]
    assert r.totals[5:] == (D("50.00"), D("10.50"), D("60.50"))
    assert ("IVA 21 %", "base 50,00 € · cuota 10,50 €") in r.summary
    assert "01/01/2026 al 31/03/2026" in r.subtitle


def test_ventas_el_periodo_filtra_por_fecha_de_emision(env):
    env.invoice(env.ana, env.tela, "1", "10", "21", date(2026, 2, 5))
    env.invoice(env.ana, env.tela, "1", "10", "21", date(2026, 3, 1))
    r = env.rep.sales_report(CONTA, date(2026, 3, 1), date(2026, 3, 31))
    assert [row[1] for row in r.rows] == ["F-2026-0002"]
    assert env.rep.sales_report(CONTA, date(2025, 1, 1), date(2025, 12, 31)).rows == []


def test_ventas_agrupadas_por_mes_y_por_cliente(env):
    env.invoice(env.ana, env.tela, "10", "10", "21", date(2026, 2, 5))   # 121,00
    env.invoice(env.ana, env.tela, "1", "10", "21", date(2026, 2, 20))   # 12,10
    env.invoice(env.berta, env.tela, "5", "10", "21", date(2026, 3, 1))  # 60,50
    m = env.rep.sales_report(CONTA, date(2026, 1, 1), date(2026, 12, 31), "mes")
    assert [(r[0], r[1], r[4]) for r in m.rows] == [("Febrero 2026", 2, D("133.10")),
                                                     ("Marzo 2026", 1, D("60.50"))]
    assert (m.totals[1], m.totals[4]) == (3, D("193.60"))
    c = env.rep.sales_report(CONTA, date(2026, 1, 1), date(2026, 12, 31), "cliente")
    assert [(r[0], r[2], r[5]) for r in c.rows] == [("Ana", 2, D("133.10")),
                                                     ("Berta", 1, D("60.50"))]   # mayor total primero
    assert c.totals[5] == D("193.60")


def test_ventas_desglose_de_iva_por_tipo(env):
    env.invoice(env.ana, env.tela, "10", "10", "21", date(2026, 3, 1))
    env.invoice(env.ana, env.esp, "2", "20", "10", date(2026, 3, 2))
    r = env.rep.sales_report(CONTA, date(2026, 3, 1), date(2026, 3, 31))
    assert [s for s in r.summary if s[0].startswith("IVA")] == [
        ("IVA 10 %", "base 40,00 € · cuota 4,00 €"), ("IVA 21 %", "base 100,00 € · cuota 21,00 €")]


def test_ventas_validaciones(env):
    with pytest.raises(ValidationError, match="posterior"):
        env.rep.sales_report(CONTA, date(2026, 4, 1), date(2026, 3, 1))
    with pytest.raises(ValidationError, match="Agrupación"):
        env.rep.sales_report(CONTA, date(2026, 1, 1), date(2026, 3, 1), "dia")


# ---------------- stock valorado ----------------
def test_stock_valorado_a_coste_y_a_venta(env):
    r = env.rep.stock_report(CONTA)
    assert [row[0] for row in r.rows] == ["E1", "T1"]            # sin el servicio, por nombre
    espuma, tela = r.rows
    assert (espuma[4], espuma[5], espuma[6], espuma[8]) == (D("20"), D("9.50"), D("190.00"), D("400.00"))
    assert (tela[6], tela[8]) == (D("400.00"), D("1000.00"))
    assert r.totals[6] == D("590.00") and r.totals[8] == D("1400.00")


def test_stock_filtros_categoria_y_ceros(env):
    assert [row[0] for row in env.rep.stock_report(CONTA, env.cat).rows] == ["T1"]
    InventoryService(env.uow).adjust_to_count(ADMIN, env.esp, "0", "Recuento")
    assert [row[0] for row in env.rep.stock_report(CONTA).rows] == ["T1"]
    assert [row[0] for row in env.rep.stock_report(CONTA, include_zero=True).rows] == ["E1", "T1"]
    CatalogService(env.uow).set_active(ADMIN, env.tela, False)
    assert env.rep.stock_report(CONTA).rows == []
    assert [row[0] for row in env.rep.stock_report(CONTA, include_inactive=True).rows] == ["T1"]


def test_stock_valor_redondeado_por_linea(env):
    inv = InventoryService(env.uow)
    inv.adjust_to_count(ADMIN, env.tela, "3.333", "x")
    row = env.rep.stock_report(CONTA).rows[1]
    assert row[6] == D("13.33")                                   # 3,333 x 4,00 = 13,332


# ---------------- cuentas pendientes ----------------
def test_pendientes_de_cobro_con_antiguedad(env):
    f1 = env.invoice(env.ana, env.tela, "10", "10", "21", date(2026, 1, 5))      # vence 04/02, 121,00
    env.invoice(env.berta, env.tela, "5", "10", "21", date(2026, 3, 9))          # sin plazo: vence 09/03
    env.acc.register_collection(CONTA, env.ana, "21", "efectivo", sales_document_id=f1.id)
    r = env.rep.pending_report(CONTA, "clientes")
    rows = {row[0]: row for row in r.rows}
    assert rows["F-2026-0001"][6] == D("100.00") and rows["F-2026-0001"][7] == 34   # 04/02 -> 10/03
    assert rows["F-2026-0001"][8] == "31-60 días"
    assert rows["F-2026-0002"][7] == 1 and rows["F-2026-0002"][8] == "1-30 días"
    assert r.totals[4:7] == (D("181.50"), D("21.00"), D("160.50"))
    assert dict(r.summary)["31-60 días"] == "100,00 €" and dict(r.summary)["Más de 90 días"] == "0,00 €"
    assert r.title == "Cuentas pendientes de cobro" and "10/03/2026" in r.subtitle


def test_pendientes_solo_vencidos_y_a_otra_fecha(env):
    env.invoice(env.ana, env.tela, "1", "10", "21", date(2026, 3, 1))            # vence 31/03
    assert env.rep.pending_report(CONTA, "clientes", overdue_only=True).rows == []
    r = env.rep.pending_report(CONTA, "clientes", overdue_only=True, as_of=date(2026, 5, 1))
    assert [row[7] for row in r.rows] == [31]


def test_pendientes_de_pago_a_proveedores(env):
    o = env.purch.send(ADMIN, env.purch.save_draft(ADMIN, PurchaseOrder(
        supplier_id=env.sup, lines=[PurchaseLine(env.tela, D("100"), D("4.00"), D("21"))])))
    env.purch.receive(ADMIN, o.id, {env.purch.get(ADMIN, o.id).lines[0].id: "100"})
    env.acc.register_payment(CONTA, env.sup, "84", "transferencia", purchase_order_id=o.id)
    r = env.rep.pending_report(CONTA, "proveedores")
    assert r.title == "Cuentas pendientes de pago"
    assert [(row[0], row[1], row[4], row[5], row[6]) for row in r.rows] == [
        ("OC-2026-0001", "Telas SA", D("484.00"), D("84.00"), D("400.00"))]
    assert r.columns[1].header == "Proveedor" and r.columns[5].header == "Pagado"


def test_pendientes_validacion_y_vacio(env):
    with pytest.raises(ValidationError):
        env.rep.pending_report(CONTA, "otros")
    r = env.rep.pending_report(CONTA, "clientes")
    assert r.rows == [] and r.totals[6] == 0


# ---------------- permisos ----------------
def test_permisos(env):
    for who in (VEND, ALM):
        with pytest.raises(PermissionDenied):
            env.rep.stock_report(who)
        with pytest.raises(PermissionDenied):
            env.rep.sales_report(who, date(2026, 1, 1), date(2026, 3, 1))
        with pytest.raises(PermissionDenied):
            env.rep.pending_report(who)
    assert env.rep.company_info(CONTA)["company_name"] == "Tapicería Ejemplo"
    assert env.rep.stock_report(ADMIN) and env.rep.stock_report(CONTA)
