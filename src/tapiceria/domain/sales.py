"""Documentos de venta: presupuesto, pedido, factura y rectificativa (Python puro)."""
from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from ..core.errors import ValidationError
from .product import MAX_PRICE, VAT_RATES
from .tax import compute_totals, line_amounts

DOC_TYPES = ("presupuesto", "pedido", "factura", "rectificativa")
SERIES = {"presupuesto": "PR", "pedido": "PD", "factura": "F", "rectificativa": "R"}
LABELS = {"presupuesto": "Presupuesto", "pedido": "Pedido", "factura": "Factura",
          "rectificativa": "Factura rectificativa"}
STATUS_LABELS = {"borrador": "Borrador", "emitido": "Emitido", "aceptado": "Aceptado",
                 "facturado": "Facturado", "anulado": "Anulado"}
FISCAL_TYPES = ("factura", "rectificativa")
# Por encima de este importe la factura exige NIF/CIF del cliente (factura simplificada)
SIMPLIFIED_INVOICE_LIMIT = Decimal("400.00")
MAX_QTY = Decimal("999999.999")


def format_number(series: str, year: int, number: int) -> str:
    return f"{series}-{year}-{number:04d}"


@dataclass
class DocLine:
    description: str = ""
    quantity: Decimal = Decimal("1")
    unit_price: Decimal = Decimal("0")
    discount_pct: Decimal = Decimal("0")
    vat_rate: Decimal = Decimal("21")
    product_id: int | None = None
    line_subtotal: Decimal = Decimal("0.00")
    line_vat: Decimal = Decimal("0.00")
    line_no: int = 0
    id: int | None = None

    @classmethod
    def from_row(cls, r: dict) -> "DocLine":
        return cls(r["description"], r["quantity"], r["unit_price"], r["discount_pct"],
                   r["vat_rate"], r["product_id"], r["line_subtotal"], r["line_vat"],
                   r["line_no"], r["id"])


@dataclass
class SalesDocument:
    doc_type: str = "factura"
    customer_id: int = 0
    lines: list[DocLine] = field(default_factory=list)
    notes: str | None = None
    status: str = "borrador"
    series: str | None = None
    year: int | None = None
    number: int | None = None
    full_number: str | None = None
    issue_date: date | None = None
    due_date: date | None = None
    parent_id: int | None = None
    subtotal: Decimal = Decimal("0.00")
    vat_total: Decimal = Decimal("0.00")
    total: Decimal = Decimal("0.00")
    created_by: int = 0
    created_at: datetime | None = None
    customer_name: str | None = None
    customer_tax_id: str | None = None
    id: int | None = None

    @classmethod
    def from_row(cls, r: dict) -> "SalesDocument":
        return cls(
            id=r["id"], doc_type=r["doc_type"], status=r["status"], series=r["series"],
            year=r["year"], number=r["number"], full_number=r["full_number"],
            customer_id=r["customer_id"], issue_date=r["issue_date"], due_date=r["due_date"],
            parent_id=r["parent_id"], subtotal=r["subtotal"], vat_total=r["vat_total"],
            total=r["total"], notes=r["notes"], created_by=r["created_by"],
            created_at=r["created_at"], customer_name=r.get("customer_name"),
            customer_tax_id=r.get("customer_tax_id"))

    @property
    def display_number(self) -> str:
        return self.full_number or "(borrador)"


def _dec(value, label: str, places: str, maximum: Decimal) -> Decimal:
    try:
        d = Decimal(str(value))
    except (InvalidOperation, ValueError):
        raise ValidationError(f"{label} no es un número válido.") from None
    if not d.is_finite():
        raise ValidationError(f"{label} no es un número válido.")
    d = d.quantize(Decimal(places), rounding=ROUND_HALF_UP)
    if d > maximum:
        raise ValidationError(f"{label} es demasiado grande.")
    return d


def clean_line(ln: DocLine, position: int) -> DocLine:
    where = f"Línea {position}: "
    desc = (ln.description or "").strip()
    if not desc:
        raise ValidationError(where + "la descripción es obligatoria.")
    if len(desc) > 200:
        raise ValidationError(where + "la descripción no puede superar los 200 caracteres.")
    qty = _dec(ln.quantity, where + "la cantidad", "0.001", MAX_QTY)
    if qty <= 0:
        raise ValidationError(where + "la cantidad debe ser mayor que cero.")
    price = _dec(ln.unit_price, where + "el precio", "0.01", MAX_PRICE)
    if price < 0:
        raise ValidationError(where + "el precio no puede ser negativo.")
    disc = _dec(ln.discount_pct, where + "el descuento", "0.01", Decimal("100"))
    if not 0 <= disc <= 100:
        raise ValidationError(where + "el descuento debe estar entre 0 y 100 %.")
    vat = _dec(ln.vat_rate, where + "el IVA", "0.01", Decimal("100"))
    if vat not in VAT_RATES:
        raise ValidationError(where + "el IVA debe ser 0 %, 4 %, 10 % o 21 %.")
    base, cuota = line_amounts(qty, price, disc, vat)
    return replace(ln, description=desc, quantity=qty, unit_price=price, discount_pct=disc,
                   vat_rate=vat, line_subtotal=base, line_vat=cuota, line_no=position)


def clean_document(doc: SalesDocument) -> SalesDocument:
    """Valida líneas, recalcula importes y totales. No cambia estado ni numeración."""
    if doc.doc_type not in DOC_TYPES:
        raise ValidationError("Tipo de documento no válido.")
    if not doc.customer_id:
        raise ValidationError("Seleccione un cliente.")
    lines = [clean_line(ln, i) for i, ln in enumerate(doc.lines, start=1)]
    t = compute_totals(lines)
    notes = (doc.notes or "").strip() or None
    return replace(doc, lines=lines, notes=notes, subtotal=t.subtotal, vat_total=t.vat_total,
                   total=t.total)
