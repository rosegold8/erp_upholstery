from decimal import Decimal as D

import pytest

from tapiceria.core.errors import ValidationError
from tapiceria.domain.sales import DocLine, SalesDocument, clean_document, clean_line
from tapiceria.domain.tax import compute_totals, line_amounts, round2


@pytest.mark.parametrize("qty,price,disc,vat,base,cuota", [
    ("3", "10.00", "0", "21", "30.00", "6.30"),
    ("1", "100.00", "0", "21", "100.00", "21.00"),
    ("2", "50.00", "15", "21", "85.00", "17.85"),     # con descuento
    ("0.333", "10.00", "0", "21", "3.33", "0.70"),    # 0,6993 -> 0,70
    ("1", "0.05", "0", "10", "0.05", "0.01"),         # 0,005 -> 0,01 (mitad hacia arriba)
    ("1", "0.04", "0", "10", "0.04", "0.00"),         # 0,004 -> 0,00
    ("1", "19.99", "0", "4", "19.99", "0.80"),        # 0,7996 -> 0,80
    ("5", "12.00", "100", "21", "0.00", "0.00"),      # 100 % de descuento
    ("1", "10.00", "0", "0", "10.00", "0.00"),        # exento
])
def test_line_amounts(qty, price, disc, vat, base, cuota):
    assert line_amounts(D(qty), D(price), D(disc), D(vat)) == (D(base), D(cuota))


def test_round2_half_up():
    assert round2(D("2.675")) == D("2.68")
    assert round2(D("-2.675")) == D("-2.68")   # ROUND_HALF_UP simétrico (se aleja de cero)
    assert round2(D("1.004")) == D("1.00")


def test_totales_y_desglose_por_tipo():
    lines = [clean_line(DocLine("A", D("2"), D("100"), vat_rate=D("21")), 1),
             clean_line(DocLine("B", D("1"), D("50"), vat_rate=D("10")), 2),
             clean_line(DocLine("C", D("1"), D("30"), vat_rate=D("21")), 3)]
    t = compute_totals(lines)
    assert (t.subtotal, t.vat_total, t.total) == (D("280.00"), D("53.30"), D("333.30"))
    assert t.breakdown == {D("10"): (D("50.00"), D("5.00")),
                           D("21"): (D("230.00"), D("48.30"))}
    assert sum(b for b, _ in t.breakdown.values()) == t.subtotal
    assert sum(v for _, v in t.breakdown.values()) == t.vat_total


def test_criterio_de_redondeo_por_linea():
    """Tres líneas de 0,05 € con IVA 10 %: cada cuota 0,01 -> 0,03 (no 0,02)."""
    lines = [clean_line(DocLine("x", D("1"), D("0.05"), vat_rate=D("10")), i) for i in (1, 2, 3)]
    t = compute_totals(lines)
    assert (t.subtotal, t.vat_total, t.total) == (D("0.15"), D("0.03"), D("0.18"))


def test_documento_vacio_tiene_totales_cero():
    t = compute_totals([])
    assert (t.subtotal, t.vat_total, t.total, t.breakdown) == (0, 0, 0, {})


def test_clean_document_recalcula_ignorando_importes_enviados():
    ln = DocLine("Tela", D("2"), D("10"), vat_rate=D("21"), line_subtotal=D("999"), line_vat=D("9"))
    doc = clean_document(SalesDocument(customer_id=1, lines=[ln], total=D("1")))
    assert (doc.lines[0].line_subtotal, doc.lines[0].line_vat) == (D("20.00"), D("4.20"))
    assert (doc.subtotal, doc.vat_total, doc.total) == (D("20.00"), D("4.20"), D("24.20"))


@pytest.mark.parametrize("kw,msg", [
    (dict(description=" "), "descripción"),
    (dict(quantity=D("0")), "mayor que cero"),
    (dict(quantity=D("-1")), "mayor que cero"),
    (dict(unit_price=D("-1")), "negativo"),
    (dict(discount_pct=D("101")), "grande|entre 0 y 100"),
    (dict(discount_pct=D("-5")), "entre 0 y 100"),
    (dict(vat_rate=D("7")), "IVA"),
    (dict(quantity="abc"), "número"),
])
def test_validacion_de_lineas(kw, msg):
    base = dict(description="x", quantity=D("1"), unit_price=D("1"), vat_rate=D("21"))
    base.update(kw)
    with pytest.raises(ValidationError, match=msg):
        clean_line(DocLine(**base), 3)


def test_error_indica_el_numero_de_linea():
    with pytest.raises(ValidationError, match="Línea 3"):
        clean_line(DocLine(description=""), 3)


def test_documento_sin_cliente():
    with pytest.raises(ValidationError, match="cliente"):
        clean_document(SalesDocument(customer_id=0))
