from datetime import date
from decimal import Decimal as D

import pytest

from tapiceria.core import permissions
from tapiceria.core.errors import (ConflictError, NotFoundError, PermissionDenied,
                                   ValidationError)
from tapiceria.core.models import User
from tapiceria.domain.party import Party
from tapiceria.domain.product import Product
from tapiceria.domain.purchases import PurchaseLine, PurchaseOrder, received_value
from tapiceria.services.catalog import CatalogService
from tapiceria.services.parties import PartiesService
from tapiceria.services.purchases import PurchasesService
from tests.fakes import FakeUow

ADMIN = User(1, "admin", "Admin", permissions.ADMIN)
ALM = User(3, "al", "Almacén", permissions.ALMACEN)
VEND = User(2, "v", "Vendedor", permissions.VENDEDOR)
CONTA = User(4, "c", "Conta", permissions.CONTABILIDAD)


class Env:
    pass


@pytest.fixture
def env():
    e = Env()
    e.uow = FakeUow()
    for u in (ADMIN, ALM, VEND, CONTA):
        e.uow.users.rows[u.id] = u
    e.today = [date(2026, 3, 10)]
    e.svc = PurchasesService(e.uow, today=lambda: e.today[0])
    e.sup = PartiesService(e.uow, "supplier").create(
        ADMIN, Party(name="Telas SA", tax_id="12345678Z", payment_terms_days=30))
    cat = CatalogService(e.uow)
    e.tela = cat.create(ADMIN, Product(reference="T1", name="Tela", unit="m", sale_price=D("10")))
    e.espuma = cat.create(ADMIN, Product(reference="E1", name="Espuma", unit="m2",
                                         sale_price=D("20")))
    e.mo = cat.create(ADMIN, Product(reference="MO", name="Mano de obra", kind="servicio",
                                     unit="h", sale_price=D("30")))
    e.stock = lambda pid=e.tela: e.uow.products.rows[pid].stock

    def order(lines=None, **kw):
        lines = lines or [PurchaseLine(e.tela, D("100"), D("4.00"), D("21")),
                          PurchaseLine(e.espuma, D("20"), D("9.50"), D("21"))]
        return PurchaseOrder(supplier_id=e.sup, lines=lines, **kw)
    e.order = order
    e.sent = lambda **kw: e.svc.send(ADMIN, e.svc.save_draft(ADMIN, order(**kw)))
    return e


def line_ids(e, oid):
    return {ln.product_id: ln.id for ln in e.svc.get(ADMIN, oid).lines}


# ---------------- borradores y envío ----------------
def test_borrador_calcula_totales(env):
    oid = env.svc.save_draft(ADMIN, env.order())
    o = env.svc.get(ADMIN, oid)
    # 100 x 4,00 = 400,00 + 20 x 9,50 = 190,00 -> base 590,00, IVA 123,90
    assert (o.status, o.number, o.subtotal, o.vat_total, o.total, o.order_date) == \
        ("borrador", None, D("590.00"), D("123.90"), D("713.90"), date(2026, 3, 10))
    assert o.supplier_name == "Telas SA"


def test_editar_y_eliminar_borrador(env):
    oid = env.svc.save_draft(ADMIN, env.order())
    env.svc.save_draft(ADMIN, env.order(id=oid, lines=[PurchaseLine(env.tela, D("1"), D("2"))]))
    assert env.svc.get(ADMIN, oid).subtotal == D("2.00")
    env.svc.delete_draft(ADMIN, oid)
    with pytest.raises(NotFoundError):
        env.svc.get(ADMIN, oid)


@pytest.mark.parametrize("line,msg", [
    (PurchaseLine(0, D("1"), D("1")), "producto"),
    (PurchaseLine(1, D("0"), D("1")), "mayor que cero"),
    (PurchaseLine(1, D("1"), D("-1")), "negativo"),
    (PurchaseLine(1, D("1"), D("1"), D("7")), "IVA"),
])
def test_validacion_de_lineas(env, line, msg):
    with pytest.raises(ValidationError, match=msg):
        env.svc.save_draft(ADMIN, env.order(lines=[line]))


