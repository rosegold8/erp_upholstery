"""CON-01 a CON-03 con un año completo contra MariaDB, con los importes resueltos a mano."""
import threading
from datetime import date
from decimal import Decimal as D

import pytest
from openpyxl import load_workbook

from tapiceria.core import permissions
from tapiceria.core.db import UnitOfWork
from tapiceria.core.errors import ConflictError, NotFoundError, PermissionDenied, ValidationError
from tapiceria.core.models import User
from tapiceria.domain.expenses import ExpenseCategory, ExpenseLine, SupplierInvoice
from tapiceria.domain.ledger import Account, JournalEntry, JournalLine
from tapiceria.domain.party import Party
from tapiceria.domain.sales import DocLine, SalesDocument
from tapiceria.reports.excel_report import build_report_xlsx
from tapiceria.services.accounting import AccountingService
from tapiceria.services.expenses import ExpensesService
from tapiceria.services.ledger import LedgerService, ensure_open
from tapiceria.services.parties import PartiesService
from tapiceria.services.sales import SalesService

from ..fakes import ADDRESS, fill_company
from .conftest import rebuild

pytestmark = pytest.mark.integration
ADMIN = User(1, "admin", "Admin", permissions.ADMIN)
CLERK = User(1, "c", "C", permissions.CONTABILIDAD)
SELLER = User(1, "v", "V", permissions.VENDEDOR)
Y26 = (date(2026, 1, 1), date(2026, 12, 31))


class Env:
    day = date(2026, 1, 1)


@pytest.fixture
def year(database):
    """Máquina de 4.000 € el 1 de enero; alquiler de 300 € en marzo, pagado en abril con retención; pedido de 1.000 €
    con adelanto del 60 % cobrado en efectivo y factura final; venta de 500 € rectificada en agosto."""
    rebuild(database)
    e = Env()
    e.f = lambda: UnitOfWork(database)
    with e.f() as uow, uow.conn.cursor() as cur:
        cur.execute("INSERT INTO users (id, username, full_name, password_hash, role)"
                    " VALUES (1,'admin','Admin','x','administrador')")
    fill_company(e.f)
    now = lambda: e.day
    e.sales, e.exp, e.acc = SalesService(e.f, now), ExpensesService(e.f, now), AccountingService(e.f, now)
    e.led = LedgerService(e.f, now)
    e.ana = PartiesService(e.f, "customer").create(ADMIN, Party(name="Ana", tax_id="12345678Z", **ADDRESS))
    e.sup = PartiesService(e.f, "supplier").create(ADMIN, Party(name="Locales SA", tax_id="87654321X"))
    cats = {c.name: c.id for c in e.exp.categories(ADMIN)}

    def buy(day, number, category, base, asset=None, **kw):
        e.day = day
        return e.exp.save(ADMIN, SupplierInvoice(e.sup, [ExpenseLine(cats[category], D(base), D(21), **asset or {})],
                                                 number=number, invoice_date=day, **kw))

    def draft(kind, base):
        return e.sales.save_draft(ADMIN, SalesDocument(kind, e.ana, [DocLine("Sofá", D(1), D(base))]))
    e.buy, e.draft = buy, draft
    buy(date(2026, 1, 1), "M1", "Herramientas y maquinaria", 4000,
        dict(asset_start=date(2026, 1, 1), asset_pct=D(10)))
    e.day = date(2026, 2, 10)
    first = e.sales.issue(ADMIN, draft("factura", 500)).id
    e.rent = buy(date(2026, 3, 5), "L1", "Alquiler", 300, withholding_pct=D(19))
    e.day = date(2026, 4, 10)
    e.paid = e.acc.register_payment(ADMIN, e.sup, "306", "transferencia", supplier_invoice_id=e.rent)
    e.day = date(2026, 6, 1)
    order = e.sales.issue(ADMIN, draft("pedido", 1000)).id
    e.sales.issue_advance(ADMIN, order, "60", "efectivo")
    e.day = date(2026, 7, 2)
    e.sales.issue(ADMIN, e.sales.convert(ADMIN, order))
    e.day = date(2026, 8, 3)
    e.sales.rectify(ADMIN, first, "Devolución")
    e.day = date(2027, 1, 10)
    yield e
    rebuild(database)


def trial(e, start=Y26[0], end=Y26[1]):
    rep = e.led.trial_report(ADMIN, start, end)
    assert rep.totals[3] == rep.totals[4] and rep.totals[5] == rep.totals[6] and not rep.totals[2]
    return {r[0]: (r[5] or 0) - (r[6] or 0) for r in rep.rows}


