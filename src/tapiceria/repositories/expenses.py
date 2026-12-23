"""Acceso a datos de facturas recibidas, categorías de gasto y bienes de inversión."""
from __future__ import annotations

from datetime import date

from ..domain.expenses import (ExpenseCategory, ExpenseLine, FixedAsset, SupplierInvoice, number_key)

_SELECT = (
    "SELECT i.*, s.name AS supplier_name,"
    " COALESCE((SELECT SUM(p.amount) FROM payments p WHERE p.supplier_invoice_id=i.id AND p.voided=0),0) AS paid,"
    " (SELECT COUNT(*) FROM attachments a WHERE a.entity='supplier_invoice' AND a.entity_id=i.id) AS attachments,"
    " (SELECT GROUP_CONCAT(l.description ORDER BY l.id SEPARATOR ' · ') FROM supplier_invoice_lines l"
    "   WHERE l.invoice_id=i.id) AS concept"
    " FROM supplier_invoices i JOIN suppliers s ON s.id=i.supplier_id")
_LINES = ("SELECT l.*, c.name AS category_name, a.start_date, a.annual_pct FROM supplier_invoice_lines l"
          " JOIN expense_categories c ON c.id=l.category_id LEFT JOIN fixed_assets a ON a.line_id=l.id")


def _invoice(r: dict) -> SupplierInvoice:
    return SupplierInvoice(
        id=r["id"], supplier_id=r["supplier_id"], kind=r["kind"], number=r["number"],
        invoice_date=r["invoice_date"], posted_on=r["posted_on"], due_date=r["due_date"],
        subtotal=r["subtotal"], vat_total=r["vat_total"], total=r["total"],
        withholding_pct=r["withholding_pct"], withholding_total=r["withholding_total"],
        notes=r["notes"], voided=bool(r["voided"]), void_reason=r["void_reason"],
        created_by=r["created_by"], supplier_name=r["supplier_name"], paid=r["paid"],
        attachments=r["attachments"], concept=r["concept"] or "")


def _line(r: dict) -> ExpenseLine:
    return ExpenseLine(r["category_id"], r["base"], r["vat_rate"], r["vat"], r["description"],
                       r["vat_pct"], r["expense_pct"], r["start_date"], r["annual_pct"],
                       r["category_name"], r["id"])


