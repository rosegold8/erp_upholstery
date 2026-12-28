"""PDF de presupuesto / pedido / factura con ReportLab (BSD).

Diseño: bandas crema arriba y abajo, tabla mostaza y letra monoespaciada. La primera página lleva los datos
fiscales; las siguientes, una cabecera breve. Los textos largos bajan de línea y empujan la tabla.
"""
from __future__ import annotations

import io
from pathlib import Path
from xml.sax.saxutils import escape

from reportlab.lib.colors import HexColor, white
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.lib.utils import ImageReader, simpleSplit
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen.canvas import Canvas
from reportlab.platypus import (
    BaseDocTemplate,
    Frame,
    KeepTogether,
    NextPageTemplate,
    PageTemplate,
    Paragraph,
    Spacer,
    Table,
)

from ..domain.sales import FISCAL_TYPES, SalesDocument
from ..domain.tax import compute_totals

FONTS = Path(__file__).parent / "fonts"
HEAD, TEXT, BOLD = "ChivoMono-ExtraBold", "IBMPlexMono-Regular", "IBMPlexMono-Bold"
CHAR = 0.6              # ancho de cada letra respecto a su tamaño; igual en las tres fuentes
CREAM, GOLD, BLACK = HexColor("#faf7f0"), HexColor("#ffc95f"), HexColor("#111111")

WIDTH, HEIGHT = A4
LEFT, RIGHT = 20.5 * mm, WIDTH - 20.5 * mm
QR_SIDE = 35 * mm       # hueco centrado para el código QR de Veri*Factu, bajo el título de la factura
SIDE = 62 * mm          # ancho de los datos del destinatario: no invaden el hueco del QR
FOOTER = 21 * mm
COLUMNS = (74 * mm, 23 * mm, 26 * mm, 16 * mm, 30 * mm)


def money(d) -> str:
    return f"{d:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".") + " €"


def qty(d) -> str:
    return (f"{d:.3f}".rstrip("0").rstrip(".") or "0").replace(".", ",")


def _register_fonts() -> None:
    for name in (HEAD, TEXT, BOLD):
        if name not in pdfmetrics.getRegisteredFontNames():
            pdfmetrics.registerFont(TTFont(name, str(FONTS / f"{name}.ttf")))


def _fit(text: str, width: float, size: float) -> float:
    """Tamaño de letra, como mucho `size`, con el que el texto cabe en una línea."""
    return min(size, width / (CHAR * max(len(text), 1)))


def _paragraph(text: str, size: float = 9, font: str = TEXT, align: int = 0) -> Paragraph:
    return Paragraph(text, ParagraphStyle("p", fontName=font, fontSize=size, leading=size * 1.35,
                                          textColor=BLACK, alignment=align))


def _amount(d, width: float, size: float = 9, font: str = TEXT) -> Paragraph:
    text = money(d)
    return _paragraph(text.replace(" ", "\u00a0"), _fit(text, width, size), font, align=2)


def _put(c: Canvas, x: float, y: float, text: str, font: str = TEXT, size: float = 9, align: str = "left",
         spacing: float = 0) -> None:
    width = pdfmetrics.stringWidth(text, font, size) + spacing * (len(text) - 1)
    x -= {"left": 0, "right": width, "center": width / 2}[align]
    out = c.beginText(x, y)
    out.setFont(font, size)
    out.setFillColor(BLACK)
    out.setCharSpace(spacing)
    out.textOut(text)
    out.setCharSpace(0)
    c.drawText(out)


