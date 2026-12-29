"""Modelo genérico de informe (tabla + totales + resumen) y utilidades de formato.

Un `Report` es independiente del formato de salida: los exportadores PDF y Excel lo
reciben tal cual, así que añadir un informe nuevo no exige tocar los exportadores.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal

KINDS = ("text", "money", "qty", "date", "int")


@dataclass
class Column:
    header: str
    kind: str = "text"        # text | money | qty | date | int
    width: float = 1.0        # peso relativo del ancho en el PDF

    @property
    def numeric(self) -> bool:
        return self.kind in ("money", "qty", "int")


@dataclass
class Report:
    title: str
    subtitle: str
    columns: list[Column]
    rows: list[tuple]
    totals: tuple | None = None                       # misma longitud que columns (None = vacío)
    summary: list[tuple[str, str]] = field(default_factory=list)   # (etiqueta, texto)
    generated_on: date | None = None

    @property
    def filename_stem(self) -> str:
        keep = "".join(c if c.isalnum() else "_" for c in self.title.lower())
        return "_".join(p for p in keep.split("_") if p)


def fmt_money(d: Decimal) -> str:
    return f"{d:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".") + " €"


money = fmt_money


def qty(d: Decimal) -> str:
    """Cantidad sin separador de miles ni ceros de relleno: 2,5"""
    return (f"{d:.3f}".rstrip("0").rstrip(".") or "0").replace(".", ",")


def fmt_qty(d: Decimal) -> str:
    return (f"{d:,.3f}".rstrip("0").rstrip(".") or "0").replace(",", "X").replace(".", ",") \
        .replace("X", ".")


def format_cell(kind: str, value) -> str:
    """Texto de una celda tal como se imprime en el PDF / vista previa."""
    if value is None:
        return ""
    if kind == "money":
        return fmt_money(Decimal(value))
    if kind == "qty":
        return fmt_qty(Decimal(value))
    if kind == "date":
        return value.strftime("%d/%m/%Y") if isinstance(value, (date, datetime)) else str(value)
    return str(value)


AGING_BUCKETS = ("Al corriente", "1-30 días", "31-60 días", "61-90 días", "Más de 90 días")


def aging_bucket(days_overdue: int) -> str:
    """Tramo de antigüedad según los días de retraso sobre el vencimiento."""
    if days_overdue <= 0:
        return AGING_BUCKETS[0]
    if days_overdue <= 30:
        return AGING_BUCKETS[1]
    if days_overdue <= 60:
        return AGING_BUCKETS[2]
    if days_overdue <= 90:
        return AGING_BUCKETS[3]
    return AGING_BUCKETS[4]


MONTHS_ES = ("enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto",
             "septiembre", "octubre", "noviembre", "diciembre")


def month_label(d: date) -> str:
    return f"{MONTHS_ES[d.month - 1].capitalize()} {d.year}"
