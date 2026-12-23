"""INV-01 a INV-03. Cantidades resueltas a mano."""
from dataclasses import replace
from decimal import Decimal as D

import pytest

from tapiceria.core import permissions
from tapiceria.core.errors import ConflictError, PermissionDenied, ReservedStockError, ValidationError
from tapiceria.core.models import User
from tapiceria.domain.estimates import Component, Estimate, Fabric, FoamKg, PerPiece, Piece
from tapiceria.domain.product import Product
from tapiceria.domain.rolls import Cut, Lot, cut_lot, pick_lots
from tapiceria.domain.sales import DocLine, SalesDocument
from tapiceria.services.catalog import CatalogService
from tapiceria.services.work_orders import WorkOrdersService

from .test_sales import ADMIN, VEND, env  # noqa: F401

STORE = User(5, "a", "Almacén", permissions.ALMACEN)
ROLL = Lot(1, D(140), D(10), D(10), id=1)


@pytest.fixture
def e(env):  # noqa: F811
    """Tela por rollos con 100 m que ya había, en un primer rollo."""
    env.uow.users.rows[5] = STORE
    env.cat, env.work = CatalogService(env.uow), WorkOrdersService(env.uow)
    env.cat.update(ADMIN, replace(env.cat.get(ADMIN, env.tela), by_roll=True, usable_width_cm=D(140)))
    env.foam = env.cat.create(ADMIN, Product("E30", "Espuma", unit="kg"))

    def check():
        """INV-01: la suma de rollos y retales es la existencia, y los movimientos también."""
        lots = sum((x.quantity for x in env.uow.rolls.rows.values()), D(0))
        moves = sum((m.quantity for m in env.uow.stock.movements if m.product_id == env.tela), D(0))
        assert lots == env.stock() == moves
        return lots
    env.check = check
    return env


def job(e, metres="3"):
    """Pedido emitido de un trabajo que gasta esos metros de tela y 2 kg de espuma."""
    parts = (Component("Tela", D(10), PerPiece(D(metres)), e.tela),
             Component("Espuma", D(9), PerPiece(D(2)), e.foam), Component("Hilo", D(1), PerPiece()))
    did = e.svc.save_draft(ADMIN, SalesDocument("pedido", e.cust, [
        DocLine(estimate=Estimate("Tapizar butaca", 1, D(80), components=parts))]))
    return e.svc.issue(ADMIN, did).id


def held(e):
    return {(r.product_id, r.on_invoice): r.quantity for r in e.inv.reservations(STORE)}


# ---------------- cálculo ----------------
def test_corte_con_retal_estrecho():
    # 2 m de 140 cm. Se guarda un retal de 70 cm × 1 m, que es media tela durante 1 m: 0,5 m
    r = cut_lot(ROLL, Cut(D(2), D(70), D(1), D("0.2")))
    assert (r.used, r.waste, r.remnant.quantity) == (D("1.300"), D("0.200"), D("0.500"))
    assert (r.remnant.kind, r.remnant.width_cm, r.remnant.length_m) == ("retal", D("70.0"), D("1.000"))
    # Cortar 0,4 m de ese retal gasta 0,2 m de existencias
    small = replace(r.remnant, id=2)
    assert cut_lot(small, Cut(D("0.4"))).used == D("0.200")
    assert small.after(D("-0.2")).length_m == D("0.600")


@pytest.mark.parametrize("cut, message", [
    (Cut(D(11)), "solo quedan 10 m"), (Cut(D(0)), "mayor que cero"),
    (Cut(D(1), D(150), D(1)), "más grande que el trozo"), (Cut(D(1), D(50), D(2)), "más grande que el trozo"),
    (Cut(D(1), D(140), D(1), D("0.1")), "suman más"), (Cut(D(1), waste=D(2)), "suman más"),
    (Cut(D(1), D(50)), "Largo del retal")])
