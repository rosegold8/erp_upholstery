"""Documentos de venta: presupuesto, pedido, factura y rectificativa (Python puro)."""
from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from ..core.errors import ConflictError, ValidationError
from .company import Company
from .estimates import Estimate
from .product import MAX_PRICE, VAT_RATES
from .tax import HUNDRED, compute_totals, line_amounts, percent

DOC_TYPES = ("presupuesto", "pedido", "factura", "rectificativa")
SERIES = {"presupuesto": "PR", "pedido": "PD", "factura": "F", "rectificativa": "R"}
# Facturas completas y simplificadas del mismo año van en series separadas (RD 1619/2012, art. 7.1.a)
SIMPLIFIED_SERIES = {"factura": "FS", "rectificativa": "RS"}
# Claves de tipo de factura de la Agencia Tributaria
COMPLETE, SIMPLIFIED = "F1", "F2"
RECTIFIES = {COMPLETE: "R1", SIMPLIFIED: "R5"}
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
    source_line_id: int | None = None      # línea de la factura que esta rectifica
    advance_id: int | None = None          # factura de adelanto que esta línea descuenta
    estimate_id: int | None = None         # cálculo de tapicería guardado del que sale la línea
    estimate: Estimate | None = None       # ídem, nuevo o cambiado y todavía sin guardar
    furniture_id: int | None = None        # mueble del cliente sobre el que se trabaja
    furniture_name: str = ""

    @classmethod
    def from_row(cls, r: dict) -> "DocLine":
        return cls(r["description"], r["quantity"], r["unit_price"], r["discount_pct"],
                   r["vat_rate"], r["product_id"], r["line_subtotal"], r["line_vat"],
                   r["line_no"], r["id"], r["source_line_id"], r["advance_id"],
                   r["estimate_id"], furniture_id=r["furniture_id"], furniture_name=r["furniture_name"] or "")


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
    operation_date: date | None = None     # entrega del trabajo; vacía si es la fecha de la factura
    parent_id: int | None = None
    subtotal: Decimal = Decimal("0.00")
    vat_total: Decimal = Decimal("0.00")
    total: Decimal = Decimal("0.00")
    created_by: int = 0
    created_at: datetime | None = None
    customer_name: str | None = None
    customer_tax_id: str | None = None
    id: int | None = None
    is_advance: bool = False               # factura de un adelanto
    fiscal_type: str | None = None         # F1, F2, R1 o R5, desde que se emite
    issuer: Company | None = None          # datos fijados al emitir
    order_number: str | None = None        # pedido del que sale una factura, para imprimirlo
    recipient: Company | None = None       # ídem, o los de la ficha si no es una factura emitida

    @classmethod
    def from_row(cls, r: dict) -> "SalesDocument":
        return cls(
            id=r["id"], doc_type=r["doc_type"], status=r["status"], series=r["series"],
            year=r["year"], number=r["number"], full_number=r["full_number"],
            customer_id=r["customer_id"], issue_date=r["issue_date"], due_date=r["due_date"],
            operation_date=r["operation_date"],
            parent_id=r["parent_id"], subtotal=r["subtotal"], vat_total=r["vat_total"],
            total=r["total"], notes=r["notes"], created_by=r["created_by"],
            created_at=r["created_at"], customer_name=r.get("customer_name"),
            customer_tax_id=r.get("customer_tax_id"),
            is_advance=bool(r["is_advance"]), fiscal_type=r["fiscal_type"])

    @property
    def display_number(self) -> str:
        return self.full_number or "(borrador)"

    @property
    def label(self) -> str:
        base = LABELS[self.doc_type]
        return base + " simplificada" if self.fiscal_type in (SIMPLIFIED, "R5") else base


def allowed_actions(doc: SalesDocument, derived: list[SalesDocument], discounted: bool = False) -> frozenset[str]:
    """Lo que admite un documento en su estado. `derived`: los que han salido de él. `discounted`: es un adelanto
    que ya se descontó en la factura final. Los servicios vuelven a comprobarlo al hacer cada cosa."""
    out, live = set(), [d for d in derived if d.status != "anulado"]
    next_type = {"presupuesto": "pedido", "pedido": "factura"}.get(doc.doc_type)
    continued = any(d.doc_type == next_type and not d.is_advance for d in live)
    if doc.status == "borrador":
        out |= {"emitir", "eliminar"}
    if doc.doc_type == "presupuesto" and doc.status == "emitido":
        out.add("aceptar")
    if not continued and (doc.doc_type, doc.status) in (("presupuesto", "emitido"), ("presupuesto", "aceptado"),
                                                        ("pedido", "emitido")):
        out.add("convertir")
        if doc.doc_type == "pedido":
            out.add("adelanto")
    if next_type and doc.status in ("borrador", "emitido", "aceptado") and not live:
        out.add("anular")
    if doc.doc_type == "factura" and doc.status == "emitido" and not discounted:
        out.add("rectificar")
    return frozenset(out)


def next_step(doc: SalesDocument, derived: list[SalesDocument]) -> str | None:
    """La acción con la que sigue el encargo, o None si no queda ninguna desde este documento."""
    if doc.doc_type in FISCAL_TYPES and doc.status == "emitido":
        return "pdf"
    allowed = allowed_actions(doc, derived)
    advanced = any(d.is_advance and d.status == "emitido" for d in derived)
    order = ("emitir", "aceptar", "convertir" if advanced or doc.doc_type == "presupuesto" else "adelanto")
    return next((a for a in order if a in allowed), None)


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
    return with_lines(replace(doc, notes=(doc.notes or "").strip() or None), lines)


