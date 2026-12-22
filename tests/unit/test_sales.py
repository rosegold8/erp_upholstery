from datetime import date
from decimal import Decimal as D

import pytest

from tapiceria.core import permissions
from tapiceria.core.errors import (ConflictError, NotFoundError, PermissionDenied,
                                   ValidationError)
from tapiceria.core.models import User
from tapiceria.domain.party import Party
from tapiceria.domain.product import Product
from tapiceria.domain.sales import DocLine, SalesDocument
from tapiceria.services.catalog import CatalogService
from tapiceria.services.inventory import InventoryService
from tapiceria.services.parties import PartiesService
from tapiceria.services.sales import SalesService
from tests.fakes import ADDRESS, FakeUow, fill_company

ADMIN = User(1, "admin", "Admin", permissions.ADMIN)
VEND = User(2, "v", "Vendedor", permissions.VENDEDOR)
CONTA = User(4, "c", "Conta", permissions.CONTABILIDAD)


class Env:
    pass


@pytest.fixture
def env():
    e = Env()
    e.uow = FakeUow()
    fill_company(e.uow)
    e.today = [date(2026, 3, 10)]
    e.svc = SalesService(e.uow, today=lambda: e.today[0])
    for u in (ADMIN, VEND, CONTA):
        e.uow.users.rows[u.id] = u
    parties = PartiesService(e.uow, "customer")
    e.cust = parties.create(ADMIN, Party(name="Ana", tax_id="12345678Z", payment_terms_days=30, **ADDRESS))
    e.cust_notax = parties.create(ADMIN, Party(name="Sin NIF"))
    cat, inv = CatalogService(e.uow), InventoryService(e.uow)
    e.tela = cat.create(ADMIN, Product(reference="T1", name="Tela", unit="m", sale_price=D("10")))
    e.mo = cat.create(ADMIN, Product(reference="MO", name="Mano de obra", kind="servicio",
                                     unit="h", sale_price=D("30")))
    inv.register_entry(ADMIN, e.tela, "100")
    e.inv = inv
    e.stock = lambda: e.uow.products.rows[e.tela].stock

    def doc(doc_type="factura", customer=None, qty="2", price="10", product=None, **kw):
        line = DocLine("Tela", D(qty), D(price), vat_rate=D("21"),
                       product_id=e.tela if product is None else product)
        return SalesDocument(doc_type=doc_type, customer_id=customer or e.cust, lines=[line], **kw)
    e.doc = doc
    return e


def new_invoice(e, **kw):
    return e.svc.save_draft(ADMIN, e.doc(**kw))


# ---------------- borradores ----------------
def test_borrador_calcula_totales_y_no_tiene_numero(env):
    did = new_invoice(env, qty="3", price="10")
    d = env.svc.get(ADMIN, did)
    assert (d.status, d.full_number, d.subtotal, d.vat_total, d.total) == \
        ("borrador", None, D("30.00"), D("6.30"), D("36.30"))
    assert d.customer_name == "Ana"


def test_editar_y_eliminar_borrador(env):
    did = new_invoice(env)
    env.svc.save_draft(ADMIN, env.doc(id=did, qty="5"))
    assert env.svc.get(ADMIN, did).subtotal == D("50.00")
    env.svc.delete_draft(ADMIN, did)
    with pytest.raises(NotFoundError):
        env.svc.get(ADMIN, did)


def test_no_se_puede_editar_ni_borrar_un_documento_emitido(env):
    did = new_invoice(env)
    env.svc.issue(ADMIN, did)
    with pytest.raises(ConflictError, match="borrador"):
        env.svc.save_draft(ADMIN, env.doc(id=did, qty="9"))
    with pytest.raises(ConflictError, match="borradores"):
        env.svc.delete_draft(ADMIN, did)


def test_validaciones_de_borrador(env):
    with pytest.raises(ValidationError, match="cliente"):
        env.svc.save_draft(ADMIN, SalesDocument(customer_id=0))
    with pytest.raises(ValidationError, match="no existe"):
        env.svc.save_draft(ADMIN, env.doc(customer=999))
    with pytest.raises(ConflictError, match="rectificativas"):
        env.svc.save_draft(ADMIN, env.doc(doc_type="rectificativa"))


def test_cliente_de_baja_no_puede_facturarse(env):
    PartiesService(env.uow, "customer").set_active(ADMIN, env.cust, False)
    with pytest.raises(ConflictError, match="baja"):
        new_invoice(env)


