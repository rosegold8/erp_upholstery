import threading
from datetime import date
from decimal import Decimal as D

import pytest

from tapiceria.core import permissions
from tapiceria.core.db import UnitOfWork
from tapiceria.core.errors import ConflictError
from tapiceria.core.models import User
from tapiceria.domain.party import Party
from tapiceria.domain.product import Product
from tapiceria.domain.purchases import PurchaseLine, PurchaseOrder
from tapiceria.services.catalog import CatalogService
from tapiceria.services.inventory import InventoryService
from tapiceria.services.parties import PartiesService
from tapiceria.services.purchases import PurchasesService

pytestmark = pytest.mark.integration
ADMIN = User(1, "admin", "Admin", permissions.ADMIN)
TODAY = date(2026, 3, 10)


class Env:
    pass


def _scalar(f, sql, params=()):
    with f() as uow, uow.conn.cursor() as cur:
        cur.execute(sql, params)
        row = cur.fetchone()
        return list(row.values())[0] if row else None


@pytest.fixture
def env(database):
    conn = database.connect()
    with conn.cursor() as cur:
        cur.execute("SET FOREIGN_KEY_CHECKS=0")
        for t in ("payments", "goods_receipt_lines", "goods_receipts", "purchase_order_lines",
                  "purchase_orders", "number_series", "stock_movements", "products",
                  "categories", "suppliers", "audit_log", "users"):
            cur.execute(f"TRUNCATE {t}")
        cur.execute("INSERT INTO users (id, username, full_name, password_hash, role)"
                    " VALUES (1,'admin','Admin','x','administrador')")
        cur.execute("SET FOREIGN_KEY_CHECKS=1")
    conn.commit()
    conn.close()
    e = Env()
    e.f = lambda: UnitOfWork(database)
    e.svc = PurchasesService(e.f, today=lambda: TODAY)
    e.sup = PartiesService(e.f, "supplier").create(
        ADMIN, Party(name="Telas SA", tax_id="12345678Z", payment_terms_days=30))
    cat = CatalogService(e.f)
    e.tela = cat.create(ADMIN, Product(reference="T1", name="Tela", unit="m", sale_price=D("10")))
    e.espuma = cat.create(ADMIN, Product(reference="E1", name="Espuma", unit="m2",
                                         sale_price=D("20")))
    e.inv = InventoryService(e.f)

    def sent(qty_tela="100", qty_esp="20"):
        oid = e.svc.save_draft(ADMIN, PurchaseOrder(supplier_id=e.sup, lines=[
            PurchaseLine(e.tela, D(qty_tela), D("4.00"), D("21")),
            PurchaseLine(e.espuma, D(qty_esp), D("9.50"), D("21"))]))
        return e.svc.send(ADMIN, oid)
    e.sent = sent
    e.ids = lambda oid: {ln.product_id: ln.id for ln in e.svc.get(ADMIN, oid).lines}
    e.stock = lambda pid: next(p.stock for p in e.inv.stock_list(ADMIN) if p.id == pid)
    e.balance = lambda: _scalar(e.f, "SELECT balance FROM v_supplier_balance WHERE supplier_id=%s",
                                (e.sup,))
    return e


def test_flujo_completo_y_saldo_con_proveedor(env):
    o = env.sent()
    assert o.number == "OC-2026-0001" and o.total == D("713.90")
    assert env.balance() == D("0.00")                          # aún no se ha recibido nada
    ids = env.ids(o.id)
    env.svc.receive(ADMIN, o.id, {ids[env.tela]: "60"}, "Albarán 1")
    got = env.svc.get(ADMIN, o.id)
    assert got.status == "parcial" and got.received_total == D("290.40")
    assert got.due_date == date(2026, 4, 9)
    assert env.stock(env.tela) == D("60")
    assert env.balance() == D("290.40")                        # solo se debe lo recibido
    env.svc.receive(ADMIN, o.id, {ids[env.tela]: "40", ids[env.espuma]: "20"})
    assert env.svc.get(ADMIN, o.id).status == "recibido"
    assert env.balance() == D("713.90")
    recs = env.svc.receipts(ADMIN, o.id)
    assert [(r.notes, len(r.lines)) for r in recs] == [("Albarán 1", 1), (None, 2)]
    cost = next(p.cost_price for p in CatalogService(env.f).search(ADMIN) if p.id == env.tela)
    assert cost == D("4.00")


def test_recepcion_es_atomica_en_la_base_de_datos(env):
    o = env.sent()
    ids = env.ids(o.id)
    with pytest.raises(ConflictError):
        # la segunda línea supera lo pendiente: se rechaza antes de escribir nada
        env.svc.receive(ADMIN, o.id, {ids[env.tela]: "10", ids[env.espuma]: "21"})
    got = env.svc.get(ADMIN, o.id)
    assert got.status == "enviado" and all(ln.received_qty == 0 for ln in got.lines)
    assert env.stock(env.tela) == 0 and env.svc.receipts(ADMIN, o.id) == []

    # fallo a mitad de transacción: tras recibir la 1ª línea, la 2ª (servicio) lo rechaza
    CatalogService(env.f).update(ADMIN, Product(
        id=env.espuma, reference="E1", name="Espuma", kind="servicio", unit="m2",
        sale_price=D("20")))
    with pytest.raises(ConflictError, match="servicio"):
        env.svc.receive(ADMIN, o.id, {ids[env.tela]: "10", ids[env.espuma]: "5"})
    assert env.stock(env.tela) == 0                              # entrada de la 1ª línea deshecha
    assert env.svc.get(ADMIN, o.id).lines[0].received_qty == 0
    assert env.svc.receipts(ADMIN, o.id) == []
    assert len(env.inv.movements(ADMIN)) == 0


def test_concurrencia_no_permite_recibir_de_mas(env):
    """6 hilos reciben 30 m cada uno de un pedido de 100 m: solo caben 3 (90) y la 4ª parcial
    no cabe. Nunca puede superarse lo pedido."""
    o = env.sent(qty_tela="100", qty_esp="1")
    tid = env.ids(o.id)[env.tela]
    results, barrier = [], threading.Barrier(6)

    def worker():
        barrier.wait()
        try:
            env.svc.receive(ADMIN, o.id, {tid: "30"})
            results.append("ok")
        except ConflictError:
            results.append("rechazada")
    threads = [threading.Thread(target=worker) for _ in range(6)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert results.count("ok") == 3 and results.count("rechazada") == 3
    assert env.stock(env.tela) == D("90")
    got = env.svc.get(ADMIN, o.id)
    assert next(ln for ln in got.lines if ln.id == tid).received_qty == D("90")
    assert len(env.svc.receipts(ADMIN, o.id)) == 3
    assert sum(m.quantity for m in env.inv.movements(ADMIN, env.tela)) == D("90")
