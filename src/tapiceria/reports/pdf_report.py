"""Exportación de un `Report` a PDF (ReportLab, BSD). Apaisado, con cabeceras repetidas y
numeración de páginas «Página x de y»."""
from __future__ import annotations

from pathlib import Path
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.enums import TA_RIGHT
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.pdfgen import canvas
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from ..domain.reports import Report, format_cell


class _NumberedCanvas(canvas.Canvas):
    """Lienzo que conoce el total de páginas para pintar «Página x de y»."""

    def __init__(self, *args, footer: str = "", **kwargs):
        super().__init__(*args, **kwargs)
        self._saved: list[dict] = []
        self._footer = footer

    def showPage(self):
        self._saved.append(dict(self.__dict__))
        self._startPage()

    def save(self):
        total = len(self._saved)
        for state in self._saved:
            self.__dict__.update(state)
            self.setFont("Helvetica", 8)
            self.setFillColor(colors.grey)
            w, _h = self._pagesize
            self.drawString(14 * mm, 9 * mm, self._footer)
            self.drawRightString(w - 14 * mm, 9 * mm, f"Página {self._pageNumber} de {total}")
            super().showPage()
        super().save()


def build_report_pdf(report: Report, company: dict, path: str | Path) -> Path:
    path = Path(path)
    styles = getSampleStyleSheet()
    cell = ParagraphStyle("cell", parent=styles["Normal"], fontSize=8, leading=9.5)
    cell_r = ParagraphStyle("cell_r", parent=cell, alignment=TA_RIGHT)
    head = ParagraphStyle("head", parent=cell, fontName="Helvetica-Bold", textColor=colors.black)
    head_r = ParagraphStyle("head_r", parent=head, alignment=TA_RIGHT)
    bold_r = ParagraphStyle("bold_r", parent=cell_r, fontName="Helvetica-Bold")
    bold = ParagraphStyle("bold", parent=cell, fontName="Helvetica-Bold")

    page = landscape(A4)
    margin = 14 * mm
    doc = SimpleDocTemplate(str(path), pagesize=page, leftMargin=margin, rightMargin=margin,
                            topMargin=14 * mm, bottomMargin=16 * mm, title=report.title,
                            author=company.get("company_name") or "Tapicería")
    story = []
    name = company.get("company_name") or "Tapicería"
    story.append(Paragraph(f"<b>{escape(name)}</b>"
                           + (f" · {escape(company['company_tax_id'])}" if company.get("company_tax_id") else ""),
                           styles["Normal"]))
    story.append(Paragraph(escape(report.title), styles["Title"]))
    story.append(Paragraph(escape(report.subtitle), styles["Normal"]))
    story.append(Spacer(1, 5 * mm))

    cols = report.columns
    avail = page[0] - 2 * margin
    weights = [c.width for c in cols]
    widths = [avail * w / sum(weights) for w in weights]

    def para(kind_numeric: bool, text: str, bold_style: bool = False):
        style = (bold_r if kind_numeric else bold) if bold_style else (cell_r if kind_numeric else cell)
        return Paragraph(escape(text), style)

    data = [[Paragraph(escape(c.header), head_r if c.numeric else head) for c in cols]]
    for row in report.rows:
        data.append([para(c.numeric, format_cell(c.kind, v)) for c, v in zip(cols, row)])
    if not report.rows:
        data.append([Paragraph("Sin datos para los criterios seleccionados.", cell)]
                    + [""] * (len(cols) - 1))
    if report.totals is not None:
        data.append([para(c.numeric, format_cell(c.kind, v), True)
                     for c, v in zip(cols, report.totals)])
    table = Table(data, colWidths=widths, repeatRows=1)
    style = [
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#e6e6e6")),
        ("LINEBELOW", (0, 0), (-1, 0), 0.6, colors.grey),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LINEBELOW", (0, 1), (-1, -1), 0.25, colors.HexColor("#dddddd")),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f7f7f7")]),
        ("TOPPADDING", (0, 0), (-1, -1), 2), ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
    ]
    if not report.rows:
        style.append(("SPAN", (0, 1), (-1, 1)))
    if report.totals is not None:
        style += [("LINEABOVE", (0, -1), (-1, -1), 0.8, colors.black),
                  ("BACKGROUND", (0, -1), (-1, -1), colors.HexColor("#ececec"))]
    table.setStyle(TableStyle(style))
    story.append(table)

    if report.summary:
        story.append(Spacer(1, 6 * mm))
        for label, text in report.summary:
            line = f"<b>{escape(label)}</b>" + (f": {escape(text)}" if text else "")
            story.append(Paragraph(line, styles["Normal"]))
    footer = f"{name} · generado el {report.generated_on:%d/%m/%Y}" if report.generated_on else name
    doc.build(story, canvasmaker=lambda *a, **k: _NumberedCanvas(*a, footer=footer, **k))
    return path