# ---------------- emisión y numeración ----------------
def test_numeracion_correlativa_por_serie_y_stock(env):
    f1, f2 = new_invoice(env), new_invoice(env, qty="3")
    pr = env.svc.save_draft(ADMIN, env.doc(doc_type="presupuesto"))
    a = env.svc.issue(ADMIN, f1)
    b = env.svc.issue(ADMIN, f2)
    q = env.svc.issue(ADMIN, pr)
    assert (a.full_number, b.full_number, q.full_number) == \
        ("F-2026-0001", "F-2026-0002", "PR-2026-0001")      # series independientes
    assert env.stock() == D("95")                            # 100 - 2 - 3 (presupuesto no mueve)
    assert a.status == "emitido" and a.issue_date == date(2026, 3, 10)
    assert a.due_date == date(2026, 4, 9)                    # +30 días de plazo del cliente
    movs = [m for m in env.uow.stock.movements if m.ref_type == "venta"]
    assert [(m.movement_type, m.quantity) for m in movs] == \
        [("salida", D("-2.000")), ("salida", D("-3.000"))]


def test_la_numeracion_se_reinicia_cada_ano(env):
    env.today[0] = date(2026, 1, 5)
    a = env.svc.issue(ADMIN, new_invoice(env), date(2025, 12, 31))
    b = env.svc.issue(ADMIN, new_invoice(env))
    assert (a.full_number, b.full_number) == ("F-2025-0001", "F-2026-0001")


def test_fallo_de_stock_no_consume_numero_ni_cambia_nada(env):
    """Atomicidad: sin stock suficiente la emisión falla y el contador NO avanza."""
    ok1 = env.svc.issue(ADMIN, new_invoice(env))
    big = new_invoice(env, qty="1000")
    with pytest.raises(ConflictError, match="Stock insuficiente"):
        env.svc.issue(ADMIN, big)
    d = env.svc.get(ADMIN, big)
    assert (d.status, d.number, d.full_number) == ("borrador", None, None)
    assert env.stock() == D("98")
    ok2 = env.svc.issue(ADMIN, new_invoice(env))
    assert (ok1.full_number, ok2.full_number) == ("F-2026-0001", "F-2026-0002")  # sin hueco


def test_orden_cronologico_de_las_facturas(env):
    env.svc.issue(ADMIN, new_invoice(env), date(2026, 3, 10))
    late = new_invoice(env)
    with pytest.raises(ConflictError, match="cronológico"):
        env.svc.issue(ADMIN, late, date(2026, 3, 9))
    ok = env.svc.issue(ADMIN, late, date(2026, 3, 10))        # misma fecha: permitido
    assert ok.full_number == "F-2026-0002"                    # y no se perdió el número


def test_fecha_futura_rechazada(env):
    with pytest.raises(ValidationError, match="futura"):
        env.svc.issue(ADMIN, new_invoice(env), date(2026, 3, 11))


def test_factura_grande_exige_nif_del_cliente(env):
    big = new_invoice(env, customer=env.cust_notax, qty="50", price="10")     # 605 €
    with pytest.raises(ValidationError, match="NIF, dirección, código postal, población"):
        env.svc.issue(ADMIN, big)
    small = new_invoice(env, customer=env.cust_notax, qty="1", price="10")    # 12,10 €
    assert env.svc.issue(ADMIN, small).status == "emitido"


def test_servicios_y_lineas_libres_no_mueven_stock(env):
    d = SalesDocument(doc_type="factura", customer_id=env.cust, lines=[
        DocLine("Tapizado sofá", D("3"), D("30"), vat_rate=D("21"), product_id=env.mo),
        DocLine("Desplazamiento", D("1"), D("20"), vat_rate=D("21"))])
    out = env.svc.issue(ADMIN, env.svc.save_draft(ADMIN, d))
    assert out.total == D("133.10") and env.stock() == D("100")


def test_no_se_emite_dos_veces_ni_sin_lineas(env):
    did = new_invoice(env)
    env.svc.issue(ADMIN, did)
    with pytest.raises(ConflictError, match="borrador"):
        env.svc.issue(ADMIN, did)
    empty = env.svc.save_draft(ADMIN, SalesDocument(doc_type="factura", customer_id=env.cust))
    with pytest.raises(ValidationError, match="líneas"):
        env.svc.issue(ADMIN, empty)


