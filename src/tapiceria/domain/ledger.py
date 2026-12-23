"""Contabilidad por partida doble (Python puro).

Los asientos de ventas, gastos, cobros, pagos y amortización se calculan de sus documentos; nadie los teclea.
Los importes van con signo dentro del módulo: positivo al debe y negativo al haber.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal

from ..core.errors import ValidationError
from .accounting import Payment, parse_amount
from .expenses import ExpenseLine, FixedAsset, SupplierInvoice

ZERO = Decimal("0.00")
CUSTOMERS, SUPPLIERS, ADVANCES = "430", "400", "438"
VAT_OUT, VAT_IN, WITHHELD = "477", "472", "4751"
CASH, BANK = "570", "572"
GOODS, SERVICES, RETURNS = "700", "705", "708"
ASSETS, DEPRECIATION, ACCUMULATED = "213", "681", "281"
RESULT = "129"

MANUAL, CLOSING = "manual", "regularizacion"
# A igual fecha, orden de los asientos en el diario
SOURCES = ("venta", "gasto", "cobro", "pago", MANUAL, "amortizacion", CLOSING)


@dataclass
class Account:
    code: str
    name: str
    active: bool = True


@dataclass
class JournalLine:
    account: str
    debit: Decimal = ZERO
    credit: Decimal = ZERO

    @property
    def signed(self) -> Decimal:
        return self.debit - self.credit


@dataclass
class JournalEntry:
    entry_date: date
    concept: str
    lines: list[JournalLine] = field(default_factory=list)
    source: str = MANUAL
    source_id: int | None = None
    number: int | None = None              # correlativo por año; definitivo cuando se cierra el periodo
    period_id: int | None = None
    id: int | None = None

    @property
    def total(self) -> Decimal:
        return sum((ln.debit for ln in self.lines), ZERO)

    @property
    def balanced(self) -> bool:
        return sum((ln.signed for ln in self.lines), ZERO) == 0


def is_result(account: str) -> bool:
    """Cuentas de gastos (6) e ingresos (7): empiezan de cero cada año."""
    return account[0] in "67"


def _entry(when: date, concept: str, source: str, source_id: int | None,
           amounts: list[tuple[str, Decimal]]) -> JournalEntry:
    totals: dict[str, Decimal] = {}
    for account, amount in amounts:
        totals[account] = totals.get(account, ZERO) + amount
    lines = [JournalLine(a, v, ZERO) if v > 0 else JournalLine(a, ZERO, -v) for a, v in totals.items() if v]
    lines.sort(key=lambda ln: ln.debit == 0)                    # primero el debe
    return JournalEntry(when, concept[:250], lines, source, source_id)


# ---------------------------------------------------------------- asientos automáticos
@dataclass
class SalesPart:
    """Parte de una factura o rectificativa: servicio, producto o adelanto."""
    kind: str                              # servicio | producto | adelanto
    base: Decimal
    vat: Decimal


def sales_entry(doc_id: int, doc_type: str, number: str, when: date, customer: str,
                parts: list[SalesPart]) -> JournalEntry:
    """El adelanto no es ingreso hasta la factura final, que lo descuenta con líneas negativas."""
    refund = doc_type == "rectificativa"
    sign = -1 if refund else 1
    amounts = [(CUSTOMERS, sign * sum((p.base + p.vat for p in parts), ZERO))]
    for p in parts:
        account = (ADVANCES if p.kind == "adelanto" else RETURNS if refund
                   else GOODS if p.kind == "producto" else SERVICES)
        amounts += [(account, -sign * p.base), (VAT_OUT, -sign * p.vat)]
    label = "Rectificativa" if refund else "Factura"
    return _entry(when, f"{label} {number}, {customer}", "venta", doc_id, amounts)


def expense_entry(inv: SupplierInvoice, lines: list[ExpenseLine], accounts: dict[int, str]) -> JournalEntry:
    """`accounts`: cuenta de cada categoría. El IVA que no se deduce suma al gasto."""
    amounts = []
    for ln in lines:
        amounts += [(ASSETS if ln.is_asset else accounts[ln.category_id], ln.cost), (VAT_IN, ln.deductible_vat)]
    amounts += [(SUPPLIERS, -inv.payable), (WITHHELD, -inv.withholding_total)]
    label = "Factura" if inv.kind == "factura" else "Recibo"
    return _entry(inv.posted_on, f"{label} {inv.display_number}, {inv.supplier_name}", "gasto", inv.id, amounts)


def payment_entry(p: Payment) -> JournalEntry:
    money = CASH if p.method == "efectivo" else BANK
    label = f"{p.direction.capitalize()} {p.document_number or 'a cuenta'}, {p.party_name}"
    amounts = ([(money, p.amount), (CUSTOMERS, -p.amount)] if p.direction == "cobro"
               else [(SUPPLIERS, p.amount), (money, -p.amount)])
    return _entry(p.paid_on, label, p.direction, p.id, amounts)


def depreciation_entry(year: int, assets: list[tuple[date, FixedAsset]]) -> JournalEntry:
    """`assets`: (fecha de registro, bien). Lo amortizado antes de registrar el bien va en el año del registro."""
    start, end = date(year, 1, 1), date(year, 12, 31)
    total = ZERO
    for posted_on, a in assets:
        if posted_on.year == year:
            total += a.accumulated(end)
        elif posted_on.year < year:
            total += a.in_period(start, end)
    return _entry(end, f"Amortización de {year}", "amortizacion", year, [(DEPRECIATION, total), (ACCUMULATED, -total)])


def closing_entry(year: int, entries: list[JournalEntry]) -> JournalEntry:
    """Pasa los gastos e ingresos del año a resultados."""
    amounts = [(ln.account, -ln.signed) for e in entries if e.entry_date.year == year and e.source != CLOSING
               for ln in e.lines if is_result(ln.account)]
    amounts.append((RESULT, -sum((v for _, v in amounts), ZERO)))
    return _entry(date(year, 12, 31), f"Regularización de {year}", CLOSING, year, amounts)


def in_order(entries: list[JournalEntry]) -> list[JournalEntry]:
    """Ordena el diario y numera por año. Los de periodos cerrados conservan su número."""
    out = sorted((e for e in entries if e.lines), key=lambda e: (
        e.entry_date, e.number if e.period_id else 0, SOURCES.index(e.source), e.source_id or e.id or 0))
    last: dict[int, int] = {}
    for e in out:
        year = e.entry_date.year
        if e.period_id is None:
            e.number = last.get(year, 0) + 1
        last[year] = max(last.get(year, 0), e.number)
    return out


# ---------------------------------------------------------------- asientos manuales y plan de cuentas
def clean_manual(e: JournalEntry, accounts: dict[str, Account], today: date) -> JournalEntry:
    concept = (e.concept or "").strip()
    if not concept or len(concept) > 250:
        raise ValidationError("Escriba el concepto del asiento (250 caracteres como máximo).")
    if e.entry_date > today:
        raise ValidationError("La fecha del asiento no puede ser futura.")
    lines = []
    for i, ln in enumerate(e.lines, start=1):
        account = accounts.get(ln.account)
        if account is None or not account.active:
            raise ValidationError(f"Línea {i}: la cuenta «{ln.account}» no está en el plan de cuentas o no se usa.")
        if bool(ln.debit) == bool(ln.credit):
            raise ValidationError(f"Línea {i}: escriba un importe en el debe o en el haber, no en los dos.")
        amount = parse_amount(ln.debit or ln.credit, f"Línea {i}: el importe")
        lines.append(JournalLine(ln.account, amount, ZERO) if ln.debit else JournalLine(ln.account, ZERO, amount))
    out = JournalEntry(e.entry_date, concept, lines)
    if len(lines) < 2:
        raise ValidationError("Un asiento necesita al menos dos líneas.")
    if not out.balanced:
        credit = sum((ln.credit for ln in lines), ZERO)
        raise ValidationError(f"El asiento no cuadra: el debe suma {out.total} € y el haber {credit} €.")
    return out


def clean_account(a: Account) -> Account:
    code, name = (a.code or "").strip(), (a.name or "").strip()
    if not re.fullmatch(r"[1-7]\d{2,9}", code):
        raise ValidationError("El código de la cuenta debe tener entre 3 y 10 cifras y empezar por 1 a 7.")
    if not name or len(name) > 120:
        raise ValidationError("El nombre de la cuenta es obligatorio (120 caracteres como máximo).")
    return Account(code, name, a.active)


# ---------------------------------------------------------------- consultas
@dataclass
class TrialRow:
    account: str
    opening: Decimal = ZERO
    debit: Decimal = ZERO
    credit: Decimal = ZERO

    @property
    def balance(self) -> Decimal:
        return self.opening + self.debit - self.credit


def trial_balance(entries: list[JournalEntry], start: date, end: date) -> list[TrialRow]:
    """Sumas y saldos. El asiento de regularización no se incluye: se ven los gastos e ingresos del año.
    Los de años anteriores forman parte del saldo inicial de la cuenta 129."""
    rows: dict[str, TrialRow] = {}
    for e in entries:
        if e.source == CLOSING or e.entry_date > end:
            continue
        for ln in e.lines:
            old_result = is_result(ln.account) and e.entry_date.year < start.year
            account = RESULT if old_result else ln.account
            r = rows.setdefault(account, TrialRow(account))
            if e.entry_date < start:
                r.opening += ln.signed
            else:
                r.debit += ln.debit
                r.credit += ln.credit
    return [rows[a] for a in sorted(rows) if rows[a].opening or rows[a].debit or rows[a].credit]


def next_closing_limit(closed_until: date | None, first_entry: date | None) -> date | None:
    """Último día que puede abarcar el próximo cierre: no se salta un final de año sin regularizar."""
    start = closed_until + timedelta(days=1) if closed_until else first_entry
    return date(start.year, 12, 31) if start else None


def is_month_end(d: date) -> bool:
    return (d + timedelta(days=1)).day == 1
