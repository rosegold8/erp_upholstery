"""Lecturas para los resúmenes fiscales, parámetros con vigencia y declaraciones presentadas."""
from __future__ import annotations

import json
from datetime import date
from decimal import Decimal

from ..domain.taxes import Filing, SalesEntry, TaxParameter, WithheldInvoice

_TAX_DATE = "COALESCE(d.operation_date, d.issue_date)"
_ISSUED = "d.doc_type IN ('factura','rectificativa') AND d.status IN ('emitido','anulado')"


def _load(data: dict) -> dict[str, Decimal]:
    return {k: Decimal(v) for k, v in data.items()}


class TaxesRepository:
    def __init__(self, conn):
        self._conn = conn

    def _all(self, sql, params=()) -> list[dict]:
        with self._conn.cursor() as cur:
            cur.execute(sql, params)
            return list(cur.fetchall())

    # ---------- parámetros ----------
    def parameters(self) -> list[TaxParameter]:
        return [TaxParameter(r["name"], r["valid_from"], r["value"])
                for r in self._all("SELECT * FROM tax_parameters ORDER BY name, valid_from")]

    def set_parameter(self, p: TaxParameter) -> None:
        with self._conn.cursor() as cur:
            cur.execute("INSERT INTO tax_parameters (name, valid_from, value) VALUES (%s,%s,%s)"
                        " ON DUPLICATE KEY UPDATE value=VALUES(value)", (p.name, p.valid_from, p.value))

    # ---------- documentos ----------
    def first_date(self) -> date | None:
        """Fecha del primer documento con efecto en el IVA."""
        row = self._all(f"SELECT (SELECT MIN({_TAX_DATE}) FROM sales_documents d WHERE {_ISSUED}) AS s,"
                        " (SELECT MIN(posted_on) FROM supplier_invoices WHERE voided=0) AS p")[0]
        return min((d for d in row.values() if d), default=None)

    def sales(self, date_from: date, date_to: date) -> list[SalesEntry]:
        """Facturas emitidas, por fecha de devengo, con los datos del cliente que quedaron fijados."""
        rows = self._all(
            "SELECT d.id, d.doc_type, COALESCE(d.fiscal_type,'') AS fiscal_type, d.full_number, d.issue_date,"
            " d.operation_date, d.customer_id, COALESCE(p.name, c.name) AS name,"
            " COALESCE(p.tax_id, c.tax_id, '') AS tax_id, l.vat_rate,"
            " SUM(l.line_subtotal) AS base, SUM(l.line_vat) AS vat"
            " FROM sales_documents d JOIN sales_document_lines l ON l.document_id=d.id"
            " JOIN customers c ON c.id=d.customer_id"
            " LEFT JOIN invoice_parties p ON p.document_id=d.id AND p.party='cliente'"
            f" WHERE {_ISSUED} AND {_TAX_DATE} BETWEEN %s AND %s"
            f" GROUP BY d.id, l.vat_rate ORDER BY {_TAX_DATE}, d.id, l.vat_rate", (date_from, date_to))
        out = []
        for r in rows:
            sign = -1 if r["doc_type"] == "rectificativa" else 1
            out.append(SalesEntry(r["id"], r["doc_type"], r["fiscal_type"], r["full_number"], r["issue_date"],
                                  r["operation_date"], r["customer_id"], r["name"], r["tax_id"], r["vat_rate"],
                                  sign * r["base"], sign * r["vat"]))
        return out

    def cash_by_customer(self, date_from: date, date_to: date) -> dict[int, Decimal]:
        return {r["customer_id"]: r["total"] for r in self._all(
            "SELECT customer_id, SUM(amount) AS total FROM payments WHERE direction='cobro' AND voided=0"
            " AND method='efectivo' AND paid_on BETWEEN %s AND %s GROUP BY customer_id", (date_from, date_to))}

    def withheld_invoices(self, date_to: date) -> list[WithheldInvoice]:
        """Facturas con retención y sus pagos hasta esa fecha. La primera línea decide el modelo."""
        out: dict[int, WithheldInvoice] = {}
        for r in self._all(
                "SELECT i.id, i.supplier_id, i.subtotal, i.withholding_total, i.total, p.paid_on, p.amount,"
                " (SELECT c.withholding_model FROM supplier_invoice_lines l JOIN expense_categories c"
                "   ON c.id=l.category_id WHERE l.invoice_id=i.id ORDER BY l.id LIMIT 1) AS model"
                " FROM supplier_invoices i JOIN payments p ON p.supplier_invoice_id=i.id AND p.voided=0"
                " WHERE i.voided=0 AND i.withholding_total>0 AND p.paid_on<=%s ORDER BY i.id, p.id", (date_to,)):
            inv = out.setdefault(r["id"], WithheldInvoice(
                r["model"], r["supplier_id"], r["subtotal"], r["withholding_total"],
                r["total"] - r["withholding_total"]))
            inv.payments.append((r["paid_on"], r["amount"]))
        return list(out.values())

    # ---------- declaraciones presentadas ----------
    def filings(self) -> dict[tuple[str, int, int], Filing]:
        out = {}
        for r in self._all("SELECT * FROM tax_filings"):
            boxes = json.loads(r["boxes"])
            out[(r["model"], r["year"], r["quarter"])] = Filing(
                r["model"], r["year"], r["quarter"], r["filed_on"], bool(r["refund"]),
                _load(boxes["filed"]), _load(boxes["computed"]))
        return out

    def save_filing(self, f: Filing, user_id: int) -> None:
        boxes = json.dumps({"filed": {k: str(v) for k, v in f.filed.items()},
                            "computed": {k: str(v) for k, v in f.computed.items()}})
        with self._conn.cursor() as cur:
            cur.execute("INSERT INTO tax_filings (model, year, quarter, filed_on, refund, boxes, created_by)"
                        " VALUES (%s,%s,%s,%s,%s,%s,%s) ON DUPLICATE KEY UPDATE filed_on=VALUES(filed_on),"
                        " refund=VALUES(refund), boxes=VALUES(boxes), created_by=VALUES(created_by)",
                        (f.model, f.year, f.quarter, f.filed_on, f.refund, boxes, user_id))

    def delete_filing(self, model: str, year: int, quarter: int) -> None:
        with self._conn.cursor() as cur:
            cur.execute("DELETE FROM tax_filings WHERE model=%s AND year=%s AND quarter=%s", (model, year, quarter))
