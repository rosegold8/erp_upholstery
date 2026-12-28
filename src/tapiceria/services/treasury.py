"""Tesorería: extractos del banco, conciliación y previsión de cobros y pagos.

- Importar un extracto solo guarda los movimientos. Ninguno se concilia sin que lo confirme una persona.
- Confirmar enlaza el movimiento con cobros o pagos ya registrados, o registra los que falten con la fecha del banco.
- Lo que no es de un cliente ni de un proveedor (comisiones, impuestos, retiradas) se anota en una cuenta contable.
"""
from __future__ import annotations

import io
import zipfile
from datetime import date
from decimal import Decimal
from typing import Callable

from openpyxl import load_workbook
from openpyxl.utils.exceptions import InvalidFileException

from ..core import permissions
from ..core.errors import ConflictError, NotFoundError, ValidationError
from ..core.models import User
from ..domain.accounting import OpenItem, Payment
from ..domain.bank import (DISCARDED, NOT_READ, PENDING, POSTED, BankAccount, BankTransaction, Candidate, Statement,
                           allocate, candidates, clean_bank_account, decode, forecast, parse_rows, parse_text)
from ..domain.changes import diff
from ..domain.ledger import BANK, Account, JournalEntry, JournalLine
from ..domain.reports import Column, Report
from .accounting import collect, pay
from .company import get_company
from .ledger import ensure_open, insert_manual
from ..domain.tax import ZERO

MAX_FILE = 10 * 1024 * 1024


def read_statement(data: bytes) -> Statement:
    if len(data) > MAX_FILE:
        raise ValidationError("El fichero es demasiado grande para ser un extracto (10 MB como máximo).")
    if data[:4] == b"\xd0\xcf\x11\xe0":
        raise ValidationError("Es un Excel antiguo (.xls). Ábralo, guárdelo como .xlsx e inténtelo otra vez.")
    if data[:2] == b"PK":
        try:
            book = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
            return parse_rows([list(r) for r in book.worksheets[0].iter_rows(values_only=True)])
        except (InvalidFileException, zipfile.BadZipFile, KeyError, IndexError, ValueError):
            raise ValidationError(NOT_READ) from None
    if b"\x00" in data or data[:5] == b"%PDF-":
        raise ValidationError(NOT_READ)
    return parse_text(decode(data))


