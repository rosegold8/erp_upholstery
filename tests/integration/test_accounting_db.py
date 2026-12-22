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
from tapiceria.domain.sales import DocLine, SalesDocument
from tapiceria.services.accounting import AccountingService
from tapiceria.services.catalog import CatalogService
from tapiceria.services.inventory import InventoryService
from tapiceria.services.parties import PartiesService
from tapiceria.services.purchases import PurchasesService
from tapiceria.services.sales import SalesService
from tests.fakes import ADDRESS, fill_company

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
                  "purchase_orders", "billing_records", "invoice_parties", "sales_document_lines",
                  "sales_documents", "number_series",
                  "stock_movements", "products", "categories", "customers", "suppliers",
                  "audit_log", "users"):
            cur.execute(f"TRUNCATE {t}")
        cur.execute("INSERT INTO users (id, username, full_name, password_hash, role)"
                    " VALUES (1,'admin','Admin','x','administrador')")
        cur.execute("UPDATE billing_chain SET records=0, last_hash=''")
        cur.execute("SET FOREIGN_KEY_CHECKS=1")
    conn.commit()
    conn.close()
    e = Env()
    fill_company(lambda: UnitOfWork(database))
    f = e.f = lambda: UnitOfWork(database)
    e.acc = AccountingService(f, today=lambda: TODAY)
    e.sales, e.purch = SalesService(f, today=lambda: TODAY), PurchasesService(f, today=lambda: TODAY)
    e.cust = PartiesService(f, "customer").create(
        ADMIN, Party(name="Ana", tax_id="12345678Z", payment_terms_days=30, **ADDRESS))
    e.sup = PartiesService(f, "supplier").create(ADMIN, Party(name="Telas SA"))
    e.tela = CatalogService(f).create(
        ADMIN, Product(reference="T1", name="Tela", unit="m", sale_price=D("10")))
    InventoryService(f).register_entry(ADMIN, e.tela, "1000")

    def invoice():
        d = e.sales.save_draft(ADMIN, SalesDocument(doc_type="factura", customer_id=e.cust, lines=[
            DocLine("Tela", D("10"), D("10"), vat_rate=D("21"), product_id=e.tela)]))
        return e.sales.issue(ADMIN, d)
    e.invoice = invoice
    return e


def test_saldos_pendientes_y_extracto_en_mariadb(env):
    inv = env.invoice()                                           # 121,00
    env.acc.register_collection(ADMIN, env.cust, "50", "efectivo", sales_document_id=inv.id)
    env.acc.register_collection(ADMIN, env.cust, "10", "tarjeta")                # a cuenta
    listed = {p.document_number: p for p in env.acc.payments(ADMIN, "cobro")}
    assert set(listed) == {"F-2026-0001", None} and listed["F-2026-0001"].party_name == "Ana"
    assert listed["F-2026-0001"].user_name == "Admin"
    row = env.acc.customer_balances(ADMIN)[0]
    assert (row.billed, row.paid, row.balance) == (D("121.00"), D("60.00"), D("61.00"))
    # la vista SQL de saldo coincide con el cálculo del servicio
    assert _scalar(env.f, "SELECT balance FROM v_customer_balance WHERE customer_id=%s",
                   (env.cust,)) == D("61.00")
    item = env.acc.open_invoices(ADMIN)[0]
    assert (item.number, item.pending, item.due_date) == ("F-2026-0001", D("71.00"), date(2026, 4, 9))
    st = env.acc.customer_statement(ADMIN, env.cust)
    assert [s.balance for s in st] == [D("121.00"), D("71.00"), D("61.00")] or \
        sorted(s.balance for s in st) == sorted([D("121.00"), D("71.00"), D("61.00")])
    assert st[-1].balance == D("61.00")
    # rectificar: factura y rectificativa se compensan, el cobro queda a favor del cliente
    env.sales.rectify(ADMIN, inv.id, "Error")
    assert env.acc.customer_balances(ADMIN)[0].balance == D("-60.00")
    assert _scalar(env.f, "SELECT balance FROM v_customer_balance WHERE customer_id=%s",
                   (env.cust,)) == D("-60.00")


def test_anulacion_excluye_el_cobro_en_sql(env):
    inv = env.invoice()
    pid = env.acc.register_collection(ADMIN, env.cust, "121", "efectivo", sales_document_id=inv.id)
    assert env.acc.open_invoices(ADMIN) == []
    env.acc.void_payment(ADMIN, pid, "Error de importe")
    assert env.acc.open_invoices(ADMIN)[0].pending == D("121.00")
    assert _scalar(env.f, "SELECT balance FROM v_customer_balance WHERE customer_id=%s",
                   (env.cust,)) == D("121.00")


def test_proveedores_en_mariadb(env):
    o = env.purch.send(ADMIN, env.purch.save_draft(ADMIN, PurchaseOrder(
        supplier_id=env.sup, lines=[PurchaseLine(env.tela, D("100"), D("4.00"), D("21"))])))
    env.purch.receive(ADMIN, o.id, {env.purch.get(ADMIN, o.id).lines[0].id: "50"})
    env.acc.register_payment(ADMIN, env.sup, "100", "transferencia", purchase_order_id=o.id)
    item = env.acc.open_purchases(ADMIN)[0]
    assert (item.number, item.amount, item.pending) == ("OC-2026-0001", D("242.00"), D("142.00"))
    assert env.acc.supplier_balances(ADMIN)[0].balance == D("142.00")
    assert _scalar(env.f, "SELECT balance FROM v_supplier_balance WHERE supplier_id=%s",
                   (env.sup,)) == D("142.00")
    assert [s.balance for s in env.acc.supplier_statement(ADMIN, env.sup)] == \
        [D("242.00"), D("142.00")]


def test_restricciones_de_la_bd_en_pagos(env):
    with pytest.raises(Exception):      # un cobro no puede ir a un proveedor
        with env.f() as uow, uow.conn.cursor() as cur:
            cur.execute("INSERT INTO payments (direction, supplier_id, amount, method, paid_on,"
                        " user_id) VALUES ('cobro',%s,10,'efectivo','2026-03-10',1)", (env.sup,))
    with pytest.raises(Exception):      # importe > 0
        with env.f() as uow, uow.conn.cursor() as cur:
            cur.execute("INSERT INTO payments (direction, customer_id, amount, method, paid_on,"
                        " user_id) VALUES ('cobro',%s,0,'efectivo','2026-03-10',1)", (env.cust,))


def test_concurrencia_no_se_cobra_mas_de_lo_pendiente(env):
    """8 hilos cobran 30 € de una factura de 121 €: solo caben 4 (120 €) y 1 € queda pendiente."""
    inv = env.invoice()
    results, barrier = [], threading.Barrier(8)

    def worker():
        barrier.wait()
        try:
            env.acc.register_collection(ADMIN, env.cust, "30", "efectivo", sales_document_id=inv.id)
            results.append("ok")
        except ConflictError:
            results.append("rechazado")
    threads = [threading.Thread(target=worker) for _ in range(8)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert results.count("ok") == 4 and results.count("rechazado") == 4
    assert env.acc.open_invoices(ADMIN)[0].pending == D("1.00")
    assert env.acc.customer_balances(ADMIN)[0].paid == D("120.00")