def test_sumas_y_saldos_de_un_ano(year):
    assert trial(year) == {
        "213": 4000, "281": -400, "400": -4840, "430": 484, "438": 0, "472": 903, "4751": -57, "477": -210,
        "570": 726, "572": -306, "621": 300, "681": 400, "705": -1500, "708": 500}
    for e in year.led.entries(ADMIN, *Y26):
        assert e.balanced and e.lines
    # las cuentas de clientes y proveedores coinciden con sus saldos
    assert sum(r.balance for r in year.acc.customer_balances(ADMIN)) == 484
    assert sum(r.balance for r in year.acc.supplier_balances(ADMIN)) == 4840
    result = year.led.result_report(ADMIN, *Y26)
    assert [(r[1], r[3]) for r in result.rows] == [("705", 1500), ("708", -500), ("621", -300), ("681", -400)]
    assert result.totals[3] == 300


def test_diario_y_mayor(year):
    entries = year.led.entries(ADMIN, *Y26)
    assert [(e.number, e.source) for e in entries] == [
        (1, "gasto"), (2, "venta"), (3, "gasto"), (4, "pago"), (5, "venta"), (6, "cobro"), (7, "venta"),
        (8, "venta"), (9, "amortizacion")]
    journal = year.led.journal_report(ADMIN, *Y26)
    assert journal.totals[5] == journal.totals[6] == sum(e.total for e in entries)
    rows = year.led.ledger_report(ADMIN, "430", date(2026, 6, 1), Y26[1]).rows
    assert [(r[2], r[5]) for r in rows] == [
        ("Saldo anterior", 605), ("Factura F-2026-0002, Ana", 1331), ("Cobro F-2026-0002, Ana", 605),
        ("Factura F-2026-0003, Ana", 1089), ("Rectificativa R-2026-0001, Ana", 484)]
    with pytest.raises(ValidationError):
        year.led.ledger_report(ADMIN, "123", *Y26)
    with pytest.raises(ValidationError):
        year.led.trial_report(ADMIN, date(2026, 12, 1), date(2027, 1, 1))


def test_libros_registro_y_excel(year, tmp_path):
    sales = year.led.book(ADMIN, "ventas", *Y26)
    assert [(r[2], r[3], r[7]) for r in sales.rows] == [
        ("F1", "F-2026-0001", 500), ("F1", "F-2026-0002", 600), ("F1", "F-2026-0003", 400),
        (sales.rows[3][2], "R-2026-0001", -500)]
    assert sales.totals[7:] == (1000, 210, 1210)
    expenses = year.led.book(ADMIN, "gastos", *Y26)
    assert expenses.totals[7:] == (4300, 903, 5203, 903, 300)
    assert year.led.book(ADMIN, "gastos", date(2026, 4, 1), date(2026, 6, 30)).rows == []
    assert year.led.book(ADMIN, "inversion", *Y26).rows[0][5:] == (4000, 400, 400, 3600)
    path = tmp_path / "libro.xlsx"
    build_report_xlsx(sales, year.led.company_info(ADMIN), str(path))
    cells = [c.value for row in load_workbook(path).active.iter_rows() for c in row]
    assert "F-2026-0002" in cells and "12345678Z" in cells


def test_un_periodo_cerrado_no_admite_cambios(year):
    assert year.led.close(CLERK, date(2026, 6, 30)) == 6
    year.day = date(2026, 12, 20)
    before = trial(year)
    blocked = [
        lambda: year.acc.void_payment(ADMIN, year.paid, "Error"),
        lambda: year.acc.register_payment(ADMIN, year.sup, "10", "efectivo", date(2026, 6, 30)),
        lambda: year.acc.register_collection(ADMIN, year.ana, "10", "efectivo", date(2026, 5, 1)),
        lambda: year.exp.void(ADMIN, year.rent, "Error"),
        lambda: year.exp.save(ADMIN, year.exp.get(ADMIN, year.rent)),
        lambda: year.exp.save(ADMIN, SupplierInvoice(
            year.sup, year.exp.get(ADMIN, year.rent).lines, number="N", invoice_date=date(2026, 6, 1),
            posted_on=date(2026, 6, 1))),
        lambda: year.sales.issue(ADMIN, year.draft("factura", 10), date(2026, 6, 30)),
        lambda: year.led.add_manual(ADMIN, JournalEntry(date(2026, 6, 30), "x", [
            JournalLine("572", D(1)), JournalLine("550", D(0), D(1))]))]
    for call in blocked:
        with pytest.raises(ConflictError, match="periodo contable cerrado"):
            call()
    assert trial(year) == before
    # una factura de junio que llega en diciembre se registra en diciembre
    line = year.exp.get(ADMIN, year.rent).lines[0]
    year.exp.save(ADMIN, SupplierInvoice(year.sup, [line], number="L6", invoice_date=date(2026, 6, 5)))
    assert trial(year)["621"] == 600


