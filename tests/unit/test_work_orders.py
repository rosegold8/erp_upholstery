"""OT-01 a OT-04. Tiempos y cantidades resueltos a mano."""
from datetime import date, datetime, timedelta
from decimal import Decimal as D

import pytest

from tapiceria.core import permissions
from tapiceria.core.errors import ConflictError, NotFoundError, PermissionDenied, ReservedStockError, ValidationError
from tapiceria.core.models import User
from tapiceria.domain.estimates import Component, Estimate, PerPiece
from tapiceria.domain.furniture import Furniture
from tapiceria.domain.rolls import Cut
from tapiceria.domain.sales import DocLine, SalesDocument
from tapiceria.domain.work import ORDER, elapsed_minutes, hours, split_taken
from tapiceria.services.furniture import FurnitureService
from tapiceria.services.work_orders import WorkOrdersService

from .test_rolls import ADMIN, STORE, VEND, e as rolls_env, env, held, job  # noqa: F401
from .test_sales import CONTA

MATE = User(6, "b", "Compañero", permissions.ALMACEN)


@pytest.fixture
def e(rolls_env):  # noqa: F811
    x = rolls_env
    x.uow.users.rows[6] = MATE
    x.now = [datetime(2026, 3, 10, 9, 0)]
    x.work = WorkOrdersService(x.uow, now=lambda: x.now[0])
    x.wait = lambda **kw: x.now.__setitem__(0, x.now[0] + timedelta(**kw))
    x.order = lambda i=1: x.uow.work.get(i)
    return x


def advance(e, until, order_id=1):
    """Termina fases hasta llegar a `until`."""
    while e.order(order_id).stage != until:
        e.work.finish_stage(STORE, order_id, e.order(order_id).stage)


# ---------------- cálculo ----------------
def test_minutos_y_reparto():
    start = datetime(2026, 3, 10, 9, 0)
    minutes = lambda **kw: elapsed_minutes(start, start + timedelta(**kw))  # noqa: E731
    assert [minutes(seconds=5), minutes(seconds=89), minutes(seconds=90), minutes(hours=2, minutes=5)] == [1, 1, 2, 125]
    assert hours(125) == "2 h 05 min"
    assert split_taken(D(5), D(3), D(4)) == (D(3), D(2))
    assert split_taken(D(9), D(3), D(4)) == (D(3), D(4))


# ---------------- OT-01 ----------------
def test_emitir_el_pedido_crea_una_orden_por_trabajo(e):
    fid = FurnitureService(e.uow).save(ADMIN, Furniture(e.cust, "Butaca azul"))
    did = e.svc.save_draft(ADMIN, SalesDocument("pedido", e.cust, [
        DocLine(estimate=Estimate("Tapizar butaca", 1, D(80), components=())),
        DocLine("Reparar pata", D(1), D(20), furniture_id=fid), DocLine("Transporte", D(1), D(15))]))
    assert not e.uow.work.rows                                     # en borrador, todavía no
    e.svc.issue(ADMIN, did)
    assert [(w.code, w.description, w.furniture_name, w.stage) for w in e.work.search(VEND)] == [
        ("OT0001", "Tapizar butaca", "", "recepcion"), ("OT0002", "Reparar pata", "Butaca azul", "recepcion")]


def test_recorrido_de_fases_con_una_omitida(e):
    job(e)
    e.work.finish_stage(STORE, 1, "recepcion")
    e.work.finish_stage(STORE, 1, "desmontaje")
    with pytest.raises(ValidationError, match="por qué se omite"):
        e.work.finish_stage(STORE, 1, "estructura", "  ")
    w = e.work.finish_stage(STORE, 1, "estructura", "La madera está bien")
    assert w.stage == "espumado" and w.marks["estructura"].skipped and w.marks["estructura"].reason == "La madera está bien"
    with pytest.raises(ConflictError, match="está en la fase «Espumado»"):
        e.work.finish_stage(STORE, 1, "estructura")                # pantalla sin actualizar
    advance(e, "entrega")
    with pytest.raises(ConflictError, match="no se puede omitir"):
        e.work.finish_stage(STORE, 1, "entrega", "x")
    w = e.work.finish_stage(STORE, 1, "entrega")
    assert (w.status, w.delivered_on, w.stage) == ("entregada", date(2026, 3, 10), None)
    with pytest.raises(ConflictError, match="ya está entregada"):
        e.work.start_timer(STORE, 1, "tapizado")
    w = e.work.reopen_stage(STORE, 1)
    assert (w.status, w.delivered_on, w.stage) == ("abierta", None, "entrega")


def test_no_se_vuelve_atras_desde_la_primera(e):
    job(e)
    with pytest.raises(ConflictError, match="primera fase"):
        e.work.reopen_stage(STORE, 1)
    with pytest.raises(NotFoundError):
        e.work.detail(STORE, 9)