def test_cortes_imposibles(cut, message):
    with pytest.raises((ValidationError, ConflictError), match=message):
        cut_lot(ROLL, cut)


def test_de_que_rollo_sale():
    lots = [replace(ROLL, id=1), replace(ROLL, id=2, quantity=D(4)), replace(ROLL, id=3, quantity=D(1), kind="retal")]
    pick = lambda q: [(x.id, n) for x, n in pick_lots(lots, D(q), "Tela")]  # noqa: E731
    assert pick("3") == [(2, D(3))]                              # el más pequeño que lo cubre
    assert pick("14.5") == [(1, D(10)), (2, D(4)), (3, D("0.5"))]
    with pytest.raises(ConflictError, match="quedan 15 m entre todos los rollos y se piden 16 m"):
        pick("16")


# ---------------- INV-01 ----------------
def test_lo_que_habia_pasa_a_un_rollo_y_las_entradas_crean_otros(e):
    assert e.check() == D(100)
    e.inv.register_entry(STORE, e.tela, "30", lot=Lot(width_cm=D(138), supplier_lot=" A-7 ", location="Estante 2"))
    e.inv.register_entry(STORE, e.tela, "5")
    assert e.check() == D(135)
    lots = e.inv.lots(STORE)
    assert [(x.code, x.length_m, x.width_cm, x.supplier_lot, x.location) for x in lots] == [
        ("R0001", D(100), D("140.0"), "", ""), ("R0002", D(30), D("138.0"), "A-7", "Estante 2"),
        ("R0003", D(5), D("140.0"), "", "")]


def test_facturar_y_devolver_tela_mantiene_la_suma(e):
    did = e.svc.save_draft(ADMIN, e.doc(qty="60"))
    e.svc.issue(ADMIN, did)
    assert e.check() == D(40)
    e.svc.rectify(ADMIN, did, "Devuelve")
    assert e.check() == D(100) and len(e.inv.lots(STORE)) == 2


def test_dividir_recontar_y_editar(e):
    part = e.inv.split(STORE, 1, "40", "Altillo")
    assert (part.code, e.inv.lots(STORE)[0].quantity, e.check()) == ("R0002", D(60), D(100))
    with pytest.raises(ConflictError, match="debe llevar menos"):
        e.inv.split(STORE, 1, "60")
    assert e.inv.count_lot(STORE, 2, "38.5", "Recuento") == D("98.5") == e.check()
    with pytest.raises(ConflictError, match="Recuente cada uno"):
        e.inv.adjust_to_count(STORE, e.tela, "50", "Recuento")
    e.inv.edit_lot(STORE, 2, "B-1", "Sótano", D(139), "retal")
    x = e.uow.rolls.get(2)
    assert (x.code, x.supplier_lot, x.location, x.width_cm) == ("T0002", "B-1", "Sótano", D("139.0"))
    e.inv.count_lot(STORE, 1, "0", "Se acabó")
    assert [x.id for x in e.inv.lots(STORE)] == [2] and len(e.inv.lots(STORE, include_empty=True)) == 2


def test_activar_y_quitar_los_rollos(e):
    p = e.cat.get(ADMIN, e.tela)
    with pytest.raises(ConflictError, match="a cero"):
        e.cat.update(ADMIN, replace(p, by_roll=False))
    for bad in (dict(unit="ud"), dict(usable_width_cm=None)):
        with pytest.raises(ValidationError, match="por rollos"):
            e.cat.update(ADMIN, replace(p, **bad))


