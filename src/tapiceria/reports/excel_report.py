"""Exportación de un `Report` a Excel (.xlsx) con openpyxl (MIT)."""
from __future__ import annotations

import re
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.properties import PageSetupProperties

from ..domain.reports import Report, format_cell

NUMBER_FORMATS = {"money": '#,##0.00 "€"', "qty": "#,##0.###", "date": "dd/mm/yyyy", "int": "0"}
_BAD_SHEET_CHARS = re.compile(r"[\\/*?:\[\]]")


def _safe_text(cell, value) -> None:
    """Escribe texto sin permitir que Excel lo interprete como fórmula (inyección de fórmulas
    con nombres de cliente como «=HYPERLINK(...)»)."""
    cell.value = value
    if isinstance(value, str):
        cell.data_type = "s"


def build_report_xlsx(report: Report, company: dict, path: str | Path) -> Path:
    path = Path(path)
    wb = Workbook()
    ws = wb.active
    ws.title = _BAD_SHEET_CHARS.sub("-", report.title)[:31] or "Informe"

    name = company.get("company_name") or "Tapicería"
    ws["A1"] = name
    ws["A1"].font = Font(bold=True, size=11)
    ws["A2"] = report.title
    ws["A2"].font = Font(bold=True, size=14)
    ws["A3"] = report.subtitle
    if report.generated_on:
        ws["A4"] = f"Generado el {report.generated_on:%d/%m/%Y}"
        ws["A4"].font = Font(italic=True, color="666666")

    header_row = 6
    thin = Side(style="thin", color="999999")
    fill = PatternFill("solid", fgColor="E6E6E6")
    cols = report.columns
    for j, c in enumerate(cols, start=1):
        cell = ws.cell(row=header_row, column=j, value=c.header)
        cell.font = Font(bold=True)
        cell.fill = fill
        cell.border = Border(bottom=thin)
        cell.alignment = Alignment(horizontal="right" if c.numeric else "left", wrap_text=True,
                                   vertical="center")

    def put(row_idx: int, values, bold: bool = False, top_border: bool = False) -> None:
        for j, (c, v) in enumerate(zip(cols, values), start=1):
            cell = ws.cell(row=row_idx, column=j)
            if c.kind == "text" or v is None:
                _safe_text(cell, v)
            elif isinstance(v, (date, datetime)):
                cell.value = v
            else:
                cell.value = float(v) if isinstance(v, Decimal) else v
            if c.kind in NUMBER_FORMATS and v is not None:
                cell.number_format = NUMBER_FORMATS[c.kind]
            cell.alignment = Alignment(horizontal="right" if c.numeric else "left",
                                       vertical="top", wrap_text=c.kind == "text")
            if bold:
                cell.font = Font(bold=True)
                cell.fill = PatternFill("solid", fgColor="F0F0F0")
            if top_border:
                cell.border = Border(top=Side(style="medium"))

    r = header_row + 1
    for row in report.rows:
        put(r, row)
        r += 1
    last_data = r - 1
    if report.totals is not None:
        put(r, report.totals, bold=True, top_border=True)
        r += 1
    if report.summary:
        r += 1
        for label, text in report.summary:
            ws.cell(row=r, column=1, value=label).font = Font(bold=True)
            if text:
                _safe_text(ws.cell(row=r, column=2), text)
            r += 1

    # anchos: según el contenido más largo de cada columna (acotado)
    for j, c in enumerate(cols, start=1):
        texts = [c.header] + [format_cell(c.kind, row[j - 1]) for row in report.rows]
        if report.totals is not None:
            texts.append(format_cell(c.kind, report.totals[j - 1]))
        ws.column_dimensions[get_column_letter(j)].width = min(max(len(t) for t in texts) + 3, 55)

    ws.freeze_panes = ws.cell(row=header_row + 1, column=1)
    if report.rows:
        ws.auto_filter.ref = f"A{header_row}:{get_column_letter(len(cols))}{last_data}"
    ws.page_setup.orientation = "landscape"
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 0
    ws.sheet_properties.pageSetUpPr = PageSetupProperties(fitToPage=True)
    ws.print_title_rows = f"{header_row}:{header_row}"
    wb.save(path)
    return path