def with_lines(doc: SalesDocument, lines: list[DocLine]) -> SalesDocument:
    """Documento con esas líneas, ya calculadas, renumeradas y con sus totales."""
    lines = [replace(ln, line_no=i) for i, ln in enumerate(lines, start=1)]
    t = compute_totals(lines)
    return replace(doc, lines=lines, subtotal=t.subtotal, vat_total=t.vat_total, total=t.total)


# ---------------------------------------------------------------- datos fiscales
def missing_data(p: Company) -> list[str]:
    """Datos que exige una factura completa y que faltan en el emisor o el cliente."""
    needed = (("name", "nombre"), ("tax_id", "NIF"), ("address", "dirección"),
              ("postal_code", "código postal"), ("city", "población"))
    return [label for f, label in needed if not (getattr(p, f) or "").strip()]


def invoice_type(operation_total: Decimal, customer: Company) -> str:
    """F1 (completa) o F2 (simplificada). La simplificada solo vale para importes pequeños."""
    if not missing_data(customer):
        return COMPLETE
    if operation_total > SIMPLIFIED_INVOICE_LIMIT:
        raise ValidationError(
            f"Falta en la ficha de «{customer.name}»: {', '.join(missing_data(customer))}. "
            f"Las facturas de más de {SIMPLIFIED_INVOICE_LIMIT:.0f} € deben llevar los datos "
            "completos del cliente (NIF/CIF y domicilio). Complételos en Clientes y vuelva a emitir.")
    return SIMPLIFIED


# ---------------------------------------------------------------- adelantos
def clean_pct(value) -> Decimal:
    pct = _dec(value, "El porcentaje del adelanto", "0.01", HUNDRED)
    if pct <= 0:
        raise ValidationError("El porcentaje del adelanto debe ser mayor que cero.")
    return pct


def advance_lines(order: SalesDocument, pct: Decimal) -> list[DocLine]:
    """Una línea por tipo de IVA con ese porcentaje de la base y de la cuota del pedido."""
    out = []
    for rate, (base, vat) in compute_totals(order.lines).breakdown.items():
        part, tax = percent(base, pct), percent(vat, pct)
        if part > 0:
            text = f"Adelanto del {pct.normalize():f} % del pedido {order.full_number}".replace(".", ",")
            out.append(DocLine(text, unit_price=part, vat_rate=rate, line_subtotal=part, line_vat=tax))
    return out


def deduction_lines(advance: SalesDocument, rectified: list[DocLine]) -> list[DocLine]:
    """Líneas negativas que descuentan un adelanto, menos lo que ya se haya rectificado de él."""
    net = dict(compute_totals(advance.lines).breakdown)
    for rate, (base, vat) in compute_totals(rectified).breakdown.items():
        net[rate] = (net[rate][0] - base, net[rate][1] - vat)
    return [DocLine(f"Adelanto ya facturado en {advance.full_number} ({advance.issue_date:%d/%m/%Y})",
                    unit_price=-base, vat_rate=rate, line_subtotal=-base, line_vat=-vat,
                    advance_id=advance.id)
            for rate, (base, vat) in net.items() if base or vat]


# ---------------------------------------------------------------- rectificativas
def pending_quantities(invoice: SalesDocument, rectified: list[DocLine]) -> dict[int, Decimal]:
    """Cantidad de cada línea de la factura que todavía no se ha rectificado."""
    out = {ln.id: ln.quantity for ln in invoice.lines}
    for r in rectified:
        if r.source_line_id in out:
            out[r.source_line_id] -= r.quantity
    return out


def rectification_lines(invoice: SalesDocument, rectified: list[DocLine],
                        quantities: dict[int, Decimal] | None) -> list[DocLine]:
    """Líneas de la rectificativa. `quantities`: {id de línea: cantidad}; None = todo lo pendiente.
    El importe es la diferencia entre acumulados: la suma nunca supera lo facturado ni por un céntimo."""
    pending = pending_quantities(invoice, rectified)
    if quantities is not None and set(quantities) - set(pending):
        raise ValidationError("Alguna línea no pertenece a esta factura. Vuelva a abrirla.")
    out = []
    for ln in invoice.lines:
        left = pending[ln.id]
        q = left if quantities is None else _dec(quantities.get(ln.id, 0), "La cantidad", "0.001", MAX_QTY)
        if q < 0:
            raise ValidationError("La cantidad que se rectifica no puede ser negativa.")
        if q == 0:
            continue
        if q > left:
            raise ConflictError(f"«{ln.description}»: solo quedan {left.normalize():f} por rectificar.")
        if ln.advance_id and q != ln.quantity:
            raise ValidationError("Un adelanto descontado se rectifica entero o no se rectifica.")
        done = [r for r in rectified if r.source_line_id == ln.id]
        if q == left:
            base, vat = ln.line_subtotal, ln.line_vat
        else:
            base, vat = line_amounts(ln.quantity - left + q, ln.unit_price, ln.discount_pct, ln.vat_rate)
        out.append(replace(ln, id=None, source_line_id=ln.id, quantity=q,
                           line_subtotal=base - sum((r.line_subtotal for r in done), Decimal("0.00")),
                           line_vat=vat - sum((r.line_vat for r in done), Decimal("0.00"))))
    if not out:
        raise ValidationError("Indique qué cantidad se rectifica.")
    return out
