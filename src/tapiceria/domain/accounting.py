"""Cobros, pagos, saldos y extractos (Python puro)."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from ..core.errors import ValidationError
from .product import MAX_PRICE

METHODS = ("efectivo", "transferencia", "tarjeta", "cheque", "otro")
METHOD_LABELS = {"efectivo": "Efectivo", "transferencia": "Transferencia", "tarjeta": "Tarjeta",
                 "cheque": "Cheque", "otro": "Otro"}
DIRECTIONS = ("cobro", "pago")


@dataclass
class Payment:
    direction: str
    amount: Decimal
    method: str
    paid_on: date
    customer_id: int | None = None
    supplier_id: int | None = None
    sales_document_id: int | None = None
    purchase_order_id: int | None = None
    supplier_invoice_id: int | None = None
    notes: str | None = None
    user_id: int = 0
    voided: bool = False
    void_reason: str | None = None
    party_name: str | None = None
    document_number: str | None = None
    user_name: str | None = None
    id: int | None = None

    @classmethod
    def from_row(cls, r: dict) -> "Payment":
        return cls(
            id=r["id"], direction=r["direction"], amount=r["amount"], method=r["method"],
            paid_on=r["paid_on"], customer_id=r["customer_id"], supplier_id=r["supplier_id"],
            sales_document_id=r["sales_document_id"], purchase_order_id=r["purchase_order_id"],
            supplier_invoice_id=r["supplier_invoice_id"],
            notes=r["notes"], user_id=r["user_id"], voided=bool(r["voided"]),
            void_reason=r["void_reason"], party_name=r.get("party_name"),
            document_number=r.get("document_number"), user_name=r.get("user_name"))


@dataclass
class BalanceRow:
    party_id: int
    name: str
    billed: Decimal      # facturado (clientes) / recibido (proveedores), neto de rectificativas
    paid: Decimal        # cobrado / pagado

    @property
    def balance(self) -> Decimal:
        return self.billed - self.paid


@dataclass
class OpenItem:
    """Factura pendiente de cobro o de pago, o pedido recibido que aún no tiene factura."""
    doc_id: int
    number: str
    party_id: int
    party_name: str
    doc_date: date | None
    due_date: date | None
    amount: Decimal      # total de la factura / importe recibido del pedido
    paid: Decimal
    kind: str = "factura"    # factura | pedido

    @property
    def pending(self) -> Decimal:
        return self.amount - self.paid

    def days_overdue(self, today: date) -> int:
        return max((today - self.due_date).days, 0) if self.due_date else 0


@dataclass
class StatementLine:
    when: date
    concept: str
    debit: Decimal        # aumenta la deuda
    credit: Decimal       # la disminuye
    balance: Decimal = Decimal("0.00")
    created: datetime | None = None


def parse_amount(value, label: str = "El importe") -> Decimal:
    try:
        d = Decimal(str(value))
    except (InvalidOperation, ValueError):
        raise ValidationError(f"{label} no es un número válido.") from None
    if not d.is_finite():
        raise ValidationError(f"{label} no es un número válido.")
    d = d.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    if d <= 0:
        raise ValidationError(f"{label} debe ser mayor que cero.")
    if d > MAX_PRICE:
        raise ValidationError(f"{label} es demasiado grande.")
    return d


def parse_signed_amount(value, label: str) -> Decimal:
    """Importe con dos decimales que puede ser cero o negativo."""
    try:
        d = Decimal(str(value)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    except InvalidOperation:
        raise ValidationError(f"{label} no es un número válido.") from None
    if abs(d) > MAX_PRICE:
        raise ValidationError(f"{label} es demasiado grande.")
    return d


def clean_payment(p: Payment, today: date) -> Payment:
    if p.direction not in DIRECTIONS:
        raise ValidationError("Tipo de movimiento no válido.")
    if p.method not in METHODS:
        raise ValidationError("Forma de pago no válida.")
    if p.paid_on > today:
        raise ValidationError("La fecha no puede ser futura.")
    notes = (p.notes or "").strip() or None
    if notes and len(notes) > 200:
        raise ValidationError("Las observaciones no pueden superar los 200 caracteres.")
    p.amount = parse_amount(p.amount)
    p.notes = notes
    return p


def build_statement(lines: list[StatementLine]) -> list[StatementLine]:
    """Ordena cronológicamente (a igual fecha: cargos antes que abonos) y acumula el saldo."""
    ordered = sorted(lines, key=lambda x: (x.when, 0 if x.debit else 1, x.created or datetime.min))
    running = Decimal("0.00")
    for ln in ordered:
        running += ln.debit - ln.credit
        ln.balance = running
    return ordered