def test_no_se_compran_servicios_ni_productos_de_baja(env):
    with pytest.raises(ValidationError, match="servicio"):
        env.svc.save_draft(ADMIN, env.order(lines=[PurchaseLine(env.mo, D("1"), D("1"))]))
    CatalogService(env.uow).set_active(ADMIN, env.tela, False)
    with pytest.raises(ConflictError, match="baja"):
        env.svc.save_draft(ADMIN, env.order())


def test_proveedor_inexistente_o_de_baja(env):
    with pytest.raises(ValidationError, match="proveedor"):
        env.svc.save_draft(ADMIN, PurchaseOrder(supplier_id=0))
    PartiesService(env.uow, "supplier").set_active(ADMIN, env.sup, False)
    with pytest.raises(ConflictError, match="baja"):
        env.svc.save_draft(ADMIN, env.order())


def test_fecha_prevista_no_anterior_al_pedido(env):
    with pytest.raises(ValidationError, match="prevista"):
        env.svc.save_draft(ADMIN, env.order(order_date=date(2026, 3, 10),
                                            expected_date=date(2026, 3, 1)))


def test_envio_asigna_numero_correlativo(env):
    a, b = env.sent(), env.sent()
    assert (a.number, b.number, a.status) == ("OC-2026-0001", "OC-2026-0002", "enviado")
    with pytest.raises(ConflictError, match="borrador"):
        env.svc.send(ADMIN, a.id)
    with pytest.raises(ConflictError, match="borrador"):
        env.svc.save_draft(ADMIN, env.order(id=a.id))
    empty = env.svc.save_draft(ADMIN, PurchaseOrder(supplier_id=env.sup))
    with pytest.raises(ValidationError, match="líneas"):
        env.svc.send(ADMIN, empty)


# ---------------- recepción ----------------
def test_recepcion_parcial_y_completa(env):
    o = env.sent()
    ids = line_ids(env, o.id)
    r1 = env.svc.receive(ALM, o.id, {ids[env.tela]: "60"}, "Albarán 123")
    got = env.svc.get(ADMIN, o.id)
    assert got.status == "parcial" and env.stock() == D("60")
    assert got.received_total == D("290.40")          # 60 x 4,00 = 240 + 21 % IVA
    assert got.due_date == date(2026, 4, 9)           # +30 días de plazo del proveedor
    env.svc.receive(ALM, o.id, {ids[env.tela]: "40", ids[env.espuma]: "20"})
    got = env.svc.get(ADMIN, o.id)
    assert got.status == "recibido" and got.received_total == got.total == D("713.90")
    assert env.stock() == D("100") and env.stock(env.espuma) == D("20")
    assert [m.ref_type for m in env.uow.stock.movements] == ["recepcion"] * 3
    assert all(m.unit_cost is not None for m in env.uow.stock.movements)
    recs = env.svc.receipts(ADMIN, o.id)
    assert [len(r.lines) for r in recs] == [1, 2] and recs[0].notes == "Albarán 123"
    assert r1 == recs[0].id


def test_la_recepcion_actualiza_el_ultimo_coste(env):
    o = env.sent()
    env.svc.receive(ALM, o.id, {line_ids(env, o.id)[env.tela]: "10"})
    assert env.uow.products.rows[env.tela].cost_price == D("4.00")


def test_no_se_puede_recibir_mas_de_lo_pendiente(env):
    o = env.sent()
    tid = line_ids(env, o.id)[env.tela]
    with pytest.raises(ConflictError, match="supera lo pendiente"):
        env.svc.receive(ALM, o.id, {tid: "100.001"})
    env.svc.receive(ALM, o.id, {tid: "100"})
    with pytest.raises(ConflictError, match="supera lo pendiente"):
        env.svc.receive(ALM, o.id, {tid: "1"})
    assert env.stock() == D("100")


def test_validaciones_de_recepcion(env):
    o = env.sent()
    ids = line_ids(env, o.id)
    with pytest.raises(ValidationError, match="al menos una"):
        env.svc.receive(ALM, o.id, {ids[env.tela]: "0"})
    with pytest.raises(ValidationError, match="negativa"):
        env.svc.receive(ALM, o.id, {ids[env.tela]: "-1"})
    with pytest.raises(ValidationError, match="no pertenece"):
        env.svc.receive(ALM, o.id, {9999: "1"})
    draft = env.svc.save_draft(ADMIN, env.order())
    with pytest.raises(ConflictError, match="enviados"):
        env.svc.receive(ALM, draft, {1: "1"})


