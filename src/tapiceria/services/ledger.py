"""Contabilidad: diario, mayor, sumas y saldos, libros registro, asientos manuales y cierres.

- Los asientos de un periodo abierto se calculan de sus documentos cada vez, así que siempre coinciden con ellos.
- Al cerrar un periodo se guardan numerados y nada con fecha de ese periodo se puede registrar, corregir ni anular.
  Todo servicio que registra algo con efecto contable llama antes a `ensure_open`.
- El cierre de diciembre añade la regularización: gastos e ingresos pasan a la cuenta 129.
"""
from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal
from typing import Callable

from ..core import permissions
from ..core.errors import ConflictError, NotFoundError, ValidationError
from ..core.models import User
from ..domain.books import BOOKS, assets_book, expenses_book, sales_book
from ..domain.changes import diff
from ..domain.expenses import FixedAsset
from ..domain.ledger import (MANUAL, Account, JournalEntry, clean_account, clean_manual, closing_entry,
                             depreciation_entry, expense_entry, in_order, is_month_end, is_result,
                             next_closing_limit, payment_entry, trial_balance)
from ..domain.reports import Column, Report
from .company import get_company

ZERO = Decimal("0.00")
_START = date(1900, 1, 1)


def ensure_open(uow, *dates: date | None) -> None:
    """Impide tocar un periodo cerrado y, hasta el final de la transacción, que otra persona lo cierre."""
    uow.ledger.lock(exclusive=False)
    closed = uow.ledger.closed_until()
    for d in dates:
        if closed and d and d <= closed:
            raise ConflictError(
                f"El {d:%d/%m/%Y} está en un periodo contable cerrado (hasta el {closed:%d/%m/%Y}). Use una fecha "
                "posterior o pida que se reabra en «Libros contables», pestaña «Cierre».")


def insert_manual(uow, actor: User, entry: JournalEntry, today: date) -> int:
    """Guarda un asiento manual dentro de la transacción de quien llama."""
    clean = clean_manual(entry, {a.code: a for a in uow.ledger.accounts()}, today)
    ensure_open(uow, clean.entry_date)
    eid = uow.ledger.insert(clean, actor.id)
    uow.audit.log(actor.id, "asiento_alta", "journal_entries", eid, f"{clean.concept} {clean.total}"[:250])
    return eid


