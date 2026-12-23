"""Cuentas y movimientos del banco."""
from __future__ import annotations

from datetime import date
from decimal import Decimal

from ..domain.accounting import Payment
from ..domain.bank import MATCHED, PENDING, BankAccount, BankTransaction

_PAYMENTS = (
    "SELECT p.*, COALESCE(c.name, s.name) AS party_name, COALESCE(d.full_number, i.number, o.number) AS document_number"
    " FROM payments p LEFT JOIN customers c ON c.id=p.customer_id LEFT JOIN suppliers s ON s.id=p.supplier_id"
    " LEFT JOIN sales_documents d ON d.id=p.sales_document_id LEFT JOIN purchase_orders o ON o.id=p.purchase_order_id"
    " LEFT JOIN supplier_invoices i ON i.id=p.supplier_invoice_id WHERE p.voided=0")


def _tx(r: dict) -> BankTransaction:
    return BankTransaction(r["booked_on"], r["amount"], r["concept"], r["balance"], r["status"], r["note"], r["entry_id"],
                           r["bank_account_id"], r["fingerprint"], r["id"])


class BankRepository:
    def __init__(self, conn):
        self._conn = conn

    def _all(self, sql, params=()) -> list[dict]:
        with self._conn.cursor() as cur:
            cur.execute(sql, params)
            return list(cur.fetchall())

    def _run(self, sql, params=()) -> int:
        with self._conn.cursor() as cur:
            cur.execute(sql, params)
            return cur.lastrowid

    # ---------- cuentas ----------
    def accounts(self) -> list[BankAccount]:
        return [BankAccount(r["name"], r["last4"], bool(r["active"]), r["id"])
                for r in self._all("SELECT * FROM bank_accounts ORDER BY active DESC, name")]

    def lock_account(self, account_id: int) -> BankAccount | None:
        rows = self._all("SELECT * FROM bank_accounts WHERE id=%s FOR UPDATE", (account_id,))
        return BankAccount(rows[0]["name"], rows[0]["last4"], bool(rows[0]["active"]), account_id) if rows else None

    def save_account(self, a: BankAccount) -> int:
        if a.id is None:
            return self._run("INSERT INTO bank_accounts (name, last4, active) VALUES (%s,%s,%s)",
                             (a.name, a.last4, a.active))
        self._run("UPDATE bank_accounts SET name=%s, last4=%s, active=%s WHERE id=%s", (a.name, a.last4, a.active, a.id))
        return a.id

    # ---------- movimientos ----------
    def add(self, account_id: int, transactions: list[BankTransaction], user_id: int) -> int:
        """Guarda los que no estaban. Devuelve cuántos son nuevos."""
        known = {r["fingerprint"] for r in self._all(
            "SELECT fingerprint FROM bank_transactions WHERE bank_account_id=%s", (account_id,))}
        new = [t for t in transactions if t.fingerprint not in known]
        with self._conn.cursor() as cur:
            for t in new:
                cur.execute("INSERT INTO bank_transactions (bank_account_id, booked_on, amount, concept, balance,"
                            " fingerprint, imported_by) VALUES (%s,%s,%s,%s,%s,%s,%s)",
                            (account_id, t.booked_on, t.amount, t.concept, t.balance, t.fingerprint, user_id))
        return len(new)

    def transactions(self, account_id: int, pending_only: bool = False) -> list[BankTransaction]:
        return [_tx(r) for r in self._all(
            "SELECT * FROM bank_transactions WHERE bank_account_id=%s" + (" AND status=%s" if pending_only else "")
            + " ORDER BY booked_on DESC, id DESC", (account_id, PENDING) if pending_only else (account_id,))]

    def get(self, tx_id: int, for_update: bool = False) -> BankTransaction | None:
        rows = self._all("SELECT * FROM bank_transactions WHERE id=%s" + (" FOR UPDATE" if for_update else ""), (tx_id,))
        return _tx(rows[0]) if rows else None

    def set_status(self, tx_id: int, status: str, note: str | None = None, entry_id: int | None = None) -> None:
        self._run("UPDATE bank_transactions SET status=%s, note=%s, entry_id=%s WHERE id=%s",
                  (status, note, entry_id, tx_id))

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
    def unmatched_payments(self, direction: str | None = None) -> list[Payment]:
        """Los que deberían aparecer en el banco (todos menos los de efectivo) y aún no se han conciliado."""
        where = " AND p.bank_transaction_id IS NULL AND p.method<>'efectivo'" + (" AND p.direction=%s" if direction else "")
        return [Payment.from_row(r) for r in self._all(_PAYMENTS + where + " ORDER BY p.paid_on, p.id",
                                                       (direction,) if direction else ())]

    def matched_payments(self, tx_id: int) -> list[Payment]:
        return [Payment.from_row(r) for r in self._all(_PAYMENTS + " AND p.bank_transaction_id=%s ORDER BY p.id", (tx_id,))]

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