# ---------------- OT-02 ----------------
def test_contador_por_fase(e):
    job(e)
    e.work.start_timer(STORE, 1, "desmontaje")
    with pytest.raises(ConflictError, match="ya está en marcha"):
        e.work.start_timer(STORE, 1, "desmontaje")
    e.work.start_timer(MATE, 1, "desmontaje")                      # cada persona, el suyo
    e.wait(minutes=90)
    stopped = e.work.start_timer(STORE, 1, "tapizado")             # cambiar de fase detiene el anterior
    assert (stopped.stage, stopped.minutes) == ("desmontaje", 90)
    e.wait(minutes=30)
    assert e.work.stop_timer(STORE).minutes == 30
    with pytest.raises(ConflictError, match="ningún contador"):
        e.work.stop_timer(STORE)
    w = e.order()
    assert w.minutes == 120 and w.running                          # el del compañero sigue
    assert e.work.running(MATE)[0].stage == "desmontaje" and e.work.running(STORE) is None


def test_terminar_la_fase_o_anular_detiene_los_contadores(e):
    did = job(e)
    e.work.start_timer(MATE, 1, "recepcion")
    e.wait(minutes=10)
    e.work.finish_stage(STORE, 1, "recepcion")
    assert e.order().minutes == 10 and not e.order().running
    e.svc = type(e.svc)(e.uow, today=e.svc._today, now=lambda: e.now[0])
    e.work.start_timer(STORE, 1, "desmontaje")
    e.wait(minutes=5)
    e.svc.cancel(ADMIN, did)
    assert (e.order().status, e.order().minutes, e.order().running) == ("anulada", 15, False)
    with pytest.raises(ConflictError, match="ya está anulada"):
        e.work.reopen_stage(STORE, 1)


def test_corregir_a_mano_deja_constancia(e):
    job(e)
    e.work.start_timer(STORE, 1, "recepcion")
    with pytest.raises(ConflictError, match="Deténgalo"):
        e.work.correct_time(STORE, 1, 5, "Olvido")
    e.wait(hours=30)                                               # se olvidó de pararlo
    e.work.stop_timer(STORE)
    with pytest.raises(PermissionDenied, match="Solo puede corregir sus tiempos"):
        e.work.correct_time(MATE, 1, 60, "Olvido")
    with pytest.raises(ValidationError, match="motivo"):
        e.work.correct_time(STORE, 1, 60, "")
    e.work.correct_time(STORE, 1, 60, "Olvidé pararlo")
    e.work.add_time(STORE, 1, "tapizado", date(2026, 3, 9), 45, "Sin ordenador")
    times = {t.stage: (t.minutes, t.correction) for t in e.work.detail(STORE, 1).times}
    assert times == {"recepcion": (60, "Olvidé pararlo"), "tapizado": (45, "Sin ordenador")}
    assert e.order().minutes == 105
    for bad in (dict(minutes=0), dict(minutes=1441), dict(day=date(2026, 3, 12))):
        kw = {"day": date(2026, 3, 9), "minutes": 10, **bad}
        with pytest.raises(ValidationError):
            e.work.add_time(STORE, 1, "tapizado", kw["day"], kw["minutes"], "x")


def test_no_se_mide_una_fase_omitida(e):
    job(e)
    e.work.finish_stage(STORE, 1, "recepcion", "Ya está aquí")
    with pytest.raises(ConflictError, match="se omitió"):
        e.work.start_timer(STORE, 1, "recepcion")


# ---------------- OT-03 ----------------
def test_el_material_sale_una_sola_vez(e):
    did = job(e)                                                   # reserva 3 m de tela y 2 kg de espuma
    e.inv.register_entry(STORE, e.foam, "10")
    m = e.work.use_material(STORE, 1, e.tela, lot_id=1, cut=Cut(D("3.5"), D(70), D(1), D("0.2")))
    assert (m.quantity, m.waste) == (D("3.000"), D("0.200"))       # 3,5 menos el retal, que cuenta 0,5
    e.work.use_material(STORE, 1, e.foam, "2.5")
    assert e.check() == D(97) and e.uow.products.rows[e.foam].stock == D("7.5") and not held(e)
    e.svc.issue(ADMIN, e.svc.convert(ADMIN, did))
    assert e.check() == D(97) and e.uow.products.rows[e.foam].stock == D("7.5")
    e.work.use_material(STORE, 1, e.foam, "1")                     # tras facturar, un repaso
    assert e.uow.products.rows[e.foam].stock == D("6.5")


def sold_with_work(e, qty="4", metres="0"):
    """Pedido de 4 m de tela vendidos por metros para un mueble; con `metres`, también un trabajo que la gasta."""
    fid = FurnitureService(e.uow).save(ADMIN, Furniture(e.cust, "Butaca"))
    lines = [DocLine("Tela", D(qty), D(10), product_id=e.tela, furniture_id=fid)]
    if D(metres):
        lines.append(DocLine(estimate=Estimate("Tapizar", 1, D(80), components=(
            Component("Tela", D(10), PerPiece(D(metres)), e.tela),))))
    return e.svc.issue(ADMIN, e.svc.save_draft(ADMIN, SalesDocument("pedido", e.cust, lines))).id