# ---------------- flujo presupuesto → pedido → factura ----------------
def test_flujo_completo(env):
    q = env.svc.issue(ADMIN, env.svc.save_draft(ADMIN, env.doc(doc_type="presupuesto")))
    env.svc.accept_quote(ADMIN, q.id)
    order_id = env.svc.convert(ADMIN, q.id)
    order = env.svc.get(ADMIN, order_id)
    assert (order.doc_type, order.status, order.parent_id, order.total) == \
        ("pedido", "borrador", q.id, D("24.20"))
    with pytest.raises(ConflictError, match="ya tiene"):
        env.svc.convert(ADMIN, q.id)
    env.svc.issue(ADMIN, order_id)
    inv_id = env.svc.convert(ADMIN, order_id)
    inv = env.svc.issue(ADMIN, inv_id)
    assert inv.full_number == "F-2026-0001" and inv.parent_id == order_id
    assert env.svc.get(ADMIN, order_id).status == "facturado"
    assert env.svc.get(ADMIN, q.id).status == "aceptado"
    assert env.stock() == D("98")


def test_conversiones_invalidas(env):
    draft = env.svc.save_draft(ADMIN, env.doc(doc_type="presupuesto"))
    with pytest.raises(ConflictError, match="Solo se puede convertir"):
        env.svc.convert(ADMIN, draft)                       # presupuesto en borrador
    inv = env.svc.issue(ADMIN, new_invoice(env))
    with pytest.raises(ConflictError):
        env.svc.convert(ADMIN, inv.id)                      # una factura no se convierte


def test_anular_presupuesto_y_pedido(env):
    q = env.svc.issue(ADMIN, env.svc.save_draft(ADMIN, env.doc(doc_type="presupuesto")))
    o = env.svc.convert(ADMIN, q.id)
    with pytest.raises(ConflictError, match="derivados"):
        env.svc.cancel(ADMIN, q.id)
    env.svc.delete_draft(ADMIN, o)
    env.svc.cancel(ADMIN, q.id)
    assert env.svc.get(ADMIN, q.id).status == "anulado"
    with pytest.raises(ConflictError):
        env.svc.cancel(ADMIN, q.id)
    inv = env.svc.issue(ADMIN, new_invoice(env))
    with pytest.raises(ConflictError, match="rectificativa"):
        env.svc.cancel(ADMIN, inv.id)


# ---------------- rectificativas ----------------
def test_rectificativa_anula_la_factura_y_devuelve_stock(env):
    inv = env.svc.issue(ADMIN, new_invoice(env, qty="4"))
    assert env.stock() == D("96")
    rid = env.svc.rectify(ADMIN, inv.id, "Error en el cliente")
    r = env.svc.get(ADMIN, rid)
    assert (r.doc_type, r.status, r.full_number, r.parent_id, r.total) == \
        ("rectificativa", "emitido", "R-2026-0001", inv.id, inv.total)
    assert "F-2026-0001" in r.notes and "Error en el cliente" in r.notes
    assert env.svc.get(ADMIN, inv.id).status == "anulado"
    assert env.stock() == D("100")


def test_rectificativa_restricciones(env):
    inv = env.svc.issue(ADMIN, new_invoice(env))
    with pytest.raises(ValidationError, match="motivo"):
        env.svc.rectify(ADMIN, inv.id, "  ")
    env.svc.rectify(ADMIN, inv.id, "x")
    with pytest.raises(ConflictError):
        env.svc.rectify(ADMIN, inv.id, "otra vez")
    draft = new_invoice(env)
    with pytest.raises(ConflictError, match="emitida"):
        env.svc.rectify(ADMIN, draft, "x")


def test_rectificar_con_producto_dado_de_baja(env):
    inv = env.svc.issue(ADMIN, new_invoice(env))
    CatalogService(env.uow).set_active(ADMIN, env.tela, False)
    env.svc.rectify(ADMIN, inv.id, "devolución")
    assert env.stock() == D("100")


# ---------------- permisos ----------------
def test_permisos(env):
    did = new_invoice(env)
    assert env.svc.get(CONTA, did) and env.svc.search(VEND)          # consultan
    with pytest.raises(PermissionDenied):
        env.svc.issue(CONTA, did)                                     # contabilidad no emite
    inv = env.svc.issue(VEND, did)                                    # vendedor sí
    with pytest.raises(PermissionDenied):
        env.svc.rectify(VEND, inv.id, "x")                            # vendedor no rectifica
    env.svc.rectify(CONTA, inv.id, "x")                               # contabilidad sí
    almacen = User(3, "al", "Al", permissions.ALMACEN)
    with pytest.raises(PermissionDenied):
        env.svc.search(almacen)
