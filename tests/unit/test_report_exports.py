from datetime import date
from decimal import Decimal as D

import pytest
from openpyxl import load_workbook

from tapiceria.domain.reports import (AGING_BUCKETS, Column, Report, aging_bucket, fmt_money,
                                      fmt_qty, format_cell, month_label)
from tapiceria.reports.excel_report import build_report_xlsx
from tapiceria.reports.pdf_report import build_report_pdf

COMPANY = {"company_name": "Tapicería Lola", "company_tax_id": "B82846825"}


def sample(rows=None, totals=True):
    cols = [Column("Fecha", "date"), Column("Cliente", "text", 3), Column("Cant.", "qty"),
            Column("Docs", "int"), Column("Importe", "money")]
    rows = rows if rows is not None else [
        (date(2026, 3, 1), "Ana Gómez", D("2.5"), 1, D("1234.50")),
        (date(2026, 3, 2), "Berta & Hijos <SL>", D("10"), 2, D("-20.00"))]
    return Report("Informe de prueba: ventas/2026", "Del 01/03/2026 al 31/03/2026", cols, rows,
                  ("TOTAL", None, None, 3, D("1214.50")) if totals else None,
                  [("Antigüedad", ""), ("Al corriente", "10,00 €")], date(2026, 3, 31))


# ---- formatos ----
def test_formatos_espanoles():
    assert fmt_money(D("1234567.8")) == "1.234.567,80 €"
    assert fmt_money(D("-5")) == "-5,00 €"
    assert fmt_qty(D("1234.5")) == "1.234,5"
    assert fmt_qty(D("0.000")) == "0"
    assert format_cell("date", date(2026, 3, 1)) == "01/03/2026"
    assert format_cell("money", None) == "" and format_cell("int", 7) == "7"
    assert month_label(date(2026, 3, 15)) == "Marzo 2026"


@pytest.mark.parametrize("days,bucket", [(-5, 0), (0, 0), (1, 1), (30, 1), (31, 2), (60, 2),
                                         (61, 3), (90, 3), (91, 4), (400, 4)])
def test_tramos_de_antiguedad(days, bucket):
    assert aging_bucket(days) == AGING_BUCKETS[bucket]


def test_nombre_de_fichero_sugerido():
    assert sample().filename_stem == "informe_de_prueba_ventas_2026"


# ---- PDF ----
def test_pdf_valido(tmp_path):
    out = build_report_pdf(sample(), COMPANY, tmp_path / "r.pdf")
    data = out.read_bytes()
    assert data.startswith(b"%PDF") and len(data) > 1500


def test_pdf_sin_datos_y_sin_totales(tmp_path):
    assert build_report_pdf(sample(rows=[], totals=False), COMPANY, tmp_path / "v.pdf").stat().st_size > 800


def test_pdf_paginado_con_muchas_filas(tmp_path):
    rows = [(date(2026, 3, 1), f"Cliente {i}", D(i), i, D(i) * 3) for i in range(400)]
    out = build_report_pdf(sample(rows=rows), COMPANY, tmp_path / "big.pdf")
    pages = out.read_bytes().count(b"/Type /Page\n") or out.read_bytes().count(b"/Type /Page")
    assert pages > 3          # varias páginas (apaisado, ~25-30 filas por página)


def test_pdf_escapa_texto_con_marcado(tmp_path):
    rep = sample(rows=[(date(2026, 3, 1), "<b>Peligro</b> & <i>", D(1), 1, D(1))])
    assert build_report_pdf(rep, COMPANY, tmp_path / "e.pdf").stat().st_size > 800


# ---- Excel ----
def test_excel_contenido_y_formatos(tmp_path):
    out = build_report_xlsx(sample(), COMPANY, tmp_path / "r.xlsx")
    ws = load_workbook(out).active
    assert ws.title == "Informe de prueba- ventas-2026"          # sin caracteres prohibidos
    assert [c.value for c in ws[6]] == ["Fecha", "Cliente", "Cant.", "Docs", "Importe"]
    assert ws["A7"].value.date() == date(2026, 3, 1) and ws["A7"].number_format == "dd/mm/yyyy"
    assert ws["B8"].value == "Berta & Hijos <SL>"
    assert ws["C7"].value == 2.5 and ws["D8"].value == 2
    assert ws["E7"].value == 1234.5 and "€" in ws["E7"].number_format
    assert ws["E8"].value == -20
    assert ws["A9"].value == "TOTAL" and ws["E9"].value == 1214.5 and ws["A9"].font.bold
    assert ws.freeze_panes == "A7" and ws.auto_filter.ref == "A6:E8"
    assert ws["A11"].value == "Antigüedad" and ws["B12"].value == "10,00 €"


def test_excel_no_interpreta_texto_como_formula(tmp_path):
    rep = sample(rows=[(date(2026, 3, 1), '=HYPERLINK("http://malo","clic")', D(1), 1, D(1)),
                       (date(2026, 3, 1), "+SUMA(1;1)", D(1), 1, D(1))])
    ws = load_workbook(build_report_xlsx(rep, COMPANY, tmp_path / "f.xlsx")).active
    assert ws["B7"].data_type == "s" and ws["B7"].value.startswith("=HYPERLINK")
    assert ws["B8"].data_type == "s"


def test_excel_vacio_y_sin_totales(tmp_path):
    ws = load_workbook(build_report_xlsx(sample(rows=[], totals=False), COMPANY,
                                         tmp_path / "v.xlsx")).active
    assert ws.max_row >= 6 and ws.auto_filter.ref in (None, "")