@pytest.mark.parametrize("used, stock", [("2.5", D(96)), ("4", D(96)), ("5", D(95))])
def test_lo_gastado_de_una_linea_de_venta_no_vuelve_a_salir_al_facturar(e, used, stock):
    did = sold_with_work(e)
    e.work.use_material(STORE, 1, e.tela, lot_id=1, cut=Cut(D(used)))
    assert e.check() == D(100) - D(used)
    e.svc.issue_advance(ADMIN, did, 60)
    assert e.check() == D(100) - D(used)
    inv = e.svc.issue(ADMIN, e.svc.convert(ADMIN, did))
    assert e.check() == stock
    with pytest.raises(ConflictError, match="ya salió del almacén al facturar"):
        e.work.use_material(STORE, 1, e.tela, lot_id=1, cut=Cut(D(1)))
    with pytest.raises(ConflictError, match="rectifique la factura"):
        e.work.return_material(STORE, 1)
    e.svc.rectify(ADMIN, inv.id, "Devuelve")
    assert e.check() == stock + 4


def test_vender_y_gastar_la_misma_tela_en_un_pedido(e):
    did = sold_with_work(e, "4", "3")
    e.work.use_material(STORE, 2, e.tela, lot_id=1, cut=Cut(D(5)))    # gasta 2 m más de lo presupuestado
    assert held(e) == {(e.tela, True): D(4)}                       # lo vendido por metros sigue pendiente
    e.svc.issue(ADMIN, e.svc.convert(ADMIN, did))
    assert e.check() == D(91)                                      # 100 − 5 − 4


def test_devolver_al_almacen(e):
    did = job(e)
    e.work.use_material(STORE, 1, e.tela, lot_id=1, cut=Cut(D(4)))
    e.work.return_material(STORE, 1)
    assert e.check() == D(100) and held(e)[(e.tela, False)] == D(3)
    with pytest.raises(ConflictError, match="ya se devolvió"):
        e.work.return_material(STORE, 1)
    e.work.use_material(STORE, 1, e.tela, lot_id=1, cut=Cut(D(1)))
    e.svc.cancel(ADMIN, did)
    e.work.return_material(STORE, 2)                               # pedido anulado: vuelve, sin reservarse
    assert e.check() == D(100) and not held(e)
    with pytest.raises(ConflictError, match="ya está anulada"):
        e.work.use_material(STORE, 1, e.tela, lot_id=1, cut=Cut(D(1)))


def test_no_se_gasta_lo_de_otro_pedido_ni_un_rollo_de_otra_tela(e):
    job(e, "90")
    job(e, "5")
    with pytest.raises(ReservedStockError, match="PD-2026-0001. Libres quedan 10 m"):
        e.work.use_material(STORE, 2, e.tela, lot_id=1, cut=Cut(D(11)))
    e.work.use_material(STORE, 2, e.tela, lot_id=1, cut=Cut(D(11)), use_reserved=True)
    with pytest.raises(ValidationError, match="por rollos"):
        e.work.use_material(STORE, 1, e.tela, "3")
    with pytest.raises(ValidationError, match="otra tela"):
        e.uow.products.rows[e.foam].by_roll = True
        e.work.use_material(STORE, 1, e.foam, lot_id=1, cut=Cut(D(1)))


def test_si_falla_no_queda_nada_a_medias(e):
    job(e)
    with pytest.raises(ConflictError):
        e.work.use_material(STORE, 1, e.foam, "2")                 # no hay espuma
    with pytest.raises(ValidationError, match="retal"):
        e.work.use_material(STORE, 1, e.tela, lot_id=1, cut=Cut(D(1), D(140), D(1)))
    assert not e.uow.work.used and e.check() == D(100) and len(e.inv.lots(STORE)) == 1
    assert held(e)[(e.tela, False)] == D(3)


# ---------------- OT-04 ----------------
def test_tablero_por_fase_y_atrasadas(e):
    for _ in range(3):
        job(e, "1")
    advance(e, "tapizado", 2)
    e.work.update(VEND, 1, date(2026, 3, 9), "")
    e.work.update(VEND, 2, date(2026, 3, 10), " Hilo doble ")      # hoy todavía llega a tiempo
    board = e.work.board(VEND)
    assert tuple(board) == ORDER
    assert {s: [w.id for w in ws] for s, ws in board.items() if ws} == {"recepcion": [1, 3], "tapizado": [2]}
    assert [w.id for ws in e.work.board(VEND, late_only=True).values() for w in ws] == [1]
    assert e.order(2).notes == "Hilo doble"
    e.wait(days=1)
    assert [w.id for ws in e.work.board(VEND, late_only=True).values() for w in ws] == [1, 2]
    advance(e, "entrega", 2)
    e.work.finish_stage(STORE, 2, "entrega")                       # entregada: sale del tablero
    assert [w.id for ws in e.work.board(VEND, late_only=True).values() for w in ws] == [1]


def test_permisos(e):
    job(e)
    for action in (lambda: e.work.board(CONTA), lambda: e.work.start_timer(CONTA, 1, "recepcion"),
                   lambda: e.work.use_material(VEND, 1, e.foam, "1"), lambda: e.work.return_material(VEND, 1)):
        with pytest.raises(PermissionDenied):
            action()
