"""Reglas de movimientos de stock (Python puro, sin BD)."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from ..core.errors import ConflictError, ValidationError

MOVEMENT_TYPES = ("entrada", "salida", "ajuste")
QTY = Decimal("0.001")
MAX_QTY = Decimal("999999999.999")


@dataclass
class StockMovement:
    id: int
    product_id: int
    reference: str
    product_name: str
    movement_type: str
    quantity: Decimal          # con signo: entradas +, salidas -
    unit_cost: Decimal | None
    reason: str | None
    ref_type: str | None
    ref_id: int | None
    user_name: str
    created_at: datetime
    lot_id: int | None = None

    @classmethod
    def from_row(cls, r: dict) -> "StockMovement":
        return cls(r["id"], r["product_id"], r["reference"], r["product_name"],
                   r["movement_type"], r["quantity"], r["unit_cost"], r["reason"],
                   r["ref_type"], r["ref_id"], r["user_name"], r["created_at"], r["lot_id"])


def parse_quantity(value, label: str = "La cantidad") -> Decimal:
    try:
        q = Decimal(str(value))
    except (InvalidOperation, ValueError):
        raise ValidationError(f"{label} no es un número válido.") from None
    if not q.is_finite():
        raise ValidationError(f"{label} no es un número válido.")
    q = q.quantize(QTY, rounding=ROUND_HALF_UP)
    if q > MAX_QTY:
        raise ValidationError(f"{label} es demasiado grande.")
    return q


def movement_delta(movement_type: str, quantity, current: Decimal) -> Decimal:
    """Variación de stock que produce un movimiento.

    - entrada: +cantidad (cantidad > 0)
    - salida:  -cantidad (cantidad > 0)
    - ajuste:  `quantity` es el stock REAL contado (>= 0), la variación es contado - actual.
    """
    if movement_type not in MOVEMENT_TYPES:
        raise ValidationError("Tipo de movimiento no válido.")
    q = parse_quantity(quantity, "El stock contado" if movement_type == "ajuste" else "La cantidad")
    if movement_type == "ajuste":
        if q < 0:
            raise ValidationError("El stock contado no puede ser negativo.")
        delta = q - current
        if delta == 0:
            raise ValidationError("El stock contado coincide con el actual: no hay nada que ajustar.")
        return delta
    if q <= 0:
        raise ValidationError("La cantidad debe ser mayor que cero.")
    return q if movement_type == "entrada" else -q


def check_resulting_stock(current: Decimal, delta: Decimal, allow_negative: bool,
                          label: str = "") -> Decimal:
    new = current + delta
    if new < 0 and not allow_negative:
        raise ConflictError(
            f"Stock insuficiente{' de ' + label if label else ''}: "
            f"disponible {current:.3f}, solicitado {-delta:.3f}.")
    return new
