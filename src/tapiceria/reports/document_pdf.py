"""PDF de presupuesto / pedido / factura con ReportLab (BSD)."""
from __future__ import annotations

import io
from pathlib import Path
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Image, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from ..domain.sales import FISCAL_TYPES, SalesDocument
from ..domain.tax import compute_totals


QR_SIDE = 35 * mm       # hueco para el código QR de Veri*Factu, arriba en la factura


def money(d) -> str:
    return f"{d:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".") + " €"


def qty(d) -> str:
    return (f"{d:.3f}".rstrip("0").rstrip(".") or "0").replace(".", ",")


def _logo(png: bytes) -> Image:
    """Logotipo ajustado a 50 × 25 mm sin deformarlo."""
    img = Image(io.BytesIO(png))
    scale = min(50 * mm / img.imageWidth, 25 * mm / img.imageHeight)
    img.drawWidth, img.drawHeight = img.imageWidth * scale, img.imageHeight * scale
    img.hAlign = "RIGHT"
    return img


def build_document_pdf(doc: SalesDocument, company: dict, path: str | Path) -> Path:
    path = Path(path)
    styles = getSampleStyleSheet()
    small = ParagraphStyle("small", parent=styles["Normal"], fontSize=8.5, leading=11)
    title = ParagraphStyle("t", parent=styles["Title"], alignment=0, fontSize=18)
    pdf = SimpleDocTemplate(str(path), pagesize=A4, leftMargin=18 * mm, rightMargin=18 * mm,
                            topMargin=16 * mm, bottomMargin=16 * mm,
                            title=f"{doc.label} {doc.display_number}")
    story = []
    head = [Paragraph(f"<b>{escape(company.get('company_name') or 'Tapicería')}</b>", styles["Heading3"])]
    if company.get("company_tax_id"):
        head.append(Paragraph(f"NIF: {escape(company['company_tax_id'])}", small))
    for k in ("company_address", "company_place", "company_phone", "company_email"):
        if company.get(k):
            head.append(Paragraph(escape(company[k]), small))
    logo = _logo(company["company_logo"]) if company.get("company_logo") else ""
    qr = QR_SIDE + 4 * mm if doc.doc_type in FISCAL_TYPES else 0
    story.append(Table([[head, "", logo]] if qr else [[head, logo]],
                       colWidths=[119 * mm - qr] + ([qr] if qr else []) + [55 * mm],
                       rowHeights=[QR_SIDE] if qr else None,
                       style=[("VALIGN", (0, 0), (-1, -1), "TOP"),
                              ("ALIGN", (-1, 0), (-1, 0), "RIGHT"),
                              ("LEFTPADDING", (0, 0), (0, 0), 0),
                              ("RIGHTPADDING", (-1, 0), (-1, 0), 0)]))
    story.append(Spacer(1, 6 * mm))
    story.append(Paragraph(f"{doc.label.upper()} {doc.display_number}", title))
    info = []
    if doc.issue_date:
        info.append(f"Fecha: {doc.issue_date:%d/%m/%Y}")
    if doc.due_date:
        info.append(f"Vencimiento: {doc.due_date:%d/%m/%Y}")
    if doc.status == "anulado" and doc.doc_type not in FISCAL_TYPES:   # una factura no cambia
        info.append("<b>ANULADO</b>")
    if info:
        story.append(Paragraph(" &nbsp;·&nbsp; ".join(info), styles["Normal"]))
    story.append(Spacer(1, 5 * mm))
    cust = f"<b>Cliente:</b> {escape(doc.customer_name or '')}"
    if doc.customer_tax_id:
        cust += f"<br/>NIF/CIF: {escape(doc.customer_tax_id)}"
    if doc.recipient:
        for text in (doc.recipient.address, doc.recipient.place):
            if text:
                cust += f"<br/>{escape(text)}"
    story.append(Paragraph(cust, styles["Normal"]))
    story.append(Spacer(1, 5 * mm))

    rows = [["Descripción", "Cant.", "Precio", "Dto.", "IVA", "Importe"]]
    sign = -1 if doc.doc_type == "rectificativa" else 1      # las rectificativas restan
    for ln in doc.lines:
        rows.append([Paragraph(escape(ln.description), small), qty(sign * ln.quantity), money(ln.unit_price),
                     f"{ln.discount_pct:.0f} %" if ln.discount_pct else "",
                     f"{ln.vat_rate:.0f} %", money(sign * ln.line_subtotal)])
    table = Table(rows, colWidths=[78 * mm, 18 * mm, 24 * mm, 14 * mm, 14 * mm, 26 * mm],
                  repeatRows=1)
    table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#e8e8e8")),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("FONTSIZE", (0, 0), (-1, -1), 8.5),
        ("ALIGN", (1, 0), (-1, -1), "RIGHT"),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LINEBELOW", (0, 0), (-1, -1), 0.25, colors.lightgrey),
    ]))
    story += [table, Spacer(1, 6 * mm)]

    t = compute_totals(doc.lines)
    brk = [["Base imponible", "Tipo IVA", "Cuota IVA"]]
    for rate, (base, vat) in t.breakdown.items():
        brk.append([money(sign * base), f"{rate:.0f} %", money(sign * vat)])
    b = Table(brk, colWidths=[35 * mm, 25 * mm, 30 * mm])
    b.setStyle(TableStyle([("FONTSIZE", (0, 0), (-1, -1), 8.5), ("ALIGN", (0, 0), (-1, -1), "RIGHT"),
                           ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                           ("LINEBELOW", (0, 0), (-1, 0), 0.5, colors.grey)]))
    tot = Table([["Subtotal", money(sign * t.subtotal)], ["IVA", money(sign * t.vat_total)],
                 ["TOTAL", money(sign * t.total)]], colWidths=[28 * mm, 32 * mm])
    tot.setStyle(TableStyle([("ALIGN", (1, 0), (1, -1), "RIGHT"),
                             ("FONTNAME", (0, 2), (-1, 2), "Helvetica-Bold"),
                             ("FONTSIZE", (0, 2), (-1, 2), 11),
                             ("LINEABOVE", (0, 2), (-1, 2), 0.75, colors.black)]))
    story.append(Table([[b, tot]], colWidths=[100 * mm, 70 * mm],
                       style=[("VALIGN", (0, 0), (-1, -1), "TOP")]))
    if doc.notes:
        story += [Spacer(1, 6 * mm), Paragraph(f"<b>Notas:</b> {escape(doc.notes)}", small)]
    pdf.build(story)
    return path