class ExpensesRepository:
    def __init__(self, conn):
        self._conn = conn

    def _all(self, sql, params=()) -> list[dict]:
        with self._conn.cursor() as cur:
            cur.execute(sql, params)
            return list(cur.fetchall())

    # ---------- categorías ----------
    def categories(self, include_inactive: bool = False) -> list[ExpenseCategory]:
        return [ExpenseCategory(r["name"], r["vat_pct"], r["expense_pct"], bool(r["active"]), r["id"],
                                r["withholding_model"])
                for r in self._all("SELECT * FROM expense_categories"
                                   + ("" if include_inactive else " WHERE active=1") + " ORDER BY name")]

    def save_category(self, c: ExpenseCategory) -> int:
        with self._conn.cursor() as cur:
            if c.id is None:
                cur.execute("INSERT INTO expense_categories (name, vat_pct, expense_pct, active,"
                            " withholding_model) VALUES (%s,%s,%s,%s,%s)",
                            (c.name, c.vat_pct, c.expense_pct, c.active, c.withholding_model))
                return cur.lastrowid
            cur.execute("UPDATE expense_categories SET name=%s, vat_pct=%s, expense_pct=%s, active=%s,"
                        " withholding_model=%s WHERE id=%s",
                        (c.name, c.vat_pct, c.expense_pct, c.active, c.withholding_model, c.id))
            return c.id

    # ---------- lectura ----------
    def get(self, invoice_id: int, for_update: bool = False) -> SupplierInvoice | None:
        if for_update:
            self._all("SELECT id FROM supplier_invoices WHERE id=%s FOR UPDATE", (invoice_id,))
        rows = self._all(_SELECT + " WHERE i.id=%s", (invoice_id,))
        if not rows:
            return None
        inv = _invoice(rows[0])
        inv.lines = [_line(r) for r in self._all(_LINES + " WHERE l.invoice_id=%s ORDER BY l.id", (invoice_id,))]
        inv.order_ids = tuple(r["order_id"] for r in self._all(
            "SELECT order_id FROM supplier_invoice_orders WHERE invoice_id=%s ORDER BY order_id", (invoice_id,)))
        return inv

    def search(self, text: str = "", category_id: int | None = None, date_from: date | None = None,
               date_to: date | None = None, include_voided: bool = False,
               limit: int = 500) -> list[SupplierInvoice]:
        """Las fechas filtran por la de registro."""
        sql, params = _SELECT + " WHERE 1=1", []
        text = (text or "").strip()
        if text:
            sql += (" AND (i.number LIKE %s OR s.name LIKE %s OR s.tax_id LIKE %s OR EXISTS (SELECT 1"
                    " FROM supplier_invoice_lines l WHERE l.invoice_id=i.id AND l.description LIKE %s))")
            params += [f"%{text}%"] * 4
        if category_id is not None:
            sql += (" AND EXISTS (SELECT 1 FROM supplier_invoice_lines l WHERE l.invoice_id=i.id"
                    " AND l.category_id=%s)")
            params.append(category_id)
        if date_from:
            sql += " AND i.posted_on >= %s"
            params.append(date_from)
        if date_to:
            sql += " AND i.posted_on <= %s"
            params.append(date_to)
        if not include_voided:
            sql += " AND i.voided=0"
        sql += " ORDER BY i.posted_on DESC, i.id DESC LIMIT %s"
        return [_invoice(r) for r in self._all(sql, params + [int(limit)])]

    def with_lines(self, date_from: date, date_to: date, by: str = "posted_on"
                   ) -> list[tuple[SupplierInvoice, str, list[ExpenseLine]]]:
        """(factura, NIF del proveedor, líneas) del periodo, de la más antigua a la más nueva.
        `by`: «posted_on» (fecha de registro, la del IVA) o «invoice_date» (la del IRPF)."""
        assert by in ("posted_on", "invoice_date")
        invoices = [_invoice(r) for r in self._all(
            _SELECT + f" WHERE i.voided=0 AND i.{by} BETWEEN %s AND %s ORDER BY i.{by}, i.id", (date_from, date_to))]
        lines: dict[int, list[ExpenseLine]] = {}
        for r in self._all(_LINES + " JOIN supplier_invoices i ON i.id=l.invoice_id"
                           f" WHERE i.voided=0 AND i.{by} BETWEEN %s AND %s ORDER BY l.id",
                           (date_from, date_to)):
            lines.setdefault(r["invoice_id"], []).append(_line(r))
        nif = {r["id"]: r["tax_id"] or "" for r in self._all("SELECT id, tax_id FROM suppliers")}
        return [(i, nif[i.supplier_id], lines.get(i.id, [])) for i in invoices]

    def find_duplicate(self, supplier_id: int, year: int, key: str, exclude_id: int | None) -> int | None:
        rows = self._all("SELECT id FROM supplier_invoices WHERE supplier_id=%s AND year=%s"
                         " AND number_key=%s AND id<>%s", (supplier_id, year, key, exclude_id or 0))
        return rows[0]["id"] if rows else None

    def invoice_for_order(self, order_id: int) -> str | None:
        """Número de una factura en vigor que incluye el pedido."""
        rows = self._all("SELECT COALESCE(i.number,'(sin número)') AS n FROM supplier_invoice_orders x"
                         " JOIN supplier_invoices i ON i.id=x.invoice_id AND i.voided=0"
                         " WHERE x.order_id=%s ORDER BY i.id LIMIT 1", (order_id,))
        return rows[0]["n"] if rows else None

    def assets(self) -> list[FixedAsset]:
        return [FixedAsset(r["description"], r["supplier_name"], r["number"], r["start_date"],
                           r["annual_pct"], r["value"], r["expense_pct"])
                for r in self._all(
                    "SELECT a.*, l.description, l.expense_pct, i.number, s.name AS supplier_name FROM fixed_assets a"
                    " JOIN supplier_invoice_lines l ON l.id=a.line_id"
                    " JOIN supplier_invoices i ON i.id=l.invoice_id AND i.voided=0"
                    " JOIN suppliers s ON s.id=i.supplier_id ORDER BY a.start_date, a.line_id")]

    # ---------- escritura ----------
    def _store_details(self, cur, invoice_id: int, inv: SupplierInvoice) -> None:
        for ln in inv.lines:
            cur.execute(
                "INSERT INTO supplier_invoice_lines (invoice_id, category_id, description, base, vat_rate,"
                " vat, vat_pct, expense_pct) VALUES (%s,%s,%s,%s,%s,%s,%s,%s)",
                (invoice_id, ln.category_id, ln.description, ln.base, ln.vat_rate, ln.vat, ln.vat_pct,
                 ln.expense_pct))
            if ln.is_asset:
                cur.execute("INSERT INTO fixed_assets (line_id, start_date, annual_pct, value)"
                            " VALUES (%s,%s,%s,%s)", (cur.lastrowid, ln.asset_start, ln.asset_pct, ln.cost))
        for order_id in inv.order_ids:
            cur.execute("INSERT INTO supplier_invoice_orders (invoice_id, order_id) VALUES (%s,%s)",
                        (invoice_id, order_id))

    def insert(self, i: SupplierInvoice) -> int:
        with self._conn.cursor() as cur:
            cur.execute(
                "INSERT INTO supplier_invoices (supplier_id, kind, number, number_key, year, invoice_date,"
                " posted_on, due_date, subtotal, vat_total, total, withholding_pct, withholding_total, notes,"
                " created_by) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                (i.supplier_id, i.kind, i.number, number_key(i.number), i.invoice_date.year, i.invoice_date,
                 i.posted_on, i.due_date, i.subtotal, i.vat_total, i.total, i.withholding_pct,
                 i.withholding_total, i.notes, i.created_by))
            invoice_id = cur.lastrowid
            self._store_details(cur, invoice_id, i)
        return invoice_id

    def update(self, i: SupplierInvoice) -> None:
        with self._conn.cursor() as cur:
            cur.execute(
                "UPDATE supplier_invoices SET kind=%s, number=%s, number_key=%s, year=%s, invoice_date=%s,"
                " posted_on=%s, due_date=%s, subtotal=%s, vat_total=%s, total=%s, withholding_pct=%s,"
                " withholding_total=%s, notes=%s WHERE id=%s",
                (i.kind, i.number, number_key(i.number), i.invoice_date.year, i.invoice_date, i.posted_on,
                 i.due_date, i.subtotal, i.vat_total, i.total, i.withholding_pct, i.withholding_total,
                 i.notes, i.id))
            cur.execute("DELETE FROM supplier_invoice_lines WHERE invoice_id=%s", (i.id,))
            cur.execute("DELETE FROM supplier_invoice_orders WHERE invoice_id=%s", (i.id,))
            self._store_details(cur, i.id, i)

    def void(self, invoice_id: int, reason: str) -> None:
        with self._conn.cursor() as cur:
            cur.execute("UPDATE supplier_invoices SET voided=1, void_reason=%s, number_key=NULL"
                        " WHERE id=%s", (reason, invoice_id))

    def reassign_order_payments(self, supplier_id: int, invoice_id: int) -> None:
        """Los pagos hechos a un pedido cuentan en la primera factura en vigor que lo incluye.
        Se llama tras cambiar o anular `invoice_id`. Lo pagado directamente a una factura no se toca."""
        with self._conn.cursor() as cur:
            cur.execute("UPDATE payments SET supplier_invoice_id=NULL WHERE supplier_invoice_id=%s"
                        " AND purchase_order_id IS NOT NULL", (invoice_id,))
            cur.execute("UPDATE payments p SET p.supplier_invoice_id=(SELECT MIN(i.id)"
                        " FROM supplier_invoice_orders x JOIN supplier_invoices i ON i.id=x.invoice_id"
                        " AND i.voided=0 WHERE x.order_id=p.purchase_order_id)"
                        " WHERE p.supplier_id=%s AND p.purchase_order_id IS NOT NULL"
                        " AND p.supplier_invoice_id IS NULL AND p.voided=0", (supplier_id,))
