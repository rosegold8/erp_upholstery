"""GAS-01 a GAS-05: cálculos y validaciones de gastos, con importes resueltos a mano."""
import io
from datetime import date
from decimal import Decimal as D

import pytest
from PIL import Image

from tapiceria.core.errors import ValidationError
from tapiceria.domain.expenses import (ExpenseLine, FixedAsset, SupplierInvoice, clean_expense, number_key)
from tapiceria.services.attachments import prepare

TODAY = date(2026, 3, 10)


def invoice(*lines, **kw):
    data = dict(supplier_id=1, number="F-1", invoice_date=TODAY, lines=list(lines))
    return clean_expense(SupplierInvoice(**{**data, **kw}), TODAY)


def test_bases_y_cuotas_por_tipo():
    i = invoice(ExpenseLine(1, D("400"), D(21)), ExpenseLine(1, D("33.33"), D(10)))
    assert [ln.vat for ln in i.lines] == [D("84.00"), D("3.33")]
    assert (i.subtotal, i.vat_total, i.total, i.payable) == (D("433.33"), D("87.33"), D("520.66"), D("520.66"))


def test_porcentaje_deducible():
    # Luz: 100 € + 21 €. Se deduce el 30 % del IVA (6,30) y el 30 % de lo demás (100 + 14,70)
    ln = invoice(ExpenseLine(1, D(100), D(21), vat_pct=D(30), expense_pct=D(30))).lines[0]
    assert (ln.deductible_vat, ln.cost, ln.deductible_expense) == (D("6.30"), D("114.70"), D("34.41"))


def test_alquiler_con_retencion():
    # 500 + 105 de IVA - 95 de retención (19 %) = 510 a pagar
    i = invoice(ExpenseLine(1, D(500), D(21)), withholding_pct=D(19))
    assert (i.total, i.withholding_total, i.payable) == (D("605.00"), D("95.00"), D("510.00"))


def test_un_recibo_no_deduce_iva():
    i = invoice(ExpenseLine(1, D(10), D(21)), kind="recibo", number="")
    assert i.number is None and i.lines[0].deductible_vat == 0 and i.lines[0].cost == D("12.10")


def test_la_cuota_impresa_admite_el_redondeo_del_proveedor():
    assert invoice(ExpenseLine(1, D("99.99"), D(21), D("20.98"))).vat_total == D("20.98")
    with pytest.raises(ValidationError, match="Línea 1: la cuota.*21"):
        invoice(ExpenseLine(1, D(100), D(21), D(10)))
    with pytest.raises(ValidationError, match="la cuota"):
        invoice(ExpenseLine(1, D(100), D(0), D("0.05")))


def test_abono_en_negativo():
    assert invoice(ExpenseLine(1, D(-100), D(21))).total == D("-121.00")


def test_numero_normalizado():
    assert number_key(" f 12/ab") == number_key("F12/AB") == "F12/AB" and number_key("  ") is None


def test_amortizacion_prorrateada_por_dias():
    # 1.460 € al 10 % son 146 € al año: 0,40 € al día en 2027. Del 1 de julio al 31 de diciembre, 184 días
    a = FixedAsset("Máquina de coser", "Máquinas SL", "M-1", date(2027, 7, 1), D(10), D("1460"))
    assert a.accumulated(date(2027, 6, 30)) == 0
    assert a.in_period(date(2027, 1, 1), date(2027, 12, 31)) == D("73.60")
    assert a.in_period(date(2028, 1, 1), date(2028, 12, 31)) == D("146.00")       # bisiesto: el año entero
    assert a.accumulated(date(2050, 1, 1)) == D("1460")                           # nunca más que su valor
    line = invoice(ExpenseLine(1, D(1460), asset_start=TODAY, asset_pct=D(10))).lines[0]
    assert line.deductible_expense == 0                                            # solo por amortización


def test_las_fotos_se_reducen_y_el_pdf_se_guarda_igual():
    out = io.BytesIO()
    Image.new("RGB", (4000, 3000), "white").save(out, "PNG")
    name, mime, data = prepare(r"C:\fotos\luz.PNG", out.getvalue())
    assert (name, mime) == ("luz.jpg", "image/jpeg")
    assert Image.open(io.BytesIO(data)).size == (1600, 1200)
    assert prepare("a.pdf", b"%PDF-1.4 x") == ("a.pdf", "application/pdf", b"%PDF-1.4 x")
