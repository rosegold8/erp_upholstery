"""GAS-01 a GAS-05: cálculos y validaciones de gastos, con importes resueltos a mano."""
import io
from datetime import date
from decimal import Decimal as D

import pytest
from PIL import Image

from tapiceria.core import permissions
from tapiceria.core.errors import PermissionDenied, ValidationError
from tapiceria.core.models import User
from tapiceria.domain.attachments import detect_mime, safe_filename
from tapiceria.domain.expenses import (ExpenseLine, FixedAsset, SupplierInvoice, clean_expense, number_key)
from tapiceria.services.attachments import prepare
from tapiceria.services.expenses import ExpensesService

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


@pytest.mark.parametrize("change, message", [
    (dict(supplier_id=0), "proveedor"), (dict(number=" "), "número de la factura"),
    (dict(lines=[]), "al menos una línea"), (dict(invoice_date=date(2026, 3, 11)), "futuras"),
    (dict(posted_on=date(2026, 3, 9)), "anterior a la de la factura"),
    (dict(due_date=date(2026, 3, 9)), "vencimiento"), (dict(withholding_pct=D(101)), "retención"),
    (dict(lines=[ExpenseLine(0, D(1))]), "categoría"), (dict(lines=[ExpenseLine(1, D(0))]), "distinta de cero"),
    (dict(lines=[ExpenseLine(1, D(1), D(5))]), "IVA debe ser"),
    (dict(lines=[ExpenseLine(1, D(1), vat_pct=D(-1))]), "entre 0 y 100"),
    (dict(lines=[ExpenseLine(1, D(1), asset_start=TODAY)]), "porcentaje anual"),
    (dict(lines=[ExpenseLine(1, D(-1), asset_start=TODAY, asset_pct=D(10))]), "inversión"),
])
def test_mensajes_de_validacion(change, message):
    with pytest.raises(ValidationError, match=message):
        invoice(ExpenseLine(1, D(100)), **change)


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


def test_adjuntos_no_admitidos():
    with pytest.raises(ValidationError, match="PDF, JPG o PNG"):
        detect_mime(b"MZ programa")
    with pytest.raises(ValidationError, match="dañada"):
        prepare("a.jpg", b"\xff\xd8\xff roto")
    with pytest.raises(ValidationError, match="5 MB"):
        prepare("a.pdf", b"%PDF-" + b"x" * (5 * 1024 * 1024))
    assert safe_filename("../../factura.exe", "application/pdf") == "factura.pdf"
    assert safe_filename('a:b?.pdf', "application/pdf") == "a_b_.pdf"


@pytest.mark.parametrize("role", [permissions.VENDEDOR, permissions.ALMACEN])
def test_permisos_en_el_servicio(role):
    svc, user = ExpensesService(lambda: pytest.fail("no debe abrir la base")), User(2, "u", "U", role)
    for call in (lambda: svc.search(user), lambda: svc.get(user, 1), lambda: svc.save(user, SupplierInvoice()),
                 lambda: svc.void(user, 1, "x"), lambda: svc.document(user, 1), lambda: svc.documents(user, 1),
                 lambda: svc.add_document(user, 1, "a", b""), lambda: svc.delete_document(user, 1),
                 lambda: svc.categories(user), lambda: svc.save_category(user, None)):
        with pytest.raises(PermissionDenied):
            call()
