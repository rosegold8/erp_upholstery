"""Facturas recibidas, gastos y bienes de inversión (Python puro).

Los porcentajes deducibles los decide la persona, con su gestoría, en cada categoría o línea.
El IVA que no se puede deducir forma parte del coste.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field, replace
from datetime import date
from decimal import Decimal

from ..core.errors import ValidationError
from .product import MAX_PRICE, VAT_RATES
from .sales import _dec
from .tax import HUNDRED, compute_totals, round2

KIND_LABELS = {"factura": "Factura", "recibo": "Recibo sin factura"}
# Diferencia admitida entre la cuota impresa y base × tipo: cada proveedor redondea a su manera
VAT_TOLERANCE = Decimal("0.10")
ZERO = Decimal("0.00")


@dataclass
class ExpenseCategory:
    name: str
    vat_pct: Decimal = HUNDRED
    expense_pct: Decimal = HUNDRED
    active: bool = True
    id: int | None = None
    withholding_model: str = "111"         # 111 profesionales, 115 alquileres


@dataclass
class ExpenseLine:
    category_id: int = 0
    base: Decimal = ZERO
    vat_rate: Decimal = Decimal("21")
    vat: Decimal | None = None             # None = calcularla
    description: str = ""
    vat_pct: Decimal = HUNDRED             # % del IVA que se deduce
    expense_pct: Decimal = HUNDRED         # % del gasto que se deduce
    asset_start: date | None = None        # bien de inversión: fecha de puesta en marcha
    asset_pct: Decimal | None = None       # y porcentaje anual de amortización
    category_name: str = ""
    id: int | None = None

    # nombres que usa compute_totals
    @property
    def line_subtotal(self) -> Decimal:
        return self.base

    @property
    def line_vat(self) -> Decimal:
        return self.vat or ZERO

    @property
    def is_asset(self) -> bool:
        return self.asset_start is not None

    @property
    def deductible_vat(self) -> Decimal:
        return round2(self.line_vat * self.vat_pct / HUNDRED)

    @property
    def cost(self) -> Decimal:
        """Base más el IVA que no se puede deducir."""
        return self.base + self.line_vat - self.deductible_vat

    @property
    def deductible_expense(self) -> Decimal:
        """Gasto deducible directo. Un bien de inversión se deduce por su amortización."""
        return ZERO if self.is_asset else round2(self.cost * self.expense_pct / HUNDRED)


@dataclass
class SupplierInvoice:
    supplier_id: int = 0
    lines: list[ExpenseLine] = field(default_factory=list)
    kind: str = "factura"
    number: str | None = None
    invoice_date: date | None = None
    posted_on: date | None = None          # fecha de registro: decide el trimestre del IVA
    due_date: date | None = None
    withholding_pct: Decimal = ZERO        # retención de IRPF (alquileres, profesionales)
    notes: str | None = None
    order_ids: tuple[int, ...] = ()
    subtotal: Decimal = ZERO
    vat_total: Decimal = ZERO
    total: Decimal = ZERO
    withholding_total: Decimal = ZERO
    voided: bool = False
    void_reason: str | None = None
    created_by: int = 0
    supplier_name: str | None = None
    paid: Decimal = ZERO
    attachments: int = 0
    concept: str = ""
    id: int | None = None

    @property
    def payable(self) -> Decimal:
        """Lo que se paga al proveedor: la retención se ingresa en Hacienda, no a él."""
        return self.total - self.withholding_total

    @property
    def pending(self) -> Decimal:
        return self.payable - self.paid

    @property
    def display_number(self) -> str:
        return self.number or "(sin número)"


def number_key(number: str | None) -> str | None:
    """«F 12/ab» y «f12/AB» son la misma factura."""
    return re.sub(r"\s+", "", number or "").upper() or None


def _pct(value, label: str) -> Decimal:
    pct = _dec(value, label, "0.01", HUNDRED)
    if pct < 0:
        raise ValidationError(f"{label} debe estar entre 0 y 100 %.")
    return pct


def clean_category(c: ExpenseCategory) -> ExpenseCategory:
    name = (c.name or "").strip()
    if not name or len(name) > 80:
        raise ValidationError("El nombre de la categoría es obligatorio (80 caracteres como máximo).")
    if c.withholding_model not in ("111", "115"):
        raise ValidationError("El tipo de retención debe ser de profesionales (111) o de alquiler (115).")
    return replace(c, name=name, vat_pct=_pct(c.vat_pct, "El IVA deducible"),
                   expense_pct=_pct(c.expense_pct, "El gasto deducible"))


def clean_expense_line(ln: ExpenseLine, position: int) -> ExpenseLine:
    where = f"Línea {position}: "
    if not ln.category_id:
        raise ValidationError(where + "elija una categoría.")
    desc = (ln.description or "").strip()
    if len(desc) > 200:
        raise ValidationError(where + "el concepto no puede superar los 200 caracteres.")
    base = _dec(ln.base, where + "la base", "0.01", MAX_PRICE)
    if base == 0 or base < -MAX_PRICE:
        raise ValidationError(where + "la base debe ser distinta de cero (negativa si es un abono).")
    rate = _dec(ln.vat_rate, where + "el IVA", "0.01", HUNDRED)
    if rate not in VAT_RATES:
        raise ValidationError(where + "el IVA debe ser 0 %, 4 %, 10 % o 21 %.")
    expected = round2(base * rate / HUNDRED)
    vat = expected if ln.vat is None else _dec(ln.vat, where + "la cuota de IVA", "0.01", MAX_PRICE)
    if abs(vat - expected) > (VAT_TOLERANCE if rate else 0):
        raise ValidationError(where + f"la cuota de IVA ({vat}) no corresponde al {rate:.0f} % de la "
                              f"base ({expected}). Revise la base, el tipo o la cuota.")
    out = replace(ln, description=desc, base=base, vat_rate=rate, vat=vat,
                  vat_pct=_pct(ln.vat_pct, where + "el IVA deducible"),
                  expense_pct=_pct(ln.expense_pct, where + "el gasto deducible"))
    if ln.asset_start is None:
        return replace(out, asset_pct=None)
    if base < 0:
        raise ValidationError(where + "un bien de inversión no puede tener importe negativo.")
    pct = _pct(ln.asset_pct or 0, where + "la amortización anual")
    if pct == 0:
        raise ValidationError(where + "indique el porcentaje anual de amortización.")
    return replace(out, asset_pct=pct)


def clean_expense(inv: SupplierInvoice, today: date) -> SupplierInvoice:
    if inv.kind not in KIND_LABELS:
        raise ValidationError("Tipo de documento no válido.")
    if not inv.supplier_id:
        raise ValidationError("Seleccione un proveedor. Si es nuevo, créelo antes en Proveedores.")
    number = (inv.number or "").strip() or None
    if inv.kind == "factura" and not number:
        raise ValidationError("Escriba el número de la factura. Si no lo tiene, elija «Recibo sin factura».")
    if number and len(number) > 40:
        raise ValidationError("El número no puede superar los 40 caracteres.")
    if not inv.invoice_date:
        raise ValidationError("Indique la fecha de la factura.")
    posted = inv.posted_on or today
    if inv.invoice_date > today or posted > today:
        raise ValidationError("Las fechas de factura y de registro no pueden ser futuras.")
    if posted < inv.invoice_date:
        raise ValidationError("La fecha de registro no puede ser anterior a la de la factura.")
    if inv.due_date and inv.due_date < inv.invoice_date:
        raise ValidationError("El vencimiento no puede ser anterior a la fecha de la factura.")
    if not inv.lines:
        raise ValidationError("Añada al menos una línea con su base y su IVA.")
    lines = [clean_expense_line(ln, i) for i, ln in enumerate(inv.lines, start=1)]
    if inv.kind == "recibo":            # sin factura no se puede deducir el IVA
        lines = [replace(ln, vat_pct=ZERO) for ln in lines]
    t = compute_totals(lines)
    pct = _pct(inv.withholding_pct, "La retención")
    return replace(inv, number=number, posted_on=posted, lines=lines, subtotal=t.subtotal,
                   vat_total=t.vat_total, total=t.total, withholding_pct=pct,
                   withholding_total=round2(t.subtotal * pct / HUNDRED),
                   notes=(inv.notes or "").strip() or None,
                   order_ids=tuple(sorted(set(inv.order_ids))))


# ---------------------------------------------------------------- amortización
@dataclass
class FixedAsset:
    description: str
    supplier_name: str
    number: str | None
    start_date: date
    annual_pct: Decimal
    value: Decimal
    expense_pct: Decimal = HUNDRED

    def accumulated(self, on: date) -> Decimal:
        """Amortización lineal acumulada hasta ese día, incluido, prorrateada por días."""
        if on < self.start_date:
            return ZERO
        years = Decimal(0)
        for y in range(self.start_date.year, on.year + 1):
            first, last = max(self.start_date, date(y, 1, 1)), min(on, date(y, 12, 31))
            length = (date(y + 1, 1, 1) - date(y, 1, 1)).days
            years += Decimal((last - first).days + 1) / length
        return min(self.value, round2(self.value * self.annual_pct / HUNDRED * years))

    def in_period(self, start: date, end: date) -> Decimal:
        return self.accumulated(end) - self.accumulated(date.fromordinal(start.toordinal() - 1))

    def deductible(self, start: date, end: date) -> Decimal:
        """Parte de la amortización del periodo que se deduce como gasto."""
        return round2(self.in_period(start, end) * self.expense_pct / HUNDRED)