class _NumberedCanvas(Canvas):
    """Escribe «Página 1 de 2» cuando hay más de una."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._saved: list[dict] = []

    def showPage(self):
        self._saved.append(dict(self.__dict__))
        self._startPage()

    def save(self):
        total = len(self._saved)
        for state in self._saved:
            self.__dict__.update(state)
            if total > 1:
                _put(self, RIGHT, FOOTER + 3 * mm, f"Página {self._pageNumber} de {total}", size=7.5,
                     align="right")
            super().showPage()
        super().save()


class _Layout:
    """Lo que se dibuja fuera de la tabla: bandas, logotipo, datos fiscales y pie."""

    def __init__(self, doc: SalesDocument, company: dict):
        self.doc, self.company = doc, company
        self.name = company.get("company_name") or "Tapicería"
        self.title = doc.label.upper()
        nif = company.get("company_tax_id")
        others = [f"NIF {nif}" if nif else ""] + [
            company.get(f"company_{k}") or "" for k in ("address", "place", "email", "phone")]
        self.issuer = [(ln, BOLD) for ln in simpleSplit(self.name.upper(), BOLD, 8.3, 92 * mm)]
        self.issuer += [(ln, TEXT) for text in others if text
                        for ln in simpleSplit(text.upper(), TEXT, 8.3, 92 * mm)]
        place = doc.recipient
        texts = [doc.customer_name, f"NIF {doc.customer_tax_id}" if doc.customer_tax_id else "",
                 place.address if place else "", place.place if place else ""]
        # El ancho útil descuenta la separación entre letras (0,5 pt sobre 5,4 pt)
        self.recipient = [ln for text in texts if text for ln in simpleSplit(text, TEXT, 9, SIDE * 0.91)]
        self.band = max(48 * mm, (14 + 4.4 * len(self.issuer) + 3) * mm)
        self.top = self.band + max(65 * mm, (35.3 + 4.4 * len(self.recipient) + 6) * mm)

    def _facts(self) -> list[tuple[str, str]]:
        d = self.doc
        out = [("FACTURA:" if d.doc_type in FISCAL_TYPES else "NÚMERO:", d.display_number)]
        if d.issue_date:
            out.append(("FECHA:", f"{d.issue_date:%d/%m/%Y}"))
        if d.operation_date:
            out.append(("ENTREGA:", f"{d.operation_date:%d/%m/%Y}"))
        if d.order_number:
            out.append(("PEDIDO:", d.order_number))
        if d.status == "anulado" and d.doc_type not in FISCAL_TYPES:      # una factura no cambia
            out.append(("ESTADO:", "ANULADO"))
        return out

    def _logo(self, c: Canvas) -> None:
        box_w, box_h, center = 64 * mm, 41 * mm, LEFT + 32 * mm
        middle = HEIGHT - self.band / 2
        if self.company.get("company_logo"):
            img = ImageReader(io.BytesIO(self.company["company_logo"]))
            w, h = img.getSize()
            scale = min(box_w / w, box_h / h)
            c.drawImage(img, center - w * scale / 2, middle - h * scale / 2, w * scale, h * scale, mask="auto")
            return
        lines = simpleSplit(self.name.upper(), HEAD, 14, box_w)
        for i, line in enumerate(lines):
            _put(c, center, middle + (len(lines) / 2 - i - 0.75) * 6 * mm, line, HEAD, 14, "center")

    def _band(self, c: Canvas, y: float, height: float) -> None:
        c.setFillColor(CREAM)
        c.rect(0, y, WIDTH, height, stroke=0, fill=1)

    def _foot(self, c: Canvas) -> None:
        self._band(c, 0, FOOTER)
        text = (self.company.get("company_website") or self.company.get("company_email") or self.name).upper()
        _put(c, WIDTH / 2, 9.2 * mm, text, size=_fit(text, RIGHT - LEFT, 9.5), align="center")

    def first_page(self, c: Canvas, _template) -> None:
        self._band(c, HEIGHT - self.band, self.band)
        self._logo(c)
        for i, (line, font) in enumerate(self.issuer):
            _put(c, RIGHT, HEIGHT - (14 + 4.4 * i) * mm, line, font, 8.3, "right")
        base = HEIGHT - self.band
        size = 38 if len(self.title) <= 11 else _fit(self.title, (RIGHT - LEFT) / 1.08, 23)
        _put(c, WIDTH / 2, base - (17.5 if size == 38 else 15) * mm, self.title, HEAD, size, "center",
             size * 0.047)
        for i, (label, value) in enumerate(self._facts()):
            y = base - (30 + 7.6 * i) * mm
            _put(c, LEFT, y, label, HEAD, 10, spacing=1.1)
            _put(c, LEFT + 27 * mm, y, value, TEXT, 10, spacing=0.6)
        if self.recipient:
            _put(c, RIGHT, base - 30 * mm, "DESTINATARIO:", HEAD, 10, "right", 1.1)
        for i, line in enumerate(self.recipient):
            _put(c, RIGHT, base - (35.3 + 4.4 * i) * mm, line, TEXT, 9, "right", 0.5)
        self._foot(c)

    def later_pages(self, c: Canvas, _template) -> None:
        self._band(c, HEIGHT - 22 * mm, 22 * mm)
        y, half = HEIGHT - 13 * mm, (RIGHT - LEFT) / 2 - 2 * mm
        name, number = self.name.upper(), f"{self.title} {self.doc.display_number}"
        _put(c, LEFT, y, name, HEAD, _fit(name, half, 11))
        _put(c, RIGHT, y, number, BOLD, _fit(number, half, 9), "right")
        self._foot(c)


def _lines_table(doc: SalesDocument, sign: int) -> Table:
    rows = [[_paragraph(text, 9.6, HEAD, align) for text, align in (
        ("PRODUCTO / SERVICIO", 0), ("CANTIDAD", 1), ("PRECIO", 2), ("IVA", 2), ("IMPORTE", 2))]]
    for ln in doc.lines:
        text = escape(ln.description)
        if ln.discount_pct:
            text += f"<br/><font size='8'>Descuento del {qty(ln.discount_pct)} %</font>"
        rows.append([_paragraph(text), _paragraph(qty(sign * ln.quantity), align=1),
                     _amount(ln.unit_price, COLUMNS[2] - 10), _paragraph(f"{qty(ln.vat_rate)} %", align=2),
                     _amount(sign * ln.line_subtotal, COLUMNS[4] - 10)])
    return Table(rows, colWidths=COLUMNS, repeatRows=1, style=[
        ("BACKGROUND", (0, 0), (-1, 0), GOLD), ("LINEBELOW", (0, 0), (-1, 0), 5, white),
        ("BACKGROUND", (0, 1), (-1, -1), CREAM), ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 0), (-1, 0), 9), ("BOTTOMPADDING", (0, 0), (-1, 0), 14),
        ("TOPPADDING", (0, 1), (-1, -1), 8), ("BOTTOMPADDING", (0, 1), (-1, -1), 8.5),
        ("LEFTPADDING", (0, 0), (0, -1), 7), ("LEFTPADDING", (1, 0), (-1, -1), 2),
        ("RIGHTPADDING", (0, 0), (-1, -1), 7)])


def _totals_table(doc: SalesDocument, sign: int) -> Table:
    totals = compute_totals(doc.lines)
    several, width = len(totals.breakdown) > 1, 37 * mm - 15
    rows = []
    for rate, (base, vat) in totals.breakdown.items():
        label = f"BASE AL {qty(rate)} %" if several else "BASE IMPONIBLE"
        rows.append([_paragraph(label, 9, HEAD), _amount(sign * base, width)])
        rows.append([_paragraph(f"IVA ({qty(rate)} %)", 9, HEAD), _amount(sign * vat, width)])
    rows.append([_paragraph("TOTAL", 11, HEAD), _amount(sign * totals.total, width, 11.5, HEAD)])
    return Table(rows, colWidths=(45 * mm, 37 * mm), hAlign="RIGHT", style=[
        ("BACKGROUND", (0, 0), (0, -1), GOLD), ("BACKGROUND", (1, 0), (1, -1), CREAM),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("TOPPADDING", (0, 0), (-1, -1), 8),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 9), ("LEFTPADDING", (0, 0), (-1, -1), 7),
        ("RIGHTPADDING", (0, 0), (-1, -1), 7)])


def _payment(doc: SalesDocument, company: dict) -> list[tuple[str, str]]:
    """Cómo y cuándo se paga. Una rectificativa no se cobra, así que no lo lleva."""
    if doc.doc_type == "rectificativa":
        return []
    iban = company.get("company_iban") or ""
    details = [f"Transferencia bancaria. IBAN: {' '.join(iban[i:i + 4] for i in range(0, len(iban), 4))}"
               if iban else "", f"Vencimiento: {doc.due_date:%d/%m/%Y}" if doc.due_date else ""]
    return [("Detalles de pago", "<br/>".join(d for d in details if d)),
            ("Condiciones de pago", escape(company.get("company_payment_terms") or ""))]


def build_document_pdf(doc: SalesDocument, company: dict, path: str | Path) -> Path:
    path = Path(path)
    _register_fonts()
    layout = _Layout(doc, company)

    def frame(top: float) -> list[Frame]:
        bottom = FOOTER + 8 * mm
        return [Frame(LEFT, bottom, RIGHT - LEFT, HEIGHT - top - bottom, 0, 0, 0, 0)]

    pdf = BaseDocTemplate(str(path), pagesize=A4, title=f"{doc.label} {doc.display_number}", author=layout.name)
    pdf.addPageTemplates([PageTemplate("primera", frame(layout.top), onPage=layout.first_page),
                          PageTemplate("siguientes", frame(31 * mm), onPage=layout.later_pages)])
    sign = -1 if doc.doc_type == "rectificativa" else 1      # las rectificativas restan
    end = [Spacer(1, 1.5 * mm), _totals_table(doc, sign), Spacer(1, 4.5 * mm)]
    notes = escape(doc.notes or "").replace("\n", "<br/>")
    for title, text in (*_payment(doc, company), ("Notas", notes)):
        if text:
            end += [Spacer(1, 3.5 * mm), _paragraph(title, 9.5, HEAD), _paragraph(text, 8.6)]
    pdf.build([NextPageTemplate("siguientes"), _lines_table(doc, sign), KeepTogether(end)],
              canvasmaker=_NumberedCanvas)
    return path
