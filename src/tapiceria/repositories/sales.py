"""Acceso a datos de documentos de venta y numeración correlativa."""
from __future__ import annotations

from datetime import date

from ..domain.sales import DocLine, SalesDocument, format_number
from .base import Repository, Where
from .shared import ISSUED_INVOICES

_SELECT = ("SELECT d.*, c.name AS customer_name, c.tax_id AS customer_tax_id"
           " FROM sales_documents d JOIN customers c ON c.id = d.customer_id")

_LINES = ("SELECT l.*, f.name AS furniture_name FROM sales_document_lines l"
          " LEFT JOIN furniture_items f ON f.id=l.furniture_id")


_LINE_FIELDS = ("line_no", "product_id", "description", "quantity", "unit_price", "discount_pct", "vat_rate",
                "line_subtotal", "line_vat", "source_line_id", "advance_id", "estimate_id", "furniture_id")
_HEAD_FIELDS = ("doc_type", "status", "series", "year", "number", "full_number", "customer_id", "issue_date",
                "due_date", "operation_date", "parent_id", "subtotal", "vat_total", "total", "notes", "created_by",
                "is_advance", "fiscal_type")
_DRAFT_FIELDS = ("customer_id", "subtotal", "vat_total", "total", "notes", "operation_date")
_DAY = "COALESCE(d.issue_date, DATE(d.created_at))"


class SeriesRepository(Repository):
    def next_number(self, code: str, year: int) -> int:
        """Siguiente número correlativo. Bloquea la fila de la serie hasta el fin de la
        transacción: si esta se deshace, el contador también, así que no se crean huecos."""
        self._run("INSERT INTO number_series (code, year, last_number) VALUES (%s,%s,0)"
                  " ON DUPLICATE KEY UPDATE code=code", (code, year))
        row = self._one("SELECT last_number FROM number_series WHERE code=%s AND year=%s FOR UPDATE", (code, year))
        n = int(row["last_number"]) + 1
        self._run("UPDATE number_series SET last_number=%s WHERE code=%s AND year=%s", (n, code, year))
        return n


class SalesRepository(Repository):
    # ---------- lectura ----------
    def _docs(self, sql: str, params) -> list[SalesDocument]:
        return [SalesDocument.from_row(r) for r in self._all(sql, params)]

    def _doc_lines(self, sql: str, params) -> list[DocLine]:
        return [DocLine.from_row(r) for r in self._all(sql, params)]

    def get(self, doc_id: int, for_update: bool = False) -> SalesDocument | None:
        if for_update:  # sin JOIN: solo se bloquea la fila del documento
            row = self._one("SELECT d.*, NULL AS customer_name, NULL AS customer_tax_id"
                            " FROM sales_documents d WHERE d.id=%s FOR UPDATE", (doc_id,))
        else:
            row = self._one(_SELECT + " WHERE d.id=%s", (doc_id,))
        if not row:
            return None
        doc = SalesDocument.from_row(row)
        doc.lines = self._doc_lines(_LINES + " WHERE l.document_id=%s ORDER BY l.line_no", (doc_id,))
        return doc

    def search(self, doc_type: str | None = None, status: str | None = None,
               customer_id: int | None = None, text: str = "", date_from: date | None = None,
               date_to: date | None = None, limit: int = 500) -> list[SalesDocument]:
        where = (Where().opt("d.doc_type=%s", doc_type).opt("d.status=%s", status)
                 .opt("d.customer_id=%s", customer_id).like(text, "d.full_number", "c.name", "c.tax_id")
                 .opt(f"{_DAY} >= %s", date_from).opt(f"{_DAY} <= %s", date_to))
        return self._docs(f"{_SELECT}{where} ORDER BY {_DAY} DESC, d.id DESC LIMIT %s", [*where.params, int(limit)])

    def children(self, parent_id: int) -> list[SalesDocument]:
        return self._docs(_SELECT + " WHERE d.parent_id=%s", (parent_id,))

    def rectified_lines(self, invoice_id: int) -> list[DocLine]:
        """Líneas de todas las rectificativas de una factura."""
        return self._doc_lines(_LINES + " JOIN sales_documents d ON d.id=l.document_id"
                               " WHERE d.parent_id=%s AND d.doc_type='rectificativa' ORDER BY l.id", (invoice_id,))

    def max_issue_date(self, series: str, year: int) -> date | None:
        return self._one("SELECT MAX(issue_date) AS d FROM sales_documents WHERE series=%s AND year=%s",
                         (series, year))["d"]

    def vat_breakdown(self, date_from: date, date_to: date) -> list[tuple]:
        """(tipo IVA, base, cuota) de facturas y rectificativas emitidas en el periodo. Las rectificativas restan."""
        rows = self._all(
            "SELECT l.vat_rate AS rate,"
            " SUM(CASE WHEN d.doc_type='factura' THEN l.line_subtotal ELSE -l.line_subtotal END) AS base,"
            " SUM(CASE WHEN d.doc_type='factura' THEN l.line_vat ELSE -l.line_vat END) AS vat"
            " FROM sales_document_lines l JOIN sales_documents d ON d.id=l.document_id"
            f" WHERE {ISSUED_INVOICES} AND d.issue_date BETWEEN %s AND %s GROUP BY l.vat_rate ORDER BY l.vat_rate",
            (date_from, date_to))
        return [(r["rate"], r["base"], r["vat"]) for r in rows]

    # ---------- escritura ----------
    def _insert_lines(self, doc_id: int, lines: list[DocLine]) -> None:
        for ln in lines:
            self._insert("sales_document_lines", document_id=doc_id, **{f: getattr(ln, f) for f in _LINE_FIELDS})

    def insert(self, d: SalesDocument) -> int:
        doc_id = self._insert("sales_documents", **{f: getattr(d, f) for f in _HEAD_FIELDS})
        self._insert_lines(doc_id, d.lines)
        return doc_id

    def replace_draft(self, d: SalesDocument) -> None:
        self._update("sales_documents", d.id, " AND status='borrador'", **{f: getattr(d, f) for f in _DRAFT_FIELDS})
        self._run("DELETE FROM sales_document_lines WHERE document_id=%s", (d.id,))
        self._insert_lines(d.id, d.lines)

    def delete_draft(self, doc_id: int) -> None:
        self._run("DELETE FROM sales_documents WHERE id=%s AND status='borrador'", (doc_id,))

    def set_status(self, doc_id: int, status: str) -> None:
        self._update("sales_documents", doc_id, status=status)

    def set_issued(self, doc_id: int, status: str, series: str, year: int, number: int,
                   issue_date: date, due_date: date | None, fiscal_type: str | None = None) -> str:
        full = format_number(series, year, number)
        self._update("sales_documents", doc_id, status=status, series=series, year=year, number=number,
                     full_number=full, issue_date=issue_date, due_date=due_date, fiscal_type=fiscal_type)
        return full
