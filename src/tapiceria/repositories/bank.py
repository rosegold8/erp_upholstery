"""Cuentas y movimientos del banco."""
from __future__ import annotations

from datetime import date
from decimal import Decimal

from ..domain.accounting import Payment
from ..domain.bank import MATCHED, PENDING, BankAccount, BankTransaction
from .base import Repository, Where
from .shared import PAYMENT_SELECT


def _tx(r: dict) -> BankTransaction:
    return BankTransaction(r["booked_on"], r["amount"], r["concept"], r["balance"], r["status"], r["note"], r["entry_id"],
                           r["bank_account_id"], r["fingerprint"], r["id"])


def _account(r: dict) -> BankAccount:
    return BankAccount(r["name"], r["last4"], bool(r["active"]), r["id"])


class BankRepository(Repository):
    # ---------- cuentas ----------
    def accounts(self) -> list[BankAccount]:
        return [_account(r) for r in self._all("SELECT * FROM bank_accounts ORDER BY active DESC, name")]

    def lock_account(self, account_id: int) -> BankAccount | None:
        row = self._one("SELECT * FROM bank_accounts WHERE id=%s FOR UPDATE", (account_id,))
        return _account(row) if row else None

    def save_account(self, a: BankAccount) -> int:
        values = {"name": a.name, "last4": a.last4, "active": a.active}
        if a.id is None:
            return self._insert("bank_accounts", **values)
        self._update("bank_accounts", a.id, **values)
        return a.id

    # ---------- movimientos ----------
    def add(self, account_id: int, transactions: list[BankTransaction], user_id: int) -> int:
        """Guarda los que no estaban. Devuelve cuántos son nuevos."""
        known = {r["fingerprint"] for r in self._all(
            "SELECT fingerprint FROM bank_transactions WHERE bank_account_id=%s", (account_id,))}
        new = [t for t in transactions if t.fingerprint not in known]
        for t in new:
            self._insert("bank_transactions", bank_account_id=account_id, booked_on=t.booked_on, amount=t.amount,
                         concept=t.concept, balance=t.balance, fingerprint=t.fingerprint, imported_by=user_id)
        return len(new)

    def transactions(self, account_id: int, pending_only: bool = False) -> list[BankTransaction]:
        where = Where().add("bank_account_id=%s", account_id)
        if pending_only:
            where.add("status=%s", PENDING)
        return [_tx(r) for r in self._all(f"SELECT * FROM bank_transactions{where} ORDER BY booked_on DESC, id DESC",
                                          where.params)]

    def get(self, tx_id: int, for_update: bool = False) -> BankTransaction | None:
        row = self._one("SELECT * FROM bank_transactions WHERE id=%s" + (" FOR UPDATE" if for_update else ""), (tx_id,))
        return _tx(row) if row else None

    def set_status(self, tx_id: int, status: str, note: str | None = None, entry_id: int | None = None) -> None:
        self._update("bank_transactions", tx_id, status=status, note=note, entry_id=entry_id)

    def balances(self) -> list[tuple[BankAccount, date, Decimal]]:
        """Último saldo conocido de cada cuenta en uso."""
        out = []
        for a in self.accounts():
            rows = self._all("SELECT booked_on, balance FROM bank_transactions WHERE bank_account_id=%s"
                             " AND balance IS NOT NULL ORDER BY booked_on DESC, id DESC LIMIT 1", (a.id,))
            if rows and a.active:
                out.append((a, rows[0]["booked_on"], rows[0]["balance"]))
        return out

    # ---------- cobros y pagos ----------
    def _payments(self, where: Where) -> list[Payment]:
        where.add("p.voided=0")
        return [Payment.from_row(r) for r in self._all(f"{PAYMENT_SELECT}{where} ORDER BY p.paid_on, p.id",
                                                       where.params)]

    def unmatched_payments(self, direction: str | None = None) -> list[Payment]:
        """Los que deberían aparecer en el banco (todos menos los de efectivo) y aún no se han conciliado."""
        where = Where().add("p.bank_transaction_id IS NULL AND p.method<>'efectivo'")
        return self._payments(where.opt("p.direction=%s", direction))

    def matched_payments(self, tx_id: int) -> list[Payment]:
        return self._payments(Where().add("p.bank_transaction_id=%s", tx_id))

    def link(self, tx_id: int, payment_ids: list[int]) -> None:
        for pid in payment_ids:
            self._run("UPDATE payments SET bank_transaction_id=%s WHERE id=%s", (tx_id, pid))
        self.set_status(tx_id, MATCHED)

    def unlink(self, tx_id: int) -> None:
        self._run("UPDATE payments SET bank_transaction_id=NULL WHERE bank_transaction_id=%s", (tx_id,))
        self.set_status(tx_id, PENDING)

    def is_matched(self, payment_id: int) -> bool:
        return bool(self._all("SELECT id FROM payments WHERE id=%s AND bank_transaction_id IS NOT NULL", (payment_id,)))

    def has_entry(self, entry_id: int) -> bool:
        return bool(self._all("SELECT id FROM bank_transactions WHERE entry_id=%s", (entry_id,)))
