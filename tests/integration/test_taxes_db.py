"""Un año completo contra MariaDB, con los importes resueltos a mano (CON-01, FIS-01 a FIS-07)."""
from datetime import date
from decimal import Decimal as D

import pytest
from openpyxl import load_workbook

from tapiceria.core import permissions
from tapiceria.core.db import UnitOfWork
from tapiceria.core.errors import PermissionDenied, ValidationError
from tapiceria.core.models import User
from tapiceria.domain.expenses import ExpenseLine, SupplierInvoice
from tapiceria.domain.party import Party
from tapiceria.domain.sales import DocLine, SalesDocument
from tapiceria.reports.excel_report import build_report_xlsx
from tapiceria.services.accounting import AccountingService
from tapiceria.services.expenses import ExpensesService, vat_deductible
from tapiceria.services.parties import PartiesService
from tapiceria.services.sales import SalesService
from tapiceria.services.taxes import TaxesService, get_param

from ..fakes import ADDRESS, fill_company
from .conftest import rebuild

pytestmark = pytest.mark.integration
ADMIN = User(1, "admin", "Admin", permissions.ADMIN)
SELLER = User(2, "v", "V", permissions.VENDEDOR)


class Env:
    day = date(2026, 1, 1)


@pytest.fixture
def year(database):
    """Ventas: 500 € en febrero (rectificados en agosto) y 4.000 € entregados en junio y facturados en julio.
    Gastos: máquina de 4.000 € el 1 de enero y alquiler de 300 € en marzo, pagado en abril."""
    rebuild(database)
    e = Env()
    e.db, e.f = database, lambda: UnitOfWork(database)
    with e.f() as uow, uow.conn.cursor() as cur:
        cur.execute("INSERT INTO users (id, username, full_name, password_hash, role)"
                    " VALUES (1,'admin','Admin','x','administrador')")
    fill_company(e.f)
    now = lambda: e.day
    e.sales, e.exp, e.acc = SalesService(e.f, now), ExpensesService(e.f, now), AccountingService(e.f, now)
    e.tax = TaxesService(e.f, now)
    ana = PartiesService(e.f, "customer").create(ADMIN, Party(name="Ana", tax_id="12345678Z", **ADDRESS))
    sup = PartiesService(e.f, "supplier").create(ADMIN, Party(name="Locales SA", tax_id="87654321X"))
    cats = {c.name: c.id for c in e.exp.categories(ADMIN)}

    def sell(day, base, delivered=None):
        e.day = day
        return e.sales.issue(ADMIN, e.sales.save_draft(ADMIN, SalesDocument(
            "factura", ana, [DocLine("Sofá", D(1), D(base))], operation_date=delivered))).id

    def buy(day, number, category, base, **kw):
        e.day = day
        asset = kw.pop("asset", {})
        return e.exp.save(ADMIN, SupplierInvoice(sup, [ExpenseLine(cats[category], D(base), D(21), **asset)],
                                                 number=number, invoice_date=day, **kw))
    e.sell, e.buy = sell, buy
    buy(date(2026, 1, 1), "M1", "Herramientas y maquinaria", 4000, asset=dict(asset_start=date(2026, 1, 1), asset_pct=D(10)))
    first = sell(date(2026, 2, 10), 500)
    rent = buy(date(2026, 3, 5), "L1", "Alquiler", 300, withholding_pct=D(19))
    e.day = date(2026, 4, 10)
    e.acc.register_payment(ADMIN, sup, "306", "transferencia", supplier_invoice_id=rent)
    e.sale = sell(date(2026, 7, 2), 4000, date(2026, 6, 30))
    e.day = date(2026, 8, 3)
    e.sales.rectify(ADMIN, first, "Devolución")
    e.day = date(2027, 1, 10)
    yield e
    rebuild(database)


def model(e, code, quarter, *boxes):
    m = next(m for m in e.tax.quarter(ADMIN, 2026, quarter) if m.code == code)
    return [m.get(b) for b in boxes]


