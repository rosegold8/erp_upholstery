"""Acceso a datos de documentos de venta y numeración correlativa."""
from __future__ import annotations

from datetime import date, timedelta

from ..domain.sales import DocLine, SalesDocument, format_number

_SELECT = ("SELECT d.*, c.name AS customer_name, c.tax_id AS customer_tax_id"
           " FROM sales_documents d JOIN customers c ON c.id = d.customer_id")

_LINES = ("SELECT l.*, f.name AS furniture_name FROM sales_document_lines l"
          " LEFT JOIN furniture_items f ON f.id=l.furniture_id")


class SeriesRepository:
    def __init__(self, conn):
        self._conn = conn

    def next_number(self, code: str, year: int) -> int:
        """Siguiente número correlativo. Bloquea la fila de la serie hasta el fin de la
        transacción: si esta se deshace, el contador también, así que no se crean huecos."""
        with self._conn.cursor() as cur:
            cur.execute("INSERT INTO number_series (code, year, last_number) VALUES (%s,%s,0)"
                        " ON DUPLICATE KEY UPDATE code=code", (code, year))
            cur.execute("SELECT last_number FROM number_series WHERE code=%s AND year=%s"
                        " FOR UPDATE", (code, year))
            n = int(cur.fetchone()["last_number"]) + 1
            cur.execute("UPDATE number_series SET last_number=%s WHERE code=%s AND year=%s",
                        (n, code, year))
        return n


