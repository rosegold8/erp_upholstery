"""Plan de cuentas, asientos guardados, cierres y lectura de los documentos que generan asientos."""
from __future__ import annotations

from datetime import date
from decimal import Decimal

from ..domain.accounting import Payment
from ..domain.books import SalesEntry
from ..domain.ledger import Account, JournalEntry, JournalLine, SalesPart, sales_entry

_ISSUED = "d.doc_type IN ('factura','rectificativa') AND d.status IN ('emitido','anulado')"
_TAX_DATE = "COALESCE(d.operation_date, d.issue_date)"


class LedgerRepository:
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

    # ---------- cierres ----------
    def lock(self, exclusive: bool) -> None:
        """Quien registra algo comparte el bloqueo; quien cierra lo pide en exclusiva y espera a los demás."""
        self._all("SELECT v FROM settings WHERE k='accounting_lock' "
                  + ("FOR UPDATE" if exclusive else "LOCK IN SHARE MODE"))

    def closed_until(self) -> date | None:
        return self._all("SELECT MAX(closed_until) AS d FROM fiscal_periods")[0]["d"]

    def close(self, until: date, user_id: int, numbered: list[JournalEntry]) -> None:
        pid = self._run("INSERT INTO fiscal_periods (closed_until, closed_by) VALUES (%s,%s)", (until, user_id))
        for e in numbered:
            if e.id is not None:
                self._run("UPDATE journal_entries SET period_id=%s, number=%s WHERE id=%s", (pid, e.number, e.id))
            else:
                e.period_id = pid
                self.insert(e, user_id)

    def reopen_last(self) -> None:
        pid = self._all("SELECT id FROM fiscal_periods ORDER BY closed_until DESC LIMIT 1")[0]["id"]
        self._run("DELETE FROM journal_entries WHERE period_id=%s AND source<>'manual'", (pid,))
        self._run("UPDATE journal_entries SET period_id=NULL, number=NULL WHERE period_id=%s", (pid,))
        self._run("DELETE FROM fiscal_periods WHERE id=%s", (pid,))

    # ---------- plan de cuentas ----------
    def accounts(self) -> list[Account]:
        return [Account(r["code"], r["name"], bool(r["active"]))
                for r in self._all("SELECT * FROM accounts ORDER BY code")]

    def save_account(self, a: Account) -> None:
        self._run("INSERT INTO accounts (code, name, active) VALUES (%s,%s,%s)"
                  " ON DUPLICATE KEY UPDATE name=VALUES(name), active=VALUES(active)", (a.code, a.name, a.active))

    # ---------- asientos guardados ----------
    def stored(self, entry_id: int | None = None) -> list[JournalEntry]:
        where, params = ("", ()) if entry_id is None else (" WHERE e.id=%s", (entry_id,))
        out: dict[int, JournalEntry] = {}
        for r in self._all("SELECT e.*, l.account, l.debit, l.credit FROM journal_entries e"
                           " JOIN journal_lines l ON l.entry_id=e.id" + where + " ORDER BY e.id, l.id", params):
            e = out.setdefault(r["id"], JournalEntry(r["entry_date"], r["concept"], [], r["source"], r["source_id"],
                                                     r["number"], r["period_id"], r["id"]))
            e.lines.append(JournalLine(r["account"], r["debit"], r["credit"]))
        return list(out.values())

    def insert(self, e: JournalEntry, user_id: int) -> int:
        eid = self._run("INSERT INTO journal_entries (number, entry_date, concept, source, source_id, period_id,"
                        " created_by) VALUES (%s,%s,%s,%s,%s,%s,%s)",
                        (e.number, e.entry_date, e.concept, e.source, e.source_id, e.period_id, user_id))
        with self._conn.cursor() as cur:
            cur.executemany("INSERT INTO journal_lines (entry_id, account, debit, credit) VALUES (%s,%s,%s,%s)",
                            [(eid, ln.account, ln.debit, ln.credit) for ln in e.lines])
        return eid

    def delete(self, entry_id: int) -> None:
        self._run("DELETE FROM journal_entries WHERE id=%s", (entry_id,))

    # ---------- documentos ----------
    def sales_entries(self, start: date, end: date) -> list[JournalEntry]:
        docs: dict[int, tuple] = {}
        for r in self._all(
                "SELECT d.id, d.doc_type, d.full_number, d.issue_date, c.name,"
                " CASE WHEN l.advance_id IS NOT NULL OR d.is_advance=1 OR (d.doc_type='rectificativa' AND p.is_advance=1)"
                "  THEN 'adelanto' ELSE COALESCE(pr.kind,'servicio') END AS part,"
                " SUM(l.line_subtotal) AS base, SUM(l.line_vat) AS vat"
                " FROM sales_documents d JOIN sales_document_lines l ON l.document_id=d.id"
                " JOIN customers c ON c.id=d.customer_id LEFT JOIN sales_documents p ON p.id=d.parent_id"
                " LEFT JOIN products pr ON pr.id=l.product_id"
                f" WHERE {_ISSUED} AND d.issue_date BETWEEN %s AND %s GROUP BY d.id, part ORDER BY d.id, part",
                (start, end)):
            head = (r["id"], r["doc_type"], r["full_number"], r["issue_date"], r["name"])
            docs.setdefault(r["id"], (head, []))[1].append(SalesPart(r["part"], r["base"], r["vat"]))
        return [sales_entry(*head, parts) for head, parts in docs.values()]

    def payments(self, start: date, end: date) -> list[Payment]:
        return [Payment.from_row(r) for r in self._all(
            "SELECT p.*, COALESCE(c.name, s.name) AS party_name,"
            " COALESCE(d.full_number, i.number, o.number) AS document_number FROM payments p"
            " LEFT JOIN customers c ON c.id=p.customer_id LEFT JOIN suppliers s ON s.id=p.supplier_id"
            " LEFT JOIN sales_documents d ON d.id=p.sales_document_id"
            " LEFT JOIN purchase_orders o ON o.id=p.purchase_order_id"
            " LEFT JOIN supplier_invoices i ON i.id=p.supplier_invoice_id"
            " WHERE p.voided=0 AND p.paid_on BETWEEN %s AND %s ORDER BY p.id", (start, end))]

    def sales_book(self, start: date, end: date) -> list[SalesEntry]:
        """Facturas emitidas por fecha de operación y tipo de IVA, con los datos que quedaron fijados."""
        out = []
        for r in self._all(
                "SELECT d.id, d.doc_type, COALESCE(d.fiscal_type,'') AS fiscal_type, d.full_number, d.issue_date,"
                f" {_TAX_DATE} AS tax_date, COALESCE(p.name, c.name) AS name,"
                " COALESCE(p.tax_id, c.tax_id, '') AS tax_id, l.vat_rate,"
                " SUM(l.line_subtotal) AS base, SUM(l.line_vat) AS vat"
                " FROM sales_documents d JOIN sales_document_lines l ON l.document_id=d.id"
                " JOIN customers c ON c.id=d.customer_id"
                " LEFT JOIN invoice_parties p ON p.document_id=d.id AND p.party='cliente'"
                f" WHERE {_ISSUED} AND {_TAX_DATE} BETWEEN %s AND %s"
                " GROUP BY d.id, l.vat_rate ORDER BY tax_date, d.id, l.vat_rate", (start, end)):
            sign = Decimal(-1 if r["doc_type"] == "rectificativa" else 1)
            out.append(SalesEntry(r["fiscal_type"], r["full_number"], r["issue_date"], r["tax_date"], r["name"],
                                  r["tax_id"], r["vat_rate"], sign * r["base"], sign * r["vat"]))
        return out