def test_303_de_los_cuatro_trimestres_y_390(year):
    boxes = ("27", "45", "46", "110", "78", "87", "71")
    assert model(year, "303", 1, *boxes) == [105, 903, -798, 0, 0, 0, -798]
    assert model(year, "303", 1, "28", "29", "30", "31") == [300, 63, 4000, 840]
    assert model(year, "303", 2, *boxes) == [840, 0, 840, 798, 798, 0, 42]     # manda la entrega, no la factura
    assert model(year, "303", 3, *boxes) == [-105, 0, -105, 0, 0, 0, -105]
    assert model(year, "303", 4, *boxes) == [0, 0, 0, 105, 0, 105, 0]
    annual = year.tax.annual_vat(ADMIN, 2026)
    rows = {b.label: b.amount for b in annual.boxes}
    parts = [v for k, v in rows.items() if k.startswith("Resultado del trimestre")]
    assert rows["Resultado del año"] == -63 == sum(parts) and annual.notes == []
    with year.f() as uow:                                       # el mismo IVA deducible que da el módulo de gastos
        assert sum(v for _, _, v in vat_deductible(uow, date(2026, 1, 1), date(2026, 12, 31))) == 903


def test_130_de_los_cuatro_trimestres(year):
    boxes = ("01", "02", "03", "04", "05", "07", "19")
    # amortización de la máquina: 400 € al año, por días (98,63 · 198,36 · 299,18 · 400)
    assert model(year, "130", 1, *boxes) == [500, D("403.70"), D("96.30"), D("19.26"), 0, D("19.26"), D("19.26")]
    assert model(year, "130", 2, *boxes) == [4500, D("698.44"), D("3801.56"), D("760.31"), D("19.26"), D("741.05"),
                                             D("741.05")]
    assert model(year, "130", 3, *boxes) == [4000, D("769.22"), D("3230.78"), D("646.16"), D("760.31"),
                                             D("-114.15"), 0]
    # el último trimestre ya aplica el 10 % de difícil justificación: 330 €
    assert model(year, "130", 4, *boxes) == [4000, 1030, 2970, 594, D("760.31"), D("-166.31"), 0]
    year.tax.set_prior_net(ADMIN, 2026, "8500")
    assert model(year, "130", 2, "13", "14", "19") == [100, D("641.05"), D("560.31")]  # y los 80,74 no aplicados en el 1.º


def test_retenciones_en_el_trimestre_del_pago(year):
    assert [m.code for m in year.tax.quarter(ADMIN, 2026, 1)] == ["303", "130"]
    assert model(year, "115", 2, "01", "02", "03", "05") == [1, 300, 57, 57]


def test_347(year):
    rep = year.tax.report_347(ADMIN, 2026)
    assert rep.rows == [("Cliente", "12345678Z", "Ana", 605, 4840, -605, 0, 4840, None),
                        ("Proveedor", "87654321X", "Locales SA", 4840, 0, 0, 0, 4840, None)]


def test_los_libros_cuadran_con_los_documentos_y_salen_en_excel(year, tmp_path):
    sales = year.tax.book(ADMIN, "ventas", 2026)
    assert [(r[1], r[2], r[3], r[7]) for r in sales.rows] == [
        (date(2026, 2, 10), "F1", "F-2026-0001", 500), (date(2026, 6, 30), "F1", "F-2026-0002", 4000),
        (date(2026, 8, 3), sales.rows[2][2], "R-2026-0001", -500)]
    assert sales.totals[7:] == (4000, 840, 4840)
    expenses = year.tax.book(ADMIN, "gastos", 2026)
    assert expenses.totals[7:] == (4300, 903, 5203, 903, 300)
    assert year.tax.book(ADMIN, "gastos", 2026, 2).rows == []
    assets = year.tax.book(ADMIN, "inversion", 2026)
    assert assets.rows[0][5:] == (4000, 400, 400, 400, 3600)
    path = tmp_path / "libro.xlsx"
    build_report_xlsx(sales, year.tax.company_info(ADMIN), str(path))
    cells = [c.value for row in load_workbook(path).active.iter_rows() for c in row]
    assert "F-2026-0002" in cells and "12345678Z" in cells


