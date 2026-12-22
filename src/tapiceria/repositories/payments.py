"""Acceso a datos de cobros/pagos, saldos y partidas pendientes."""
from __future__ import annotations

from datetime import date
from decimal import Decimal

from ..domain.accounting import BalanceRow, OpenItem, Payment, StatementLine

_PAY_SELECT = (
    "SELECT p.*, COALESCE(c.name, s.name) AS party_name,"
    " COALESCE(d.full_number, o.number) AS document_number, u.full_name AS user_name"
    " FROM payments p LEFT JOIN customers c ON c.id=p.customer_id"
    " LEFT JOIN suppliers s ON s.id=p.supplier_id"
    " LEFT JOIN sales_documents d ON d.id=p.sales_document_id"
    " LEFT JOIN purchase_orders o ON o.id=p.purchase_order_id"
    " JOIN users u ON u.id=p.user_id")


class PaymentsRepository:
    def __init__(self, conn):
        self._conn = conn

    def _all(self, sql, params=()) -> list[dict]:
        with self._conn.cursor() as cur:
            cur.execute(sql, params)
            return list(cur.fetchall())

    def _scalar(self, sql, params=()):
        rows = self._all(sql, params)
        return list(rows[0].values())[0] if rows else None

    # ---------- escritura ----------
    def insert(self, p: Payment) -> int:
        with self._conn.cursor() as cur:
            cur.execute(
                "INSERT INTO payments (direction, customer_id, supplier_id, sales_document_id,"
                " purchase_order_id, amount, method, paid_on, notes, user_id)"
                " VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                (p.direction, p.customer_id, p.supplier_id, p.sales_document_id,
                 p.purchase_order_id, p.amount, p.method, p.paid_on, p.notes, p.user_id))
            return cur.lastrowid

    def get(self, payment_id: int, for_update: bool = False) -> Payment | None:
        if for_update:
            rows = self._all("SELECT p.*, NULL AS party_name, NULL AS document_number,"
                             " NULL AS user_name FROM payments p WHERE p.id=%s FOR UPDATE",
                             (payment_id,))
        else:
            rows = self._all(_PAY_SELECT + " WHERE p.id=%s", (payment_id,))
        return Payment.from_row(rows[0]) if rows else None

    def void(self, payment_id: int, reason: str) -> None:
        with self._conn.cursor() as cur:
            cur.execute("UPDATE payments SET voided=1, void_reason=%s WHERE id=%s",
                        (reason, payment_id))

    # ---------- consultas ----------
    def paid_for_document(self, doc_id: int) -> Decimal:
        return Decimal(self._scalar(
            "SELECT COALESCE(SUM(amount),0) FROM payments WHERE sales_document_id=%s"
            " AND direction='cobro' AND voided=0", (doc_id,)))

    def paid_for_order(self, order_id: int) -> Decimal:
        return Decimal(self._scalar(
            "SELECT COALESCE(SUM(amount),0) FROM payments WHERE purchase_order_id=%s"
            " AND direction='pago' AND voided=0", (order_id,)))

    def list(self, direction: str | None = None, party_id: int | None = None,
             date_from: date | None = None, date_to: date | None = None,
             include_voided: bool = False, limit: int = 500) -> list[Payment]:
        sql, params = _PAY_SELECT + " WHERE 1=1", []
        if direction:
            sql += " AND p.direction=%s"
            params.append(direction)
            if party_id is not None:
                sql += " AND p." + ("customer_id" if direction == "cobro" else "supplier_id") + "=%s"
                params.append(party_id)
        if not include_voided:
            sql += " AND p.voided=0"
        if date_from:
            sql += " AND p.paid_on >= %s"
            params.append(date_from)
        if date_to:
            sql += " AND p.paid_on <= %s"
            params.append(date_to)
        sql += " ORDER BY p.paid_on DESC, p.id DESC LIMIT %s"
        params.append(int(limit))
        return [Payment.from_row(r) for r in self._all(sql, params)]

    def customer_balances(self) -> list[BalanceRow]:
        rows = self._all(
            "SELECT c.id, c.name,"
            " COALESCE((SELECT SUM(CASE WHEN d.doc_type='factura' THEN d.total ELSE -d.total END)"
            "  FROM sales_documents d WHERE d.customer_id=c.id"
            "  AND d.doc_type IN ('factura','rectificativa')"
            "  AND d.status IN ('emitido','anulado')),0) AS billed,"
            " COALESCE((SELECT SUM(p.amount) FROM payments p WHERE p.customer_id=c.id"
            "  AND p.direction='cobro' AND p.voided=0),0) AS paid"
            " FROM customers c ORDER BY c.name")
        return [BalanceRow(r["id"], r["name"], Decimal(r["billed"]), Decimal(r["paid"]))
                for r in rows]

    def supplier_balances(self) -> list[BalanceRow]:
        rows = self._all(
            "SELECT s.id, s.name,"
            " COALESCE((SELECT SUM(o.received_total) FROM purchase_orders o"
            "  WHERE o.supplier_id=s.id),0) AS billed,"
            " COALESCE((SELECT SUM(p.amount) FROM payments p WHERE p.supplier_id=s.id"
            "  AND p.direction='pago' AND p.voided=0),0) AS paid"
            " FROM suppliers s ORDER BY s.name")
        return [BalanceRow(r["id"], r["name"], Decimal(r["billed"]), Decimal(r["paid"]))
                for r in rows]

    def open_invoices(self, customer_id: int | None = None) -> list[OpenItem]:
        sql = ("SELECT d.id, d.full_number, c.id AS party_id, c.name AS party_name,"
               " d.issue_date, d.due_date,"
               " d.total - COALESCE((SELECT SUM(r.total) FROM sales_documents r"
               "  WHERE r.parent_id=d.id AND r.doc_type='rectificativa'),0) AS total,"
               " COALESCE((SELECT SUM(p.amount) FROM payments p WHERE p.sales_document_id=d.id"
               "  AND p.direction='cobro' AND p.voided=0),0) AS paid"
               " FROM sales_documents d JOIN customers c ON c.id=d.customer_id"
               " WHERE d.doc_type='factura' AND d.status='emitido'")
        params: list = []
        if customer_id is not None:
            sql += " AND d.customer_id=%s"
            params.append(customer_id)
        sql += " HAVING (total - paid) > 0 ORDER BY d.due_date, d.id"
        return [OpenItem(r["id"], r["full_number"], r["party_id"], r["party_name"],
                         r["issue_date"], r["due_date"], r["total"], Decimal(r["paid"]))
                for r in self._all(sql, params)]

    def open_purchases(self, supplier_id: int | None = None) -> list[OpenItem]:
        sql = ("SELECT o.id, o.number, s.id AS party_id, s.name AS party_name, o.order_date,"
               " o.due_date, o.received_total AS total,"
               " COALESCE((SELECT SUM(p.amount) FROM payments p WHERE p.purchase_order_id=o.id"
               "  AND p.direction='pago' AND p.voided=0),0) AS paid"
               " FROM purchase_orders o JOIN suppliers s ON s.id=o.supplier_id"
               " WHERE o.status IN ('parcial','recibido')")
        params: list = []
        if supplier_id is not None:
            sql += " AND o.supplier_id=%s"
            params.append(supplier_id)
        sql += " HAVING (o.received_total - paid) > 0 ORDER BY o.due_date, o.id"
        return [OpenItem(r["id"], r["number"], r["party_id"], r["party_name"], r["order_date"],
                         r["due_date"], r["total"], Decimal(r["paid"]))
                for r in self._all(sql, params)]

    def customer_statement_lines(self, customer_id: int) -> list[StatementLine]:
        out: list[StatementLine] = []
        for r in self._all(
                "SELECT doc_type, full_number, issue_date, total, created_at FROM sales_documents"
                " WHERE customer_id=%s AND doc_type IN ('factura','rectificativa')"
                " AND status IN ('emitido','anulado')", (customer_id,)):
            fact = r["doc_type"] == "factura"
            label = ("Factura " if fact else "Rectificativa ") + r["full_number"]
            zero = Decimal("0.00")
            out.append(StatementLine(r["issue_date"], label, r["total"] if fact else zero,
                                     zero if fact else r["total"], created=r["created_at"]))
        for r in self._all(
                "SELECT paid_on, amount, method, created_at FROM payments WHERE customer_id=%s"
                " AND direction='cobro' AND voided=0", (customer_id,)):
            out.append(StatementLine(r["paid_on"], f"Cobro ({r['method']})", Decimal("0.00"),
                                     r["amount"], created=r["created_at"]))
        return out

    def supplier_statement_lines(self, supplier_id: int) -> list[StatementLine]:
        out: list[StatementLine] = []
        for r in self._all(
                "SELECT number, order_date, received_total FROM purchase_orders"
                " WHERE supplier_id=%s AND received_total > 0", (supplier_id,)):
            out.append(StatementLine(r["order_date"], f"Pedido recibido {r['number']}",
                                     r["received_total"], Decimal("0.00")))
        for r in self._all(
                "SELECT paid_on, amount, method, created_at FROM payments WHERE supplier_id=%s"
                " AND direction='pago' AND voided=0", (supplier_id,)):
            out.append(StatementLine(r["paid_on"], f"Pago ({r['method']})", Decimal("0.00"),
                                     r["amount"], created=r["created_at"]))
        return out