class SalesRepository:
    def __init__(self, conn):
        self._conn = conn

    # ---------- lectura ----------
    def get(self, doc_id: int, for_update: bool = False) -> SalesDocument | None:
        with self._conn.cursor() as cur:
            if for_update:  # sin JOIN: solo se bloquea la fila del documento
                cur.execute("SELECT d.*, NULL AS customer_name, NULL AS customer_tax_id"
                            " FROM sales_documents d WHERE d.id=%s FOR UPDATE", (doc_id,))
            else:
                cur.execute(_SELECT + " WHERE d.id=%s", (doc_id,))
            row = cur.fetchone()
            if not row:
                return None
            doc = SalesDocument.from_row(row)
            cur.execute(_LINES + " WHERE l.document_id=%s ORDER BY l.line_no", (doc_id,))
            doc.lines = [DocLine.from_row(r) for r in cur.fetchall()]
        return doc

    def search(self, doc_type: str | None = None, status: str | None = None,
               customer_id: int | None = None, text: str = "", date_from: date | None = None,
               date_to: date | None = None, limit: int = 500) -> list[SalesDocument]:
        sql, params = _SELECT + " WHERE 1=1", []
        if doc_type:
            sql += " AND d.doc_type=%s"
            params.append(doc_type)
        if status:
            sql += " AND d.status=%s"
            params.append(status)
        if customer_id is not None:
            sql += " AND d.customer_id=%s"
            params.append(customer_id)
        text = (text or "").strip()
        if text:
            sql += " AND (d.full_number LIKE %s OR c.name LIKE %s OR c.tax_id LIKE %s)"
            params += [f"%{text}%"] * 3
        if date_from:
            sql += " AND COALESCE(d.issue_date, DATE(d.created_at)) >= %s"
            params.append(date_from)
        if date_to:
            sql += " AND COALESCE(d.issue_date, DATE(d.created_at)) <= %s"
            params.append(date_to)
        sql += " ORDER BY COALESCE(d.issue_date, DATE(d.created_at)) DESC, d.id DESC LIMIT %s"
        params.append(int(limit))
        with self._conn.cursor() as cur:
            cur.execute(sql, params)
            return [SalesDocument.from_row(r) for r in cur.fetchall()]

    def children(self, parent_id: int) -> list[SalesDocument]:
        with self._conn.cursor() as cur:
            cur.execute(_SELECT + " WHERE d.parent_id=%s", (parent_id,))
            return [SalesDocument.from_row(r) for r in cur.fetchall()]

    def rectified_lines(self, invoice_id: int) -> list[DocLine]:
        """Líneas de todas las rectificativas de una factura."""
        with self._conn.cursor() as cur:
            cur.execute(_LINES +
                        " JOIN sales_documents d ON d.id=l.document_id"
                        " WHERE d.parent_id=%s AND d.doc_type='rectificativa' ORDER BY l.id",
                        (invoice_id,))
            return [DocLine.from_row(r) for r in cur.fetchall()]

    def max_issue_date(self, series: str, year: int) -> date | None:
        with self._conn.cursor() as cur:
            cur.execute("SELECT MAX(issue_date) AS d FROM sales_documents"
                        " WHERE series=%s AND year=%s", (series, year))
            return cur.fetchone()["d"]

    def vat_breakdown(self, date_from: date, date_to: date) -> list[tuple]:
        """(tipo IVA, base, cuota) de facturas y rectificativas emitidas en el periodo.
        Las rectificativas restan. Incluye facturas anuladas: las compensa su rectificativa."""
        with self._conn.cursor() as cur:
            cur.execute(
                "SELECT l.vat_rate AS rate,"
                " SUM(CASE WHEN d.doc_type='factura' THEN l.line_subtotal ELSE -l.line_subtotal END) AS base,"
                " SUM(CASE WHEN d.doc_type='factura' THEN l.line_vat ELSE -l.line_vat END) AS vat"
                " FROM sales_document_lines l JOIN sales_documents d ON d.id=l.document_id"
                " WHERE d.doc_type IN ('factura','rectificativa') AND d.status IN ('emitido','anulado')"
                " AND d.issue_date BETWEEN %s AND %s GROUP BY l.vat_rate ORDER BY l.vat_rate",
                (date_from, date_to))
            return [(r["rate"], r["base"], r["vat"]) for r in cur.fetchall()]

    # ---------- escritura ----------
    def _insert_lines(self, cur, doc_id: int, lines: list[DocLine]) -> None:
        for ln in lines:
            cur.execute(
                "INSERT INTO sales_document_lines (document_id, line_no, product_id, description,"
                " quantity, unit_price, discount_pct, vat_rate, line_subtotal, line_vat,"
                " source_line_id, advance_id, estimate_id, furniture_id) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                (doc_id, ln.line_no, ln.product_id, ln.description, ln.quantity, ln.unit_price,
                 ln.discount_pct, ln.vat_rate, ln.line_subtotal, ln.line_vat,
                 ln.source_line_id, ln.advance_id, ln.estimate_id, ln.furniture_id))

    def insert(self, d: SalesDocument) -> int:
        with self._conn.cursor() as cur:
            cur.execute(
                "INSERT INTO sales_documents (doc_type, status, series, year, number, full_number,"
                " customer_id, issue_date, due_date, operation_date, parent_id, subtotal, vat_total, total, notes,"
                " created_by, is_advance, fiscal_type)"
                " VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                (d.doc_type, d.status, d.series, d.year, d.number, d.full_number, d.customer_id,
                 d.issue_date, d.due_date, d.operation_date, d.parent_id, d.subtotal, d.vat_total, d.total, d.notes,
                 d.created_by, d.is_advance, d.fiscal_type))
            doc_id = cur.lastrowid
            self._insert_lines(cur, doc_id, d.lines)
        return doc_id

    def replace_draft(self, d: SalesDocument) -> None:
        with self._conn.cursor() as cur:
            cur.execute(
                "UPDATE sales_documents SET customer_id=%s, subtotal=%s, vat_total=%s, total=%s,"
                " notes=%s, operation_date=%s WHERE id=%s AND status='borrador'",
                (d.customer_id, d.subtotal, d.vat_total, d.total, d.notes, d.operation_date, d.id))
            cur.execute("DELETE FROM sales_document_lines WHERE document_id=%s", (d.id,))
            self._insert_lines(cur, d.id, d.lines)

    def delete_draft(self, doc_id: int) -> None:
        with self._conn.cursor() as cur:
            cur.execute("DELETE FROM sales_documents WHERE id=%s AND status='borrador'", (doc_id,))

    def set_status(self, doc_id: int, status: str) -> None:
        with self._conn.cursor() as cur:
            cur.execute("UPDATE sales_documents SET status=%s WHERE id=%s", (status, doc_id))

    def set_issued(self, doc_id: int, status: str, series: str, year: int, number: int,
                   issue_date: date, due_date: date | None, fiscal_type: str | None = None) -> str:
        full = format_number(series, year, number)
        with self._conn.cursor() as cur:
            cur.execute(
                "UPDATE sales_documents SET status=%s, series=%s, year=%s, number=%s,"
                " full_number=%s, issue_date=%s, due_date=%s, fiscal_type=%s WHERE id=%s",
                (status, series, year, number, full, issue_date, due_date, fiscal_type,
                 doc_id))
        return full


def add_days(d: date, days: int) -> date:
    return d + timedelta(days=days)