class TreasuryService:
    def __init__(self, uow_factory: Callable, today: Callable[[], date] = date.today):
        self._uow = uow_factory
        self._today = today

    # ---------- cuentas ----------
    def accounts(self, actor: User) -> list[BankAccount]:
        permissions.require(actor.role, "contabilidad.ver")
        with self._uow() as uow:
            return uow.bank.accounts()

    def save_account(self, actor: User, account: BankAccount) -> int:
        permissions.require(actor.role, "tesoreria.editar")
        clean = clean_bank_account(account)
        with self._uow() as uow:
            others = {a.id: a for a in uow.bank.accounts()}
            if any(a.name.casefold() == clean.name.casefold() and a.id != clean.id for a in others.values()):
                raise ConflictError(f"Ya existe la cuenta «{clean.name}».")
            old = others.get(clean.id)
            account_id = uow.bank.save_account(clean)
            uow.audit.log(actor.id, "cuenta_bancaria", "bank_accounts", account_id, clean.name,
                          changes=diff(old, clean, ("name", "last4", "active")) if old else None)
            return account_id

    # ---------- extractos ----------
    def import_statement(self, actor: User, account_id: int, data: bytes) -> tuple[int, int]:
        """Devuelve (movimientos nuevos, movimientos que ya estaban)."""
        permissions.require(actor.role, "tesoreria.editar")
        statement = read_statement(data)
        if max(t.booked_on for t in statement.transactions) > self._today():
            raise ValidationError("El extracto tiene movimientos con fecha futura. Revise el fichero.")
        with self._uow() as uow:
            account = uow.bank.lock_account(account_id)
            if account is None:
                raise NotFoundError("La cuenta bancaria no existe.")
            if account.last4 and statement.last4 and account.last4 != statement.last4:
                raise ConflictError(f"El extracto es de la cuenta acabada en {statement.last4}, y «{account.name}» acaba "
                                    f"en {account.last4}. Elija la cuenta correcta.")
            new = uow.bank.add(account_id, statement.transactions, actor.id)
            uow.audit.log(actor.id, "extracto_importado", "bank_accounts", account_id,
                          f"{account.name}: {new} movimientos nuevos")
            return new, len(statement.transactions) - new

    def transactions(self, actor: User, account_id: int, pending_only: bool = False) -> list[BankTransaction]:
        permissions.require(actor.role, "contabilidad.ver")
        with self._uow() as uow:
            return uow.bank.transactions(account_id, pending_only)

    # ---------- conciliación ----------
    @staticmethod
    def _open(uow, direction: str) -> list[OpenItem]:
        return uow.payments.open_invoices() if direction == "cobro" else uow.payments.open_purchases()

    def proposals(self, actor: User, tx_id: int) -> list[Candidate]:
        """Cobros, pagos y documentos que pueden corresponder a ese movimiento, los que coinciden primero."""
        permissions.require(actor.role, "contabilidad.ver")
        with self._uow() as uow:
            t = self._must_get(uow, tx_id)
            return self._candidates(uow, t) if t.status == PENDING else []

    def _candidates(self, uow, t: BankTransaction) -> list[Candidate]:
        return candidates(t, uow.bank.unmatched_payments(t.direction), self._open(uow, t.direction))

    def confirm(self, actor: User, tx_id: int, chosen: list[tuple[str, int]], method: str = "transferencia") -> None:
        """`chosen`: (tipo, id) de las propuestas elegidas. Deben sumar el movimiento."""
        permissions.require(actor.role, "tesoreria.editar")
        permissions.require(actor.role, "contabilidad.editar")
        if method == "efectivo":
            raise ValidationError("Un movimiento del banco no puede ser en efectivo.")
        with self._uow() as uow:
            t = self._pending(uow, tx_id)
            known = {(c.kind, c.ref_id): c for c in self._candidates(uow, t)}
            if len(set(chosen)) != len(chosen) or not set(chosen) <= set(known):
                raise ConflictError("Alguna propuesta ya no está disponible. Actualice la pantalla.")
            picked = [known[c] for c in chosen]
            ids = []
            for c, amount in zip(picked, allocate(t, picked)):
                if c.kind == "registrado":
                    current = uow.payments.get(c.ref_id, for_update=True)
                    if current.voided or uow.bank.is_matched(c.ref_id):
                        raise ConflictError("Ese cobro o pago se acaba de anular o conciliar. Actualice la pantalla.")
                    ids.append(c.ref_id)
                elif t.direction == "cobro":
                    ids.append(collect(uow, actor, Payment("cobro", amount, method, t.booked_on, customer_id=c.party_id,
                                                           sales_document_id=c.ref_id), self._today()))
                else:
                    target = {"factura": "supplier_invoice_id", "pedido": "purchase_order_id"}[c.kind]
                    ids.append(pay(uow, actor, Payment("pago", amount, method, t.booked_on, supplier_id=c.party_id,
                                                       **{target: c.ref_id}), self._today()))
            uow.bank.link(tx_id, ids)
            uow.audit.log(actor.id, "conciliacion", "bank_transactions", tx_id, f"{t.amount} movimientos={ids}"[:250])

    def posting_accounts(self, actor: User) -> list[Account]:
        permissions.require(actor.role, "contabilidad.ver")
        with self._uow() as uow:
            return [a for a in uow.ledger.accounts() if a.active and a.code != BANK]

    def post_to_account(self, actor: User, tx_id: int, account: str, concept: str) -> None:
        """Anota el movimiento con un asiento contra esa cuenta: comisiones, impuestos, retiradas, préstamos…"""
        permissions.require(actor.role, "tesoreria.editar")
        permissions.require(actor.role, "asientos.editar")
        if account == BANK:
            raise ValidationError("Elija una cuenta distinta de la del banco.")
        with self._uow() as uow:
            t = self._pending(uow, tx_id)
            amount = abs(t.amount)
            debit, credit = (BANK, account) if t.amount > 0 else (account, BANK)
            entry_id = insert_manual(uow, actor, JournalEntry(t.booked_on, concept, [
                JournalLine(debit, amount), JournalLine(credit, ZERO, amount)]), self._today())
            uow.bank.set_status(tx_id, POSTED, f"Cuenta {account}", entry_id)

    def discard(self, actor: User, tx_id: int, reason: str) -> None:
        """Lo aparta sin efecto contable, por ejemplo si es un gasto personal en una cuenta compartida."""
        permissions.require(actor.role, "tesoreria.editar")
        reason = (reason or "").strip()
        if not reason or len(reason) > 200:
            raise ValidationError("Indique por qué se descarta (200 caracteres como máximo).")
        with self._uow() as uow:
            self._pending(uow, tx_id)
            uow.bank.set_status(tx_id, DISCARDED, reason)
            uow.audit.log(actor.id, "movimiento_descartado", "bank_transactions", tx_id, reason)

    def undo(self, actor: User, tx_id: int) -> None:
        """Vuelve a dejarlo pendiente. Los cobros y pagos registrados se conservan; el asiento propio se borra."""
        permissions.require(actor.role, "tesoreria.editar")
        with self._uow() as uow:
            t = self._must_get(uow, tx_id, for_update=True)
            if t.status == PENDING:
                raise ConflictError("Este movimiento ya está pendiente.")
            if t.entry_id:
                ensure_open(uow, t.booked_on)
            uow.bank.unlink(tx_id)
            if t.entry_id:
                uow.ledger.delete(t.entry_id)
            uow.audit.log(actor.id, "conciliacion_deshecha", "bank_transactions", tx_id, f"{t.status} {t.amount}")

    def detail(self, actor: User, tx_id: int) -> str:
        """Con qué se concilió, para mostrarlo."""
        permissions.require(actor.role, "contabilidad.ver")
        with self._uow() as uow:
            t = self._must_get(uow, tx_id)
            linked = [f"{p.direction} {p.document_number or 'a cuenta'}, {p.party_name}"
                      for p in uow.bank.matched_payments(tx_id)]
            return "; ".join(linked) or t.note or ""

    # ---------- informes ----------
    def company_info(self, actor: User) -> dict:
        permissions.require(actor.role, "contabilidad.ver")
        with self._uow() as uow:
            return get_company(uow).as_header()

    def not_in_bank(self, actor: User) -> Report:
        """Cobros y pagos registrados, no en efectivo, que no se han encontrado en ningún extracto."""
        permissions.require(actor.role, "contabilidad.ver")
        with self._uow() as uow:
            rows = [(p.paid_on, p.direction.capitalize(), p.party_name, p.document_number or "a cuenta",
                     p.amount if p.direction == "cobro" else -p.amount) for p in uow.bank.unmatched_payments()]
        return Report("Cobros y pagos sin conciliar", f"A {self._today():%d/%m/%Y}", [
            Column("Fecha", "date", 0.8), Column("Tipo", "text", 0.6), Column("Cliente o proveedor", "text", 2),
            Column("Documento", "text", 1.2), Column("Importe", "money", 1)], rows,
            ("TOTAL", None, None, None, sum((r[4] for r in rows), ZERO)), generated_on=self._today())

    def forecast_report(self, actor: User, opening: Decimal | None = None) -> Report:
        """Previsión a 30, 60 y 90 días. `opening`: saldo de partida; si falta, el último saldo de los extractos."""
        permissions.require(actor.role, "contabilidad.ver")
        with self._uow() as uow:
            incoming, outgoing = self._open(uow, "cobro"), self._open(uow, "pago")
            balances = uow.bank.balances()
        if opening is None:
            opening = sum((b for _, _, b in balances), ZERO)
            source = ("Saldo de partida: " + "; ".join(f"{a.name}, a {d:%d/%m/%Y}" for a, d, _ in balances) if balances
                      else "Saldo de partida: 0 €, porque ningún extracto trae el saldo. Escríbalo arriba")
        else:
            source = "Saldo de partida escrito a mano"
        rows = [("Saldo de partida", None, None, opening), *forecast(incoming, outgoing, opening, self._today())]
        return Report("Previsión de cobros y pagos", f"A {self._today():%d/%m/%Y}", [
            Column("Vencimiento", "text", 1.4), Column("Cobros", "money", 1), Column("Pagos", "money", 1),
            Column("Saldo previsto", "money", 1.2)], rows,
            ("TOTAL", sum((r[1] or ZERO for r in rows), ZERO), sum((r[2] or ZERO for r in rows), ZERO), None),
            [(source, ""), ("Cuenta las facturas emitidas y recibidas y los pedidos recibidos sin factura. No incluye "
                            "impuestos, cuotas ni gastos que aún no se han registrado", "")], self._today())

    # ---------- utilidades ----------
    @staticmethod
    def _must_get(uow, tx_id: int, for_update: bool = False) -> BankTransaction:
        t = uow.bank.get(tx_id, for_update)
        if t is None:
            raise NotFoundError("El movimiento no existe.")
        return t

    def _pending(self, uow, tx_id: int) -> BankTransaction:
        t = self._must_get(uow, tx_id, for_update=True)
        if t.status != PENDING:
            raise ConflictError("Este movimiento ya no está pendiente. Actualice la pantalla.")
        return t