def test_lo_presentado_manda_en_los_trimestres_siguientes(year):
    year.tax.register_filing(ADMIN, "303", 2026, 1, date(2026, 4, 15), {"71": "-700"})
    assert model(year, "303", 2, "110", "71") == [700, 140]
    m = year.tax.quarter(ADMIN, 2026, 1)[0]
    assert m.notes[0] == "Registrado como presentado el 15/04/2026."
    assert "casilla 71: -700.00" in m.notes[1]
    year.buy(date(2026, 3, 20), "Z9", "Otros gastos", 100)          # llega tarde una factura del primer trimestre
    year.day = date(2027, 1, 10)
    assert any(n.startswith("ATENCIÓN") for n in year.tax.quarter(ADMIN, 2026, 1)[0].notes)
    year.tax.remove_filing(ADMIN, "303", 2026, 1)
    assert model(year, "303", 2, "110") == [819]
    year.tax.register_filing(ADMIN, "303", 2026, 4, date(2027, 1, 9), refund=True)
    assert year.tax.quarter(ADMIN, 2027, 1)[0].get("110") == 105     # lo compensado antes sigue pendiente


def test_declaraciones_no_validas_y_permisos(year):
    for args in (("303", 2026, 1, date(2026, 3, 31)), ("303", 2026, 1, date(2027, 2, 1)),
                 ("390", 2026, 1, date(2027, 1, 5)), ("303", 2026, 0, date(2027, 1, 5)),
                 ("111", 2026, 1, date(2026, 4, 5)), ("999", 2026, 1, date(2026, 4, 5))):
        with pytest.raises(ValidationError):
            year.tax.register_filing(ADMIN, *args)
    with pytest.raises(ValidationError, match="cuarto trimestre"):
        year.tax.register_filing(ADMIN, "303", 2026, 1, date(2026, 4, 5), refund=True)
    for call in (lambda: year.tax.quarter(SELLER, 2026, 1), lambda: year.tax.book(SELLER, "ventas", 2026),
                 lambda: year.tax.set_parameter(SELLER, "instalment_pct", date(2026, 1, 1), 1),
                 lambda: year.tax.register_filing(SELLER, "303", 2026, 1, date(2026, 4, 5))):
        with pytest.raises(PermissionDenied):
            call()
    assert year.tax.pending(SELLER) == []


def test_calendario_y_avisos(year):
    assert [(d.model, d.quarter) for d in year.tax.calendar(ADMIN, 2026)] == [
        ("130", 1), ("303", 1), ("115", 2), ("130", 2), ("303", 2), ("130", 3), ("303", 3), ("130", 4), ("303", 4),
        ("390", 0), ("347", 0)]
    year.day = date(2027, 1, 17)                                     # vencen el lunes 1 de febrero
    assert [d.model for d in year.tax.pending(ADMIN)] == ["130", "303", "390"]
    year.tax.register_filing(ADMIN, "390", 2026, 0, date(2027, 1, 15))
    assert [d.model for d in year.tax.pending(ADMIN)] == ["130", "303"]
    year.day = date(2026, 4, 5)
    assert [(d.model, d.quarter) for d in year.tax.pending(ADMIN)] == [("130", 1), ("303", 1)]


def test_cambiar_un_parametro_no_altera_lo_anterior(year):
    before = [model(year, "130", q, "19") for q in (1, 2)]
    year.tax.set_parameter(ADMIN, "instalment_pct", date(2026, 7, 1), "10")
    assert [model(year, "130", q, "19") for q in (1, 2)] == before
    assert model(year, "130", 3, "04") == [D("323.08")]
    with year.f() as uow:
        assert get_param(uow, "simplified_invoice_max", date(2026, 1, 1)) == 400
    year.tax.set_parameter(ADMIN, "vat_annual", date(2027, 1, 1), 1)
    assert ("303", 0) in [(d.model, d.quarter) for d in year.tax.calendar(ADMIN, 2027)]
    assert ("303", 0) not in [(d.model, d.quarter) for d in year.tax.calendar(ADMIN, 2026)]