class LedgerService:
    def __init__(self, uow_factory: Callable, today: Callable[[], date] = date.today):
        self._uow = uow_factory
        self._today = today

    # ---------- diario ----------
    def _entries(self, uow, until: date) -> list[JournalEntry]:
        """Todos los asientos hasta esa fecha: los guardados y los que se calculan de los documentos."""
        until = min(until, self._today())
        closed = uow.ledger.closed_until()
        start = closed + timedelta(days=1) if closed else _START
        out = [e for e in uow.ledger.stored() if e.entry_date <= until]
        if start <= until:
            out += uow.ledger.sales_entries(start, until)
            out += [payment_entry(p) for p in uow.ledger.payments(start, until)]
            accounts = {c.id: c.account for c in uow.expenses.categories(include_inactive=True)}
            assets = []
            for inv, _, lines in uow.expenses.with_lines(_START, until):
                if inv.posted_on >= start:
                    out.append(expense_entry(inv, lines, accounts))
                assets += [(inv.posted_on, FixedAsset(ln.description, "", None, ln.asset_start, ln.asset_pct, ln.cost))
                           for ln in lines if ln.is_asset]
            if assets:
                first = min(posted for posted, _ in assets).year
                out += [depreciation_entry(y, assets) for y in range(max(first, start.year), until.year + 1)
                        if date(y, 12, 31) <= until]
        return in_order(out)

    def entries(self, actor: User, start: date, end: date) -> list[JournalEntry]:
        permissions.require(actor.role, "contabilidad.ver")
        with self._uow() as uow:
            return [e for e in self._entries(uow, end) if e.entry_date >= start]

    # ---------- asientos manuales ----------
    def manual_entries(self, actor: User) -> list[JournalEntry]:
        permissions.require(actor.role, "contabilidad.ver")
        with self._uow() as uow:
            return sorted((e for e in uow.ledger.stored() if e.source == MANUAL),
                          key=lambda e: (e.entry_date, e.id), reverse=True)

    def add_manual(self, actor: User, entry: JournalEntry) -> int:
        """Para lo que no nace de un documento: aportaciones, retiradas, impuestos pagados o saldos iniciales."""
        permissions.require(actor.role, "asientos.editar")
        with self._uow() as uow:
            return insert_manual(uow, actor, entry, self._today())

    def delete_manual(self, actor: User, entry_id: int) -> None:
        permissions.require(actor.role, "asientos.editar")
        with self._uow() as uow:
            found = uow.ledger.stored(entry_id)
            if not found or found[0].source != MANUAL:
                raise NotFoundError("Ese asiento manual no existe. Actualice la lista.")
            e = found[0]
            if uow.bank.has_entry(entry_id):
                raise ConflictError("Este asiento viene de un movimiento del banco. Deshágalo en Tesorería.")
            ensure_open(uow, e.entry_date)
            uow.ledger.delete(entry_id)
            text = "; ".join(f"{ln.account} {ln.debit}/{ln.credit}" for ln in e.lines)
            uow.audit.log(actor.id, "asiento_baja", "journal_entries", entry_id,
                          changes={"asiento": [f"{e.entry_date} {e.concept}: {text}", None]})

    # ---------- plan de cuentas ----------
    def accounts(self, actor: User) -> list[Account]:
        permissions.require(actor.role, "contabilidad.ver")
        with self._uow() as uow:
            return uow.ledger.accounts()

    def save_account(self, actor: User, account: Account) -> None:
        permissions.require(actor.role, "asientos.editar")
        clean = clean_account(account)
        with self._uow() as uow:
            old = next((a for a in uow.ledger.accounts() if a.code == clean.code), None)
            uow.ledger.save_account(clean)
            uow.audit.log(actor.id, "cuenta_contable", "accounts", None, clean.code,
                          changes=diff(old, clean, ("name", "active")) if old else None)

    # ---------- cierre ----------
    def closed_until(self, actor: User) -> date | None:
        permissions.require(actor.role, "contabilidad.ver")
        with self._uow() as uow:
            return uow.ledger.closed_until()

    def close(self, actor: User, until: date) -> int:
        """Cierra hasta esa fecha, incluida. Devuelve cuántos asientos quedan fijados."""
        permissions.require(actor.role, "asientos.editar")
        if not is_month_end(until):
            raise ValidationError("Un periodo se cierra siempre en el último día de un mes.")
        if until >= self._today():
            raise ValidationError("Solo se puede cerrar un periodo que ya haya terminado.")
        with self._uow() as uow:
            uow.ledger.lock(exclusive=True)
            closed = uow.ledger.closed_until()
            if closed and until <= closed:
                raise ConflictError(f"La contabilidad ya está cerrada hasta el {closed:%d/%m/%Y}.")
            entries = self._entries(uow, until)
            limit = next_closing_limit(closed, entries[0].entry_date if entries else None)
            if limit is None:
                raise ConflictError("No hay ningún asiento hasta esa fecha: no hay nada que cerrar.")
            if until > limit:
                raise ConflictError(f"Cierre antes el año {limit.year}, hasta el {limit:%d/%m/%Y}.")
            if until == date(until.year, 12, 31):
                entries = in_order([*entries, closing_entry(until.year, entries)])
            wrong = [e for e in entries if not e.balanced]
            if wrong:
                raise ConflictError(f"El asiento «{wrong[0].concept}» no cuadra. No se ha cerrado nada: avise de "
                                    "este fallo.")
            new = [e for e in entries if e.period_id is None]
            uow.ledger.close(until, actor.id, new)
            uow.audit.log(actor.id, "cierre_contable", "fiscal_periods", None, f"hasta {until} asientos={len(new)}")
            return len(new)

    def reopen(self, actor: User, reason: str) -> None:
        """Deshace el último cierre. Los asientos vuelven a calcularse de los documentos."""
        permissions.require(actor.role, "contabilidad.reabrir")
        reason = (reason or "").strip()
        if not reason or len(reason) > 200:
            raise ValidationError("Indique por qué se reabre (200 caracteres como máximo).")
        with self._uow() as uow:
            uow.ledger.lock(exclusive=True)
            closed = uow.ledger.closed_until()
            if closed is None:
                raise ConflictError("No hay ningún periodo cerrado.")
            uow.ledger.reopen_last()
            uow.audit.log(actor.id, "cierre_deshecho", "fiscal_periods", None, f"{closed}: {reason}")

    # ---------- informes ----------
    def company_info(self, actor: User) -> dict:
        permissions.require(actor.role, "contabilidad.ver")
        with self._uow() as uow:
            return get_company(uow).as_header()

    def _load(self, actor: User, start: date, end: date) -> tuple[list[JournalEntry], dict[str, str]]:
        permissions.require(actor.role, "contabilidad.ver")
        _check(start, end)
        with self._uow() as uow:
            return self._entries(uow, end), {a.code: a.name for a in uow.ledger.accounts()}

    def journal_report(self, actor: User, start: date, end: date) -> Report:
        entries, names = self._load(actor, start, end)
        rows = [(e.number, e.entry_date, e.concept, ln.account, names[ln.account], ln.debit or None, ln.credit or None)
                for e in entries if e.entry_date >= start for ln in e.lines]
        return self._report("Libro diario", start, end, [
            Column("Asiento", "int", 0.6), Column("Fecha", "date", 0.8), Column("Concepto", "text", 2.4),
            Column("Cuenta", "text", 0.6), Column("Nombre", "text", 2), Column("Debe", "money", 1),
            Column("Haber", "money", 1)], rows, (5, 6))

    def ledger_report(self, actor: User, account: str, start: date, end: date) -> Report:
        """Movimientos de una cuenta con su saldo. Positivo: deudor; negativo: acreedor."""
        entries, names = self._load(actor, start, end)
        if account not in names:
            raise ValidationError("Elija una cuenta del plan de cuentas.")
        opening = next((r.opening for r in trial_balance(entries, start, end) if r.account == account), ZERO)
        balance, rows = opening, [(None, start, "Saldo anterior", None, None, opening)]
        for e in entries:
            for ln in e.lines:
                if ln.account == account and e.entry_date >= start:
                    balance += ln.signed
                    rows.append((e.number, e.entry_date, e.concept, ln.debit or None, ln.credit or None, balance))
        rep = self._report(f"Mayor de la cuenta {account}", start, end, [
            Column("Asiento", "int", 0.6), Column("Fecha", "date", 0.8), Column("Concepto", "text", 3),
            Column("Debe", "money", 1), Column("Haber", "money", 1), Column("Saldo", "money", 1)], rows, (3, 4))
        rep.subtitle = f"{names[account]} · {rep.subtitle}"
        return rep

    def trial_report(self, actor: User, start: date, end: date) -> Report:
        entries, names = self._load(actor, start, end)
        if start.year != end.year:
            raise ValidationError("Las sumas y saldos se piden dentro de un mismo año.")
        rows = [(r.account, names[r.account], r.opening or None, r.debit, r.credit, max(r.balance, ZERO) or None,
                 max(-r.balance, ZERO) or None) for r in trial_balance(entries, start, end)]
        return self._report("Balance de sumas y saldos", start, end, [
            Column("Cuenta", "text", 0.6), Column("Nombre", "text", 2.4), Column("Saldo inicial", "money", 1),
            Column("Debe", "money", 1), Column("Haber", "money", 1), Column("Saldo deudor", "money", 1),
            Column("Saldo acreedor", "money", 1)], rows, (2, 3, 4, 5, 6))

    def result_report(self, actor: User, start: date, end: date) -> Report:
        entries, names = self._load(actor, start, end)
        if start.year != end.year:
            raise ValidationError("El resultado se pide dentro de un mismo año.")
        moves = [(r.account, r.credit - r.debit) for r in trial_balance(entries, start, end)
                 if is_result(r.account) and r.debit != r.credit]
        moves.sort(key=lambda m: (m[0][0] != "7", m[0]))
        rows = [("Ingreso" if a[0] == "7" else "Gasto", a, names[a], v) for a, v in moves]
        rep = self._report("Resultado", start, end, [
            Column("Tipo", "text", 0.8), Column("Cuenta", "text", 0.6), Column("Nombre", "text", 3),
            Column("Importe", "money", 1.2)], rows, (3,))
        rep.summary = [("La amortización se anota el 31 de diciembre de cada año", "")]
        return rep

    def book(self, actor: User, kind: str, start: date, end: date) -> Report:
        """Libros registro: ventas, gastos o bienes de inversión."""
        permissions.require(actor.role, "contabilidad.ver")
        if kind not in BOOKS:
            raise ValidationError("Ese libro no existe.")
        _check(start, end)
        with self._uow() as uow:
            cols, rows = (sales_book(uow.ledger.sales_book(start, end)) if kind == "ventas" else
                          expenses_book(uow.expenses.with_lines(start, end)) if kind == "gastos" else
                          assets_book(uow.expenses.assets(), start, end))
        return self._report(BOOKS[kind], start, end, cols, rows,
                            tuple(i for i, c in enumerate(cols) if c.kind == "money"))

    def _report(self, title: str, start: date, end: date, columns: list[Column], rows: list[tuple],
                summed: tuple[int, ...]) -> Report:
        totals = ["TOTAL" if c.kind == "text" and not any(x.kind == "text" for x in columns[:i]) else None
                  for i, c in enumerate(columns)]
        for i in summed:
            totals[i] = sum((r[i] or ZERO for r in rows), ZERO)
        return Report(title, f"Del {start:%d/%m/%Y} al {end:%d/%m/%Y}", columns, rows, tuple(totals),
                      generated_on=self._today())


def _check(start: date, end: date) -> None:
    if start > end:
        raise ValidationError("La fecha inicial es posterior a la final.")
