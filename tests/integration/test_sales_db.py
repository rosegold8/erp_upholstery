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
from tapiceria.domain.sales import DocLine, SalesDocument
from tapiceria.services.catalog import CatalogService
from tapiceria.services.inventory import InventoryService
from tapiceria.services.parties import PartiesService
from tapiceria.services.sales import SalesService

pytestmark = pytest.mark.integration
ADMIN = User(1, "admin", "Admin", permissions.ADMIN)
TODAY = date(2026, 3, 10)


class Env:
    pass


@pytest.fixture
def env(database):
    conn = database.connect()
    with conn.cursor() as cur:
        cur.execute("SET FOREIGN_KEY_CHECKS=0")
        for t in ("payments", "sales_document_lines", "sales_documents", "number_series", "stock_movements",
                  "products", "categories", "customers", "audit_log", "users"):
            cur.execute(f"TRUNCATE {t}")
        cur.execute("INSERT INTO users (id, username, full_name, password_hash, role)"
                    " VALUES (1,'admin','Admin','x','administrador')")
        cur.execute("SET FOREIGN_KEY_CHECKS=1")
    conn.commit()
    conn.close()
    e = Env()
    e.f = lambda: UnitOfWork(database)
    e.svc = SalesService(e.f, today=lambda: TODAY)
    e.cust = PartiesService(e.f, "customer").create(
        ADMIN, Party(name="Ana", tax_id="12345678Z", payment_terms_days=30))
    e.tela = CatalogService(e.f).create(
        ADMIN, Product(reference="T1", name="Tela", unit="m", sale_price=D("10")))
    e.inv = InventoryService(e.f)
    e.inv.register_entry(ADMIN, e.tela, "100")

    def draft(qty="2"):
        return e.svc.save_draft(ADMIN, SalesDocument(
            doc_type="factura", customer_id=e.cust,
            lines=[DocLine("Tela", D(qty), D("10"), vat_rate=D("21"), product_id=e.tela)]))
    e.draft = draft
    e.stock = lambda: e.inv.stock_list(ADMIN)[0].stock
    e.last_number = lambda: _scalar(e.f, "SELECT last_number FROM number_series WHERE code='F'")
    return e


def _scalar(f, sql, params=()):
    with f() as uow, uow.conn.cursor() as cur:
        cur.execute(sql, params)
        row = cur.fetchone()
        return list(row.values())[0] if row else None


def test_emision_persistida_totales_y_saldo_de_cliente(env):
    inv = env.svc.issue(ADMIN, env.draft("2"))
    assert inv.full_number == "F-2026-0001" and inv.total == D("24.20")
    assert inv.due_date == date(2026, 4, 9) and env.stock() == D("98")
    got = env.svc.get(ADMIN, inv.id)
    assert [(ln.line_subtotal, ln.line_vat) for ln in got.lines] == [(D("20.00"), D("4.20"))]
    bal = lambda: _scalar(env.f, "SELECT balance FROM v_customer_balance WHERE customer_id=%s",
                          (env.cust,))
    assert bal() == D("24.20")
    env.svc.rectify(ADMIN, inv.id, "Devolución")
    assert bal() == D("0.00") and env.stock() == D("100")      # rectificativa compensa la factura


def test_rollback_no_deja_huecos_en_la_numeracion(env):
    env.svc.issue(ADMIN, env.draft("1"))
    bad = env.draft("5000")
    with pytest.raises(ConflictError, match="Stock insuficiente"):
        env.svc.issue(ADMIN, bad)
    assert env.last_number() == 1                                # el contador no avanzó
    assert env.svc.get(ADMIN, bad).full_number is None
    assert env.svc.issue(ADMIN, env.draft("1")).full_number == "F-2026-0002"


def test_clave_unica_impide_numeros_duplicados(env):
    env.svc.issue(ADMIN, env.draft())
    with pytest.raises(Exception):
        with env.f() as uow, uow.conn.cursor() as cur:
            cur.execute("INSERT INTO sales_documents (doc_type, status, series, year, number,"
                        " customer_id, created_by) VALUES ('factura','emitido','F',2026,1,%s,1)",
                        (env.cust,))


def _run_concurrently(env, drafts):
    results, barrier = [], threading.Barrier(len(drafts))

    def worker(did):
        barrier.wait()
        try:
            results.append(("ok", env.svc.issue(ADMIN, did).number))
        except ConflictError:
            results.append(("sin_stock", None))
    threads = [threading.Thread(target=worker, args=(d,)) for d in drafts]
    [t.start() for t in threads]
    [t.join() for t in threads]
    return results


def test_concurrencia_numeros_unicos_y_correlativos(env):
    drafts = [env.draft("2") for _ in range(8)]
    results = _run_concurrently(env, drafts)
    assert sorted(n for s, n in results if s == "ok") == list(range(1, 9))
    assert env.stock() == D("84") and env.last_number() == 8


def test_concurrencia_con_fallos_no_deja_huecos(env):
    """Stock 3 y 7 facturas de 1 ud a la vez: 3 emiten (números 1..3) y 4 fallan sin consumir número."""
    env.inv.adjust_to_count(ADMIN, env.tela, "3", "Preparar prueba")
    drafts = [env.draft("1") for _ in range(7)]
    results = _run_concurrently(env, drafts)
    assert sorted(n for s, n in results if s == "ok") == [1, 2, 3]
    assert sum(1 for s, _ in results if s == "sin_stock") == 4
    assert env.last_number() == 3 and env.stock() == 0
