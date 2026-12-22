from datetime import date
from decimal import Decimal as D

import pytest
from openpyxl import load_workbook

from tapiceria.core import permissions
from tapiceria.core.db import UnitOfWork
from tapiceria.core.models import User
from tapiceria.domain.party import Party
from tapiceria.domain.product import Product
from tapiceria.domain.sales import DocLine, SalesDocument
from tapiceria.reports.excel_report import build_report_xlsx
from tapiceria.reports.pdf_report import build_report_pdf
from tapiceria.services.accounting import AccountingService
from tapiceria.services.catalog import CatalogService
from tapiceria.services.inventory import InventoryService
from tapiceria.services.parties import PartiesService
from tapiceria.services.reports import ReportsService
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
        for t in ("payments", "goods_receipt_lines", "goods_receipts", "purchase_order_lines",
                  "purchase_orders", "suppliers", "billing_records", "invoice_parties", "sales_document_lines",
                  "sales_documents", "number_series",
                  "stock_movements", "products", "categories", "customers", "audit_log", "users"):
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
    e.rep = ReportsService(f, today=lambda: TODAY)
    e.sales, e.acc = SalesService(f, today=lambda: TODAY), AccountingService(f, today=lambda: TODAY)
    e.ana = PartiesService(f, "customer").create(
        ADMIN, Party(name="Ana", tax_id="12345678Z", payment_terms_days=30, **ADDRESS))
    cat = CatalogService(f)
    e.tela = cat.create(ADMIN, Product(reference="T1", name="Tela", unit="m",
                                       sale_price=D("10"), cost_price=D("4")))
    e.esp = cat.create(ADMIN, Product(reference="E1", name="Espuma", unit="m2",
                                      sale_price=D("20"), cost_price=D("9.50"), vat_rate=D("10")))
    inv = InventoryService(f)
    inv.register_entry(ADMIN, e.tela, "100")
    inv.register_entry(ADMIN, e.esp, "20")

    def invoice(product, qty, price, vat, when):
        d = e.sales.save_draft(ADMIN, SalesDocument(doc_type="factura", customer_id=e.ana, lines=[
            DocLine("x", D(qty), D(price), vat_rate=D(vat), product_id=product)]))
        return e.sales.issue(ADMIN, d, when)
    e.invoice = invoice
    return e


def test_informe_de_ventas_con_sql_real(env, tmp_path):
    f1 = env.invoice(env.tela, "10", "10", "21", date(2026, 2, 5))      # 121,00
    env.invoice(env.esp, "2", "20", "10", date(2026, 3, 1))              # 44,00
    env.sales.rectify(ADMIN, f1.id, "Error")                             # R-2026-0001 hoy
    r = env.rep.sales_report(ADMIN, date(2026, 1, 1), date(2026, 3, 31))
    assert [(x[1], x[7]) for x in r.rows] == [("F-2026-0001", D("121.00")),
                                              ("F-2026-0002", D("44.00")),
                                              ("R-2026-0001", D("-121.00"))]
    assert r.totals[5:] == (D("40.00"), D("4.00"), D("44.00"))
    assert dict(r.summary)["IVA 10 %"] == "base 40,00 € · cuota 4,00 €"
    assert dict(r.summary)["IVA 21 %"] == "base 0,00 € · cuota 0,00 €"       # factura + rectificativa
    mes = env.rep.sales_report(ADMIN, date(2026, 1, 1), date(2026, 3, 31), "mes")
    assert [(x[0], x[1], x[4]) for x in mes.rows] == [("Febrero 2026", 1, D("121.00")),
                                                      ("Marzo 2026", 2, D("-77.00"))]
    # exportación real a Excel y PDF
    ws = load_workbook(build_report_xlsx(r, {"company_name": "Lola"}, tmp_path / "v.xlsx")).active
    assert ws["B7"].value == "F-2026-0001" and ws["H9"].value == -121
    assert build_report_pdf(r, {"company_name": "Lola"}, tmp_path / "v.pdf").read_bytes()[:4] == b"%PDF"


def test_stock_valorado_con_sql_real(env):
    r = env.rep.stock_report(ADMIN)
    assert [(x[0], x[6], x[8]) for x in r.rows] == [("E1", D("190.00"), D("400.00")),
                                                     ("T1", D("400.00"), D("1000.00"))]
    assert r.totals[6] == D("590.00")


def test_stock_con_mas_de_1000_productos(env):
    """El listado general limita a 1000, pero el informe debe incluirlos todos."""
    conn = env.f().__enter__().conn
    with conn.cursor() as cur:
        cur.executemany("INSERT INTO products (reference, name, sale_price, cost_price, stock)"
                        " VALUES (%s,%s,5,2,3)", [(f"B{i:05d}", f"Bulk {i}") for i in range(1200)])
    conn.commit()
    conn.close()
    r = env.rep.stock_report(ADMIN)
    assert len(r.rows) == 1202 and r.totals[6] == D("590.00") + D("1200") * D("6")


def test_pendientes_con_sql_real(env):
    f1 = env.invoice(env.tela, "10", "10", "21", date(2026, 1, 5))           # vence 04/02
    env.acc.register_collection(ADMIN, env.ana, "21", "efectivo", sales_document_id=f1.id)
    r = env.rep.pending_report(ADMIN, "clientes")
    assert [(x[0], x[6], x[7], x[8]) for x in r.rows] == [("F-2026-0001", D("100.00"), 34, "31-60 días")]
    assert env.rep.pending_report(ADMIN, "proveedores").rows == []
