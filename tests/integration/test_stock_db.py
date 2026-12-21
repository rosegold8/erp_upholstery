import threading
from decimal import Decimal as D

import pytest

from tapiceria.core import permissions
from tapiceria.core.db import UnitOfWork
from tapiceria.core.errors import ConflictError
from tapiceria.core.models import User
from tapiceria.domain.product import Product
from tapiceria.services.catalog import CatalogService
from tapiceria.services.inventory import InventoryService, apply_movement

pytestmark = pytest.mark.integration
ADMIN = User(1, "admin", "Admin", permissions.ADMIN)


@pytest.fixture
def env(database):
    conn = database.connect()
    with conn.cursor() as cur:
        cur.execute("SET FOREIGN_KEY_CHECKS=0")
        for t in ("audit_log", "stock_movements", "products", "categories", "users"):
            cur.execute(f"TRUNCATE {t}")
        cur.execute("INSERT INTO users (id, username, full_name, password_hash, role)"
                    " VALUES (1,'admin','Admin','x','administrador')")
        cur.execute("SET FOREIGN_KEY_CHECKS=1")
    conn.commit()
    conn.close()
    f = lambda: UnitOfWork(database)
    pid = CatalogService(f).create(ADMIN, Product(reference="T1", name="Tela", unit="m",
                                                  sale_price=D("10"), min_stock=D("5")))
    return InventoryService(f), f, pid


def test_flujo_y_libro_cuadra_con_saldo(env):
    inv, f, pid = env
    inv.register_entry(ADMIN, pid, "20", "Compra", "3.50")
    inv.register_exit(ADMIN, pid, "8.250", "Obra")
    inv.adjust_to_count(ADMIN, pid, "10", "Recuento")
    moves = inv.movements(ADMIN, pid)
    assert [m.movement_type for m in moves] == ["ajuste", "salida", "entrada"]
    with f() as uow:
        stock = uow.products.get(pid).stock
    assert stock == D("10") == sum(m.quantity for m in moves)
    assert [p.reference for p in inv.low_stock_alerts(ADMIN)] == []
    inv.register_exit(ADMIN, pid, "6")
    assert [p.reference for p in inv.low_stock_alerts(ADMIN)] == ["T1"]


def test_rollback_deja_stock_y_movimientos_intactos(env):
    inv, f, pid = env
    inv.register_entry(ADMIN, pid, "5")
    with pytest.raises(RuntimeError):
        with f() as uow:
            apply_movement(uow, 1, pid, "salida", "2")
            raise RuntimeError("fallo posterior en la misma transacción")
    with f() as uow:
        assert uow.products.get(pid).stock == D("5")
    assert len(inv.movements(ADMIN, pid)) == 1


def test_concurrencia_no_vende_mas_de_lo_que_hay(env):
    """10 hilos intentan sacar 1 unidad cada uno con stock 4: exactamente 4 deben tener éxito."""
    inv, f, pid = env
    inv.register_entry(ADMIN, pid, "4")
    results, barrier = [], threading.Barrier(10)

    def worker():
        barrier.wait()
        try:
            inv.register_exit(ADMIN, pid, "1")
            results.append("ok")
        except ConflictError:
            results.append("sin_stock")

    threads = [threading.Thread(target=worker) for _ in range(10)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert results.count("ok") == 4 and results.count("sin_stock") == 6
    with f() as uow:
        assert uow.products.get(pid).stock == 0
    assert sum(m.quantity for m in inv.movements(ADMIN, pid)) == 0
