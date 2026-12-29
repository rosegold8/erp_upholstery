"""Órdenes de trabajo: fases, tiempos y material gastado (Python puro)."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal

from ..core.errors import ConflictError, ValidationError
from .tax import round2

STAGES = {"recepcion": "Recepción", "desmontaje": "Desmontaje", "estructura": "Estructura", "espumado": "Espumado",
          "tapizado": "Tapizado", "acabado": "Acabado", "entrega": "Entrega"}
ORDER = tuple(STAGES)
STATUS_LABELS = {"abierta": "Abierta", "entregada": "Entregada", "anulada": "Anulada"}
MAX_MINUTES = 24 * 60


@dataclass(frozen=True)
class StageMark:
    """Fase terminada u omitida."""
    stage: str
    skipped: bool = False
    reason: str = ""
    closed_at: datetime | None = None


@dataclass(frozen=True)
class TimeEntry:
    work_order_id: int
    stage: str
    user_id: int
    started_at: datetime
    minutes: int | None = None               # vacío: en marcha
    correction: str = ""
    user_name: str = ""
    id: int | None = None


@dataclass(frozen=True)
class Material:
    """Material gastado. `quantity` incluye la merma."""
    work_order_id: int
    product_id: int
    quantity: Decimal
    unit_cost: Decimal
    waste: Decimal = Decimal(0)
    lot_id: int | None = None
    from_shop: Decimal = Decimal(0)
    from_line: Decimal = Decimal(0)
    returned: bool = False
    product_name: str = ""
    unit: str = ""
    created_at: datetime | None = None
    id: int | None = None

    @property
    def cost(self) -> Decimal:
        return round2(self.quantity * self.unit_cost)


@dataclass(frozen=True)
class WorkOrder:
    sales_document_id: int
    sales_line_id: int
    status: str = "abierta"
    promised_on: date | None = None
    delivered_on: date | None = None
    notes: str = ""
    order_number: str = ""
    customer_name: str = ""
    description: str = ""
    quantity: Decimal = Decimal(1)
    furniture_name: str = ""
    estimate_id: int | None = None
    marks: dict[str, StageMark] = field(default_factory=dict)
    minutes: int = 0
    running: bool = False                    # alguien tiene el contador en marcha
    id: int | None = None

    @property
    def code(self) -> str:
        return self.code_of(self.id)

    @staticmethod
    def code_of(order_id: int | None) -> str:
        return f"OT{order_id or 0:04d}"

    @property
    def stage(self) -> str | None:
        """Fase en la que está: la primera sin terminar ni omitir."""
        return next((s for s in ORDER if s not in self.marks), None)

    def is_late(self, today: date) -> bool:
        return self.status == "abierta" and self.promised_on is not None and self.promised_on < today

    def is_due_soon(self, today: date) -> bool:
        """Se entrega hoy o en los próximos 7 días."""
        return (self.status == "abierta" and self.promised_on is not None
                and 0 <= (self.promised_on - today).days <= 7)


def require_open(w: WorkOrder) -> None:
    if w.status != "abierta":
        raise ConflictError(f"{w.code} ya está {STATUS_LABELS[w.status].lower()}.")


def clean_reason(value: str | None, what: str) -> str:
    text = " ".join((value or "").split())
    if not text or len(text) > 200:
        raise ValidationError(f"{what}, con 200 caracteres como máximo.")
    return text


def elapsed_minutes(start: datetime, end: datetime) -> int:
    """Minutos trabajados, como mínimo uno."""
    seconds = Decimal(int((end - start).total_seconds()))
    return max(1, int((seconds / 60).to_integral_value(rounding=ROUND_HALF_UP)))


def clean_minutes(value) -> int:
    minutes = int(value)
    if not 0 < minutes <= MAX_MINUTES:
        raise ValidationError("El tiempo debe estar entre 1 minuto y 24 horas. Reparta lo demás en otros días.")
    return minutes


def hours(minutes: int) -> str:
    return f"{minutes // 60} h {minutes % 60:02d} min"


def split_taken(quantity: Decimal, shop: Decimal, line: Decimal) -> tuple[Decimal, Decimal]:
    """Cuánto de lo gastado cubre la reserva para trabajos y cuánto, después, la de las líneas de venta."""
    from_shop = min(quantity, shop)
    return from_shop, min(quantity - from_shop, line)
