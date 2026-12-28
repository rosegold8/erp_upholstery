"""Cálculo de IVA y totales (Decimal, redondeo ROUND_HALF_UP a céntimos).

Criterio: se redondea a 2 decimales cada importe de línea (base y cuota) y los totales
son la suma de líneas ya redondeadas, de modo que lo impreso siempre cuadra.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal
from typing import Iterable

CENT = Decimal("0.01")
HUNDRED = Decimal("100")
ZERO = Decimal("0.00")


def round2(value: Decimal) -> Decimal:
    return Decimal(value).quantize(CENT, rounding=ROUND_HALF_UP)


def percent(amount: Decimal, pct: Decimal) -> Decimal:
    """El `pct` % de un importe, redondeado a céntimos."""
    return round2(amount * pct / HUNDRED)


def line_amounts(quantity: Decimal, unit_price: Decimal, discount_pct: Decimal,
                 vat_rate: Decimal) -> tuple[Decimal, Decimal]:
    """Devuelve (base imponible, cuota de IVA) de una línea."""
    base = round2(quantity * unit_price * (HUNDRED - discount_pct) / HUNDRED)
    vat = percent(base, vat_rate)
    return base, vat


@dataclass
class Totals:
    subtotal: Decimal = ZERO
    vat_total: Decimal = ZERO
    total: Decimal = ZERO
    # tipo de IVA -> (base, cuota)
    breakdown: dict[Decimal, tuple[Decimal, Decimal]] = field(default_factory=dict)


def compute_totals(lines: Iterable) -> Totals:
    """`lines`: objetos con line_subtotal, line_vat y vat_rate ya calculados."""
    t = Totals()
    for ln in lines:
        t.subtotal += ln.line_subtotal
        t.vat_total += ln.line_vat
        base, vat = t.breakdown.get(ln.vat_rate, (ZERO, ZERO))
        t.breakdown[ln.vat_rate] = (base + ln.line_subtotal, vat + ln.line_vat)
    t.subtotal, t.vat_total = round2(t.subtotal), round2(t.vat_total)
    t.total = t.subtotal + t.vat_total
    t.breakdown = dict(sorted(t.breakdown.items()))
    return t
