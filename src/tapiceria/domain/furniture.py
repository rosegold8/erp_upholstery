"""Muebles de los clientes (Python puro)."""
from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import date
from decimal import Decimal

from ..core.errors import ValidationError

BEFORE, AFTER = "antes", "despues"
STAGES = {BEFORE: "Antes", AFTER: "Después"}


@dataclass(frozen=True)
class Furniture:
    customer_id: int = 0
    name: str = ""
    notes: str = ""
    active: bool = True
    id: int | None = None
    customer_name: str = ""
    photos: int = 0
    last_job: date | None = None

    @property
    def code(self) -> str:
        return f"M{self.id or 0:04d}"


@dataclass(frozen=True)
class Job:
    """Línea de un documento de venta sobre un mueble."""
    document_id: int
    doc_type: str
    number: str | None
    when: date
    status: str
    description: str
    quantity: Decimal
    amount: Decimal              # sin IVA


def clean_furniture(f: Furniture) -> Furniture:
    if not f.customer_id:
        raise ValidationError("Elija el cliente al que pertenece el mueble.")
    name = " ".join((f.name or "").split())
    if not name or len(name) > 150:
        raise ValidationError("Describa el mueble, con 150 caracteres como máximo. Por ejemplo: «Butaca orejera azul».")
    notes = (f.notes or "").strip()
    if len(notes) > 5000:
        raise ValidationError("Las notas no pueden superar los 5000 caracteres.")
    return replace(f, name=name, notes=notes)
