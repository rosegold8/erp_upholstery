"""Pedidos de compra a proveedores y recepciones de mercancía (Python puro)."""
from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import date, datetime
from decimal import Decimal

from ..core.errors import ValidationError
from .product import MAX_PRICE, VAT_RATES
from .sales import MAX_QTY, _dec
from .tax import compute_totals, line_amounts, round2

STATUS_LABELS = {"borrador": "Borrador", "enviado": "Enviado", "parcial": "Recibido parcial",
                 "recibido": "Recibido", "cancelado": "Cancelado"}
SERIES = "OC"


@dataclass
class PurchaseLine:
    product_id: int = 0
    quantity: Decimal = Decimal("1")
    unit_cost: Decimal = Decimal("0")
    vat_rate: Decimal = Decimal("21")
    received_qty: Decimal = Decimal("0")
    line_subtotal: Decimal = Decimal("0.00")
    line_vat: Decimal = Decimal("0.00")
    product_reference: str = ""
    product_name: str = ""
    id: int | None = None

    @property
    def pending(self) -> Decimal:
        return max(self.quantity - self.received_qty, Decimal("0"))

    @classmethod
    def from_row(cls, r: dict) -> "PurchaseLine":
        base, vat = line_amounts(r["quantity"], r["unit_cost"], Decimal("0"), r["vat_rate"])
        return cls(r["product_id"], r["quantity"], r["unit_cost"], r["vat_rate"],
                   r["received_qty"], base, vat, r.get("reference") or "",
                   r.get("product_name") or "", r["id"])


@dataclass
class PurchaseOrder:
    supplier_id: int = 0
    lines: list[PurchaseLine] = field(default_factory=list)
    order_date: date | None = None
    expected_date: date | None = None
    notes: str | None = None
    status: str = "borrador"
    number: str | None = None
    subtotal: Decimal = Decimal("0.00")
    vat_total: Decimal = Decimal("0.00")
    total: Decimal = Decimal("0.00")
    received_total: Decimal = Decimal("0.00")
    supplier_invoice_ref: str | None = None
    due_date: date | None = None
    created_by: int = 0
    supplier_name: str | None = None
    invoices: str | None = None           # facturas recibidas que lo incluyen
    id: int | None = None

    @property
    def display_number(self) -> str:
        return self.number or "(borrador)"

    @classmethod
    def from_row(cls, r: dict) -> "PurchaseOrder":
        return cls(
            id=r["id"], number=r["number"], supplier_id=r["supplier_id"], status=r["status"],
            order_date=r["order_date"], expected_date=r["expected_date"], subtotal=r["subtotal"],
            vat_total=r["vat_total"], total=r["total"], received_total=r["received_total"],
            notes=r["notes"], supplier_invoice_ref=r["supplier_invoice_ref"],
            due_date=r["due_date"], created_by=r["created_by"],
            supplier_name=r.get("supplier_name"), invoices=r.get("invoices"))


@dataclass
class SupplierPrice:
    """Último precio de un material en un proveedor."""
    supplier_name: str
    unit_cost: Decimal
    order_date: date
    order_number: str


@dataclass
class GoodsReceipt:
    id: int
    received_at: datetime
    user_name: str
    notes: str | None
    lines: list[tuple[str, str, Decimal]] = field(default_factory=list)  # (ref, nombre, cantidad)


_ACTIONS = {"borrador": ("enviar", "eliminar"), "enviado": ("recibir", "cancelar"),
            "parcial": ("recibir", "cerrar", "factura"), "recibido": ("factura",), "cancelado": ()}


def allowed_actions(order: PurchaseOrder) -> frozenset[str]:
    """Lo que admite un pedido en su estado. El servicio vuelve a comprobarlo al hacer cada cosa."""
    return frozenset(_ACTIONS[order.status])


def next_step(order: PurchaseOrder) -> str | None:
    """La acción con la que sigue el pedido, o None si no queda ninguna."""
    step = next(iter(_ACTIONS[order.status]), None)
    return None if step == "factura" and (order.invoices or order.supplier_invoice_ref) else step


def clean_purchase_line(ln: PurchaseLine, position: int) -> PurchaseLine:
    where = f"Línea {position}: "
    if not ln.product_id:
        raise ValidationError(where + "seleccione un producto.")
    qty = _dec(ln.quantity, where + "la cantidad", "0.001", MAX_QTY)
    if qty <= 0:
        raise ValidationError(where + "la cantidad debe ser mayor que cero.")
    cost = _dec(ln.unit_cost, where + "el coste", "0.01", MAX_PRICE)
    if cost < 0:
        raise ValidationError(where + "el coste no puede ser negativo.")
    vat = _dec(ln.vat_rate, where + "el IVA", "0.01", Decimal("100"))
    if vat not in VAT_RATES:
        raise ValidationError(where + "el IVA debe ser 0 %, 4 %, 10 % o 21 %.")
    base, cuota = line_amounts(qty, cost, Decimal("0"), vat)
    return replace(ln, quantity=qty, unit_cost=cost, vat_rate=vat, line_subtotal=base,
                   line_vat=cuota)


def clean_order(o: PurchaseOrder) -> PurchaseOrder:
    if not o.supplier_id:
        raise ValidationError("Seleccione un proveedor.")
    if o.order_date and o.expected_date and o.expected_date < o.order_date:
        raise ValidationError("La fecha prevista no puede ser anterior a la del pedido.")
    lines = [clean_purchase_line(ln, i) for i, ln in enumerate(o.lines, start=1)]
    t = compute_totals(lines)
    return replace(o, lines=lines, notes=(o.notes or "").strip() or None, subtotal=t.subtotal,
                   vat_total=t.vat_total, total=t.total)


def received_value(lines: list[PurchaseLine], received: dict[int, Decimal]) -> Decimal:
    """Importe (base + IVA) de lo recibido hasta ahora. `received`: id de línea -> cantidad
    total recibida. Se recalcula siempre desde cantidades para no acumular redondeos."""
    total = Decimal("0.00")
    for ln in lines:
        base, vat = line_amounts(received.get(ln.id, Decimal("0")), ln.unit_cost,
                                 Decimal("0"), ln.vat_rate)
        total += base + vat
    return round2(total)