def test_cierre_del_ano_y_reapertura(year):
    before = trial(year)
    for bad, error in ((date(2026, 6, 15), "último día"), (date(2027, 1, 31), "haya terminado")):
        with pytest.raises(ValidationError, match=error):
            year.led.close(ADMIN, bad)
    year.day = date(2027, 3, 5)
    with pytest.raises(ConflictError, match="Cierre antes el año 2026"):
        year.led.close(ADMIN, date(2027, 2, 28))
    year.led.close(ADMIN, date(2026, 6, 30))
    year.led.close(ADMIN, date(2026, 12, 31))
    with pytest.raises(ConflictError, match="ya está cerrada"):
        year.led.close(ADMIN, date(2026, 12, 31))
    assert trial(year) == before                                       # se guardó lo mismo que se calculaba
    entries = year.led.entries(ADMIN, *Y26)
    assert [e.number for e in entries] == list(range(1, 11)) and entries[-1].source == "regularizacion"
    assert {ln.account: ln.signed for ln in entries[-1].lines} == {
        "705": 1500, "708": -500, "621": -300, "681": -400, "129": -300}
    new = trial(year, date(2027, 1, 1), date(2027, 3, 1))
    assert new["129"] == -300 and "705" not in new and new["430"] == 484
    with pytest.raises(PermissionDenied):
        year.led.reopen(CLERK, "Falta una factura")
    year.led.reopen(ADMIN, "Falta una factura")
    assert year.led.closed_until(ADMIN) == date(2026, 6, 30) and trial(year) == before
    year.led.reopen(ADMIN, "Otra")
    assert year.led.closed_until(ADMIN) is None and trial(year) == before
    with pytest.raises(ConflictError, match="No hay ningún periodo cerrado"):
        year.led.reopen(ADMIN, "Otra")


def test_asientos_manuales_y_cuentas(year):
    own = JournalEntry(date(2026, 1, 2), "Aportación", [JournalLine("572", D(1000)), JournalLine("550", D(0), D(1000))])
    eid = year.led.add_manual(CLERK, own)
    assert trial(year)["572"] == 694 and trial(year)["550"] == -1000
    year.led.close(ADMIN, date(2026, 1, 31))
    assert [(e.number, bool(e.period_id)) for e in year.led.manual_entries(ADMIN)] == [(2, True)]
    with pytest.raises(ConflictError):
        year.led.delete_manual(ADMIN, eid)
    year.led.reopen(ADMIN, "Prueba")
    year.led.delete_manual(ADMIN, eid)
    assert "550" not in trial(year)
    with pytest.raises(NotFoundError):
        year.led.delete_manual(ADMIN, eid)
    year.led.save_account(ADMIN, Account("6211", "Alquiler del local"))
    cat = next(c for c in year.exp.categories(ADMIN) if c.name == "Alquiler")
    year.exp.save_category(ADMIN, ExpenseCategory(cat.name, cat.vat_pct, cat.expense_pct, True, cat.id, "6211"))
    assert trial(year)["6211"] == 300
    with pytest.raises(ValidationError, match="grupo 6"):
        year.exp.save_category(ADMIN, ExpenseCategory("Otra", account="430"))
    for call in (lambda: year.led.add_manual(SELLER, own), lambda: year.led.close(SELLER, Y26[1]),
                 lambda: year.led.trial_report(SELLER, *Y26), lambda: year.led.save_account(SELLER, Account("6212", "x"))):
        with pytest.raises(PermissionDenied):
            call()


def test_el_cierre_espera_a_quien_esta_registrando(year):
    done = []
    with year.f() as uow:
        ensure_open(uow, date(2026, 12, 31))
        t = threading.Thread(target=lambda: done.append(year.led.close(ADMIN, date(2026, 12, 31))))
        t.start()
        t.join(0.7)
        assert t.is_alive() and not done
    t.join(10)
    assert done == [10]