# ---------------- INV-02 ----------------
def test_cortar_guarda_el_retal_y_apunta_la_merma(e):
    r = e.inv.cut(STORE, 1, Cut(D(2), D(70), D(1), D("0.2"), "Cajón"))
    assert e.check() == D("98.5")
    lots = e.inv.lots(STORE)
    assert [(x.code, x.quantity, x.length_m, x.location) for x in lots] == [
        ("R0001", D("98.000"), D("98.000"), ""), ("T0002", D("0.500"), D("1.000"), "Cajón")]
    assert r.remnant.code == "T0002"
    assert [(m.quantity, m.reason) for m in e.uow.stock.movements[-2:]] == [
        (D("-1.300"), "Corte"), (D("-0.200"), "Merma. Corte")]
    e.inv.cut(STORE, 2, Cut(D(1)))                                 # gastar el retal entero no deja restos
    assert e.check() == D("98.000") and len(e.inv.lots(STORE)) == 1


# ---------------- INV-03 ----------------
def test_el_pedido_reserva_y_no_aparece_como_disponible(e):
    did = job(e)
    p = e.cat.get(ADMIN, e.tela)
    assert (p.stock, p.reserved, p.available) == (D(100), D(3), D(97))
    foam = next(r for r in e.inv.reservations(STORE) if r.product_id == e.foam)
    assert foam.missing == D(2)                                    # no hay espuma: falta comprarla
    assert "E30" in [x.reference for x in e.inv.low_stock_alerts(STORE)]
    e.svc.cancel(ADMIN, did)
    assert not held(e) and e.cat.get(ADMIN, e.tela).available == D(100)


def test_no_se_gasta_lo_reservado_sin_confirmar(e):
    job(e, "90")
    for action in (lambda **k: e.inv.register_exit(STORE, e.tela, "11", **k),
                   lambda **k: e.inv.cut(STORE, 1, Cut(D(11)), **k)):
        with pytest.raises(ReservedStockError, match="reservada para PD-2026-0001. Libres quedan 10 m"):
            action()
    e.work.use_material(STORE, 1, e.tela, lot_id=1, cut=Cut(D(50)))   # para su propio pedido, sí
    assert held(e)[(e.tela, False)] == D(40)
    e.inv.register_exit(STORE, e.tela, "11", use_reserved=True)
    assert e.check() == D(39)


def test_corte_para_un_pedido_gasta_su_reserva_y_la_factura_no_repite_la_salida(e):
    did = job(e)
    e.work.use_material(STORE, 1, e.tela, lot_id=1, cut=Cut(D("3.2"), waste=D("0.2")))
    assert (e.tela, False) not in held(e) and e.check() == D("96.8")
    e.svc.issue(ADMIN, e.svc.convert(ADMIN, did))
    assert e.check() == D("96.8") and not held(e)


def test_tela_vendida_por_metros_sale_al_facturar(e):
    did = e.svc.save_draft(ADMIN, e.doc("pedido", qty="4"))
    e.svc.issue(ADMIN, did)
    assert held(e) == {(e.tela, True): D(4)}
    assert not e.uow.work.rows                                     # sin trabajo de taller no hay orden
    e.svc.issue_advance(ADMIN, did, 60)
    assert held(e)
    e.svc.issue(ADMIN, e.svc.convert(ADMIN, did))
    assert not held(e) and e.check() == D(96)


def test_no_se_reserva_lo_presupuestado_en_otra_unidad(e):
    parts = (Component("Espuma", D(1), Fabric((Piece(D(50), D(50)),), D(140)), e.foam),
             Component("Tela", D(1), FoamKg(D(50), D(50), D(8), D(30)), e.tela))
    did = e.svc.save_draft(ADMIN, SalesDocument("pedido", e.cust, [
        DocLine(estimate=Estimate("Silla", 1, D(10), components=parts))]))
    e.svc.issue(ADMIN, did)
    assert not held(e)


def test_permisos(e):
    assert e.inv.lots(VEND)
    for action in (lambda: e.inv.cut(VEND, 1, Cut(D(1))), lambda: e.inv.split(VEND, 1, 1),
                   lambda: e.inv.count_lot(VEND, 1, 1, "x"), lambda: e.inv.edit_lot(VEND, 1, "", "", D(1), "rollo")):
        with pytest.raises(PermissionDenied):
            action()
