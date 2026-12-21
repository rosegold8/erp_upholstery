"""Entidad común de cliente y proveedor (misma estructura)."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime


@dataclass
class Party:
    name: str = ""
    code: str = ""
    tax_id: str | None = None
    email: str | None = None
    phone: str | None = None
    address: str | None = None
    city: str | None = None
    postal_code: str | None = None
    province: str | None = None
    payment_terms_days: int = 0
    notes: str | None = None
    active: bool = True
    id: int | None = None
    created_at: datetime | None = None

    @classmethod
    def from_row(cls, row: dict) -> "Party":
        return cls(
            id=row["id"], code=row["code"], name=row["name"], tax_id=row["tax_id"],
            email=row["email"], phone=row["phone"], address=row["address"], city=row["city"],
            postal_code=row["postal_code"], province=row["province"],
            payment_terms_days=row["payment_terms_days"], notes=row["notes"],
            active=bool(row["active"]), created_at=row["created_at"],
        )
