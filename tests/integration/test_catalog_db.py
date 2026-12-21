from decimal import Decimal as D

import pytest

from tapiceria.core import permissions
from tapiceria.core.db import UnitOfWork
from tapiceria.core.errors import ConflictError
from tapiceria.core.models import User
from tapiceria.domain.product import Product
from tapiceria.services.catalog import CatalogService

pytestmark = pytest.mark.integration
ADMIN = User(1, "admin", "Admin", permissions.ADMIN)


@pytest.fixture
def svc(database):
    conn = database.connect()
    with conn.cursor() as cur:
        cur.execute("SET FOREIGN_KEY_CHECKS=0")
        for t in ("audit_log", "products", "categories", "users"):
            cur.execute(f"TRUNCATE {t}")
        cur.execute("INSERT INTO users (id, username, full_name, password_hash, role)"
                    " VALUES (1,'admin','Admin','x','administrador')")
        cur.execute("SET FOREIGN_KEY_CHECKS=1")
    conn.commit()
    conn.close()
    return CatalogService(lambda: UnitOfWork(database))


def test_ciclo_completo(svc, database):
    cat = svc.create_category(ADMIN, "Telas")
    pid = svc.create(ADMIN, Product(reference="tel-1", name="Chenilla", category_id=cat,
                                    unit="m", sale_price=D("12.345"), cost_price=D("7"),
                                    vat_rate=D("21"), min_stock=D("5")))
    p = svc.get(ADMIN, pid)
    assert (p.reference, p.sale_price, p.vat_rate, p.category_name) == \
        ("TEL-1", D("12.35"), D("21.00"), "Telas")
    with pytest.raises(ConflictError):
        svc.create(ADMIN, Product(reference="TEL-1", name="Dup"))
    # simula inventario y comprueba que editar no toca el stock + alerta
    with UnitOfWork(database) as uow:
        with uow.conn.cursor() as cur:
            cur.execute("UPDATE products SET stock=2 WHERE id=%s", (pid,))
    svc.update(ADMIN, Product(id=pid, reference="TEL-1", name="Chenilla 2", unit="m",
                              sale_price=D("14"), vat_rate=D("21"), min_stock=D("5"),
                              category_id=cat))
    p = svc.get(ADMIN, pid)
    assert p.stock == D("2") and p.name == "Chenilla 2" and p.is_low_stock
    assert [x.id for x in svc.search(ADMIN, "chenilla", cat, low_stock_only=True)] == [pid]
    svc.set_active(ADMIN, pid, False)
    assert svc.search(ADMIN) == []


def test_restricciones_de_bd_rechazan_precio_negativo(svc, database):
    with pytest.raises(Exception):
        with UnitOfWork(database) as uow:
            with uow.conn.cursor() as cur:
                cur.execute("INSERT INTO products (reference,name,sale_price) VALUES ('X','X',-1)")