def test_recepcion_atomica_si_falla_una_linea(env):
    """Si una línea no puede recibirse, no queda recepción, ni stock, ni cantidades."""
    o = env.sent()
    ids = line_ids(env, o.id)
    CatalogService(env.uow).update(ADMIN, Product(
        id=env.espuma, reference="E1", name="Espuma", kind="servicio", unit="m2",
        sale_price=D("20")))            # la espuma pasa a ser servicio: apply_movement la rechaza
    with pytest.raises(ConflictError, match="servicio"):
        env.svc.receive(ALM, o.id, {ids[env.tela]: "50", ids[env.espuma]: "5"})
    got = env.svc.get(ADMIN, o.id)
    assert got.status == "enviado" and got.received_total == 0
    assert all(ln.received_qty == 0 for ln in got.lines)
    assert env.stock() == 0 and env.svc.receipts(ADMIN, o.id) == []


def test_recibir_producto_dado_de_baja_esta_permitido(env):
    o = env.sent()
    CatalogService(env.uow).set_active(ADMIN, env.tela, False)
    env.svc.receive(ALM, o.id, {line_ids(env, o.id)[env.tela]: "5"})
    assert env.stock() == D("5")


def test_importe_recibido_se_recalcula_sin_acumular_redondeos():
    lines = [PurchaseLine(1, D("3"), D("0.05"), D("10"), id=1)]
    assert received_value(lines, {1: D("1")}) == D("0.06")   # base 0,05 + IVA 0,01 (0,005 -> 0,01)
    assert received_value(lines, {1: D("3")}) == D("0.17")   # base 0,15 + IVA 0,02 (0,015 -> 0,02)


# ---------------- cierre, cancelación y factura de proveedor ----------------
def test_cerrar_pedido_parcial(env):
    o = env.sent()
    with pytest.raises(ConflictError, match="parcialmente"):
        env.svc.close_partial(ALM, o.id)
    env.svc.receive(ALM, o.id, {line_ids(env, o.id)[env.tela]: "10"})
    env.svc.close_partial(ALM, o.id)
    got = env.svc.get(ADMIN, o.id)
    assert got.status == "recibido" and got.received_total == D("48.40")   # solo lo recibido
    with pytest.raises(ConflictError):
        env.svc.receive(ALM, o.id, {line_ids(env, o.id)[env.tela]: "1"})


def test_cancelar_solo_pedidos_enviados_sin_recepciones(env):
    o = env.sent()
    env.svc.cancel(ALM, o.id)
    assert env.svc.get(ADMIN, o.id).status == "cancelado"
    o2 = env.sent()
    env.svc.receive(ALM, o2.id, {line_ids(env, o2.id)[env.tela]: "1"})
    with pytest.raises(ConflictError, match="enviado sin recepciones"):
        env.svc.cancel(ALM, o2.id)
    draft = env.svc.save_draft(ADMIN, env.order())
    with pytest.raises(ConflictError):
        env.svc.cancel(ALM, draft)


def test_factura_de_proveedor(env):
    o = env.sent()
    with pytest.raises(ConflictError, match="mercancía recibida"):
        env.svc.set_supplier_invoice(ALM, o.id, "FP-77")
    env.svc.receive(ALM, o.id, {line_ids(env, o.id)[env.tela]: "10"})
    env.svc.set_supplier_invoice(ALM, o.id, " FP-77 ", date(2026, 5, 1))
    got = env.svc.get(ADMIN, o.id)
    assert (got.supplier_invoice_ref, got.due_date) == ("FP-77", date(2026, 5, 1))
    with pytest.raises(ValidationError, match="40"):
        env.svc.set_supplier_invoice(ALM, o.id, "x" * 41)


# ---------------- permisos ----------------
def test_permisos(env):
    oid = env.svc.save_draft(ALM, env.order())               # almacén edita
    assert env.svc.get(CONTA, oid) and env.svc.search(CONTA)  # contabilidad consulta
    with pytest.raises(PermissionDenied):
        env.svc.send(CONTA, oid)
    with pytest.raises(PermissionDenied):
        env.svc.search(VEND)                                  # el vendedor no ve compras
    with pytest.raises(PermissionDenied):
        env.svc.save_draft(VEND, env.order())
