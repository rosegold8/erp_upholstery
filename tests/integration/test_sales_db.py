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
from tapiceria.services.accounting import AccountingService
from tapiceria.services.billing import BillingService
from tapiceria.services.catalog import CatalogService
from tapiceria.services.inventory import InventoryService
from tapiceria.services.parties import PartiesService
from tapiceria.services.sales import SalesService
from tests.fakes import ADDRESS, fill_company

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
        for t in ("work_order_materials", "work_time_entries", "work_order_stages", "work_orders",
                  "payments", "billing_records", "invoice_parties", "sales_document_lines",
                  "sales_documents", "number_series", "stock_movements",
                  "products", "categories", "customers", "audit_log", "users"):
            cur.execute(f"TRUNCATE {t}")
        cur.execute("INSERT INTO users (id, username, full_name, password_hash, role)"
                    " VALUES (1,'admin','Admin','x','administrador')")
        cur.execute("UPDATE billing_chain SET records=0, last_hash=''")
        cur.execute("SET FOREIGN_KEY_CHECKS=1")
    conn.commit()
    conn.close()
    e = Env()
    fill_company(lambda: UnitOfWork(database))
    e.f = lambda: UnitOfWork(database)
    e.svc = SalesService(e.f, today=lambda: TODAY)
    e.cust = PartiesService(e.f, "customer").create(
        ADMIN, Party(name="Ana", tax_id="12345678Z", payment_terms_days=30, **ADDRESS))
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


# ---------------- registro encadenado y datos fijos (FAC-02, FAC-04, FAC-06, FAC-07) ----------------
def test_emisiones_y_rectificativas_a_la_vez_forman_una_sola_cadena(env):
    issued = [env.svc.issue(ADMIN, env.draft("1")).id for _ in range(4)]
    drafts, errors = [env.draft("1") for _ in range(4)], []
    barrier = threading.Barrier(8)

    def run(action):
        barrier.wait()
        try:
            action()
        except Exception as exc:
            errors.append(exc)
    threads = [threading.Thread(target=run, args=(lambda d=d: env.svc.issue(ADMIN, d),)) for d in drafts]
    threads += [threading.Thread(target=run, args=(lambda i=i: env.svc.rectify(ADMIN, i, "x"),)) for i in issued]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert errors == [] and BillingService(env.f).verify(ADMIN) == (12, [])


@pytest.mark.parametrize("sql", [
    "UPDATE billing_records SET total=1 WHERE id=1",
    "DELETE FROM billing_records WHERE id=2",
    "DELETE FROM billing_records WHERE id=3",
    "UPDATE sales_documents SET subtotal=1, total=5.20 WHERE full_number='F-2026-0002'",
    "UPDATE sales_document_lines SET line_subtotal=line_subtotal+1",
])
def test_detecta_cambios_hechos_directamente_en_la_base(env, sql):
    for _ in range(3):
        env.svc.issue(ADMIN, env.draft("1"))
    assert BillingService(env.f).verify(ADMIN) == (3, [])
    with env.f() as uow, uow.conn.cursor() as cur:
        assert cur.execute(sql) > 0
    assert BillingService(env.f).verify(ADMIN)[1]


def test_adelanto_parcial_y_datos_fijos_persistidos(env):
    from dataclasses import replace
    did = env.svc.save_draft(ADMIN, SalesDocument("pedido", env.cust, [DocLine("Sofá", D(1), D(500))]))
    order = env.svc.issue(ADMIN, did)
    adv = env.svc.issue_advance(ADMIN, order.id, 60, "efectivo")
    fid = env.svc.convert(ADMIN, order.id)
    env.svc.save_draft(ADMIN, env.svc.get(ADMIN, fid))
    final = env.svc.issue(ADMIN, fid)
    assert (adv.total, final.total) == (D("363.00"), D("242.00"))
    line = next(ln for ln in final.lines if not ln.advance_id)
    env.svc.rectify(ADMIN, final.id, "Descuento", {line.id: D("0.1")}, restock=False)    # 50 + 10,50
    items = AccountingService(env.f).open_invoices(ADMIN)
    assert [(i.number, i.pending) for i in items] == [("F-2026-0002", D("181.50"))]
    assert _scalar(env.f, "SELECT balance FROM v_customer_balance WHERE customer_id=%s",
                   (env.cust,)) == D("181.50")
    parties = PartiesService(env.f, "customer")
    parties.update(ADMIN, replace(parties.get(ADMIN, env.cust), address="Otra calle 1"))
    doc, header = env.svc.for_pdf(ADMIN, final.id)
    assert (doc.recipient.address, header["company_tax_id"]) == ("Calle Luna 3", "87654321X")
    assert BillingService(env.f).verify(ADMIN) == (3, [])


def test_no_se_rectifica_un_adelanto_mientras_se_emite_la_factura_final(env):
    """Emitir la final bloquea el pedido; rectificar su adelanto debe esperar al mismo bloqueo."""
    order = env.svc.save_draft(ADMIN, SalesDocument("pedido", env.cust, [DocLine("Sofá", D("1"), D("100"))]))
    env.svc.issue(ADMIN, order)
    advance = env.svc.issue_advance(ADMIN, order, D("60"))
    done = threading.Event()

    def rectify():
        env.svc.rectify(ADMIN, advance.id, "a la vez")
        done.set()

    with env.f() as uow:
        uow.sales.get(order, for_update=True)
        worker = threading.Thread(target=rectify)
        worker.start()
        assert not done.wait(0.5)
    worker.join(timeout=15)
    assert done.is_set()


def test_la_espera_de_un_bloqueo_se_explica_y_no_guarda_nada(env):
    with env.f() as holder:
        holder.products.get(env.tela, for_update=True)
        with pytest.raises(ConflictError, match="inténtelo de nuevo"), env.f() as uow, uow.conn.cursor() as cur:
            cur.execute("SET SESSION innodb_lock_wait_timeout=1")
            uow.products.get(env.tela, for_update=True)
