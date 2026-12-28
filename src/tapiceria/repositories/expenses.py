"""Acceso a datos de facturas recibidas, categorías de gasto y bienes de inversión."""
from __future__ import annotations

from datetime import date

from ..domain.expenses import (
    ExpenseCategory,
    ExpenseLine,
    FixedAsset,
    SupplierInvoice,
    number_key,
)
from .base import Repository, Where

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


class ExpensesRepository(Repository):
    # ---------- categorías ----------
    def categories(self, include_inactive: bool = False) -> list[ExpenseCategory]:
        return [ExpenseCategory(r["name"], r["vat_pct"], r["expense_pct"], bool(r["active"]), r["id"],
                                r["account"])
                for r in self._all("SELECT * FROM expense_categories"
                                   + ("" if include_inactive else " WHERE active=1") + " ORDER BY name")]

    def save_category(self, c: ExpenseCategory) -> int:
        values = {"name": c.name, "vat_pct": c.vat_pct, "expense_pct": c.expense_pct, "active": c.active,
                  "account": c.account}
        if c.id is None:
            return self._insert("expense_categories", **values)
        self._update("expense_categories", c.id, **values)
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
        where = Where().opt("i.posted_on >= %s", date_from).opt("i.posted_on <= %s", date_to)
        text = (text or "").strip()
        if text:
            where.add("(i.number LIKE %s OR s.name LIKE %s OR s.tax_id LIKE %s OR EXISTS (SELECT 1"
                      " FROM supplier_invoice_lines l WHERE l.invoice_id=i.id AND l.description LIKE %s))",
                      *[f"%{text}%"] * 4)
        if category_id is not None:
            where.add("EXISTS (SELECT 1 FROM supplier_invoice_lines l WHERE l.invoice_id=i.id AND l.category_id=%s)",
                      category_id)
        if not include_voided:
            where.add("i.voided=0")
        return [_invoice(r) for r in self._all(f"{_SELECT}{where} ORDER BY i.posted_on DESC, i.id DESC LIMIT %s",
                                               [*where.params, int(limit)])]

    def with_lines(self, date_from: date, date_to: date) -> list[tuple[SupplierInvoice, str, list[ExpenseLine]]]:
        """(factura, NIF del proveedor, líneas) registradas en el periodo, de la más antigua a la más nueva."""
        invoices = self.search("", None, date_from, date_to, limit=1_000_000)[::-1]
        lines: dict[int, list[ExpenseLine]] = {}
        for r in self._all(_LINES + " JOIN supplier_invoices i ON i.id=l.invoice_id"
                           " WHERE i.voided=0 AND i.posted_on BETWEEN %s AND %s ORDER BY l.id",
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
                           r["annual_pct"], r["value"])
                for r in self._all(
                    "SELECT a.*, l.description, i.number, s.name AS supplier_name FROM fixed_assets a"
                    " JOIN supplier_invoice_lines l ON l.id=a.line_id"
                    " JOIN supplier_invoices i ON i.id=l.invoice_id AND i.voided=0"
                    " JOIN suppliers s ON s.id=i.supplier_id ORDER BY a.start_date, a.line_id")]

    # ---------- escritura ----------
    def _store_details(self, invoice_id: int, inv: SupplierInvoice) -> None:
        for ln in inv.lines:
            line_id = self._insert("supplier_invoice_lines", invoice_id=invoice_id, category_id=ln.category_id,
                                   description=ln.description, base=ln.base, vat_rate=ln.vat_rate, vat=ln.vat,
                                   vat_pct=ln.vat_pct, expense_pct=ln.expense_pct)
            if ln.is_asset:
                self._insert("fixed_assets", line_id=line_id, start_date=ln.asset_start, annual_pct=ln.asset_pct,
                             value=ln.cost)
        for order_id in inv.order_ids:
            self._insert("supplier_invoice_orders", invoice_id=invoice_id, order_id=order_id)

    @staticmethod
    def _values(i: SupplierInvoice) -> dict:
        return {"kind": i.kind, "number": i.number, "number_key": number_key(i.number), "year": i.invoice_date.year,
                "invoice_date": i.invoice_date, "posted_on": i.posted_on, "due_date": i.due_date,
                "subtotal": i.subtotal, "vat_total": i.vat_total, "total": i.total,
                "withholding_pct": i.withholding_pct, "withholding_total": i.withholding_total, "notes": i.notes}

    def insert(self, i: SupplierInvoice) -> int:
        invoice_id = self._insert("supplier_invoices", supplier_id=i.supplier_id, created_by=i.created_by,
                                  **self._values(i))
        self._store_details(invoice_id, i)
        return invoice_id

    def update(self, i: SupplierInvoice) -> None:
        self._update("supplier_invoices", i.id, **self._values(i))
        self._run("DELETE FROM supplier_invoice_lines WHERE invoice_id=%s", (i.id,))
        self._run("DELETE FROM supplier_invoice_orders WHERE invoice_id=%s", (i.id,))
        self._store_details(i.id, i)

    def void(self, invoice_id: int, reason: str) -> None:
        self._update("supplier_invoices", invoice_id, voided=1, void_reason=reason, number_key=None)

    def reassign_order_payments(self, supplier_id: int, invoice_id: int) -> None:
        """Los pagos hechos a un pedido cuentan en la primera factura en vigor que lo incluye.
        Se llama tras cambiar o anular `invoice_id`. Lo pagado directamente a una factura no se toca."""
        self._run("UPDATE payments SET supplier_invoice_id=NULL WHERE supplier_invoice_id=%s"
                  " AND purchase_order_id IS NOT NULL", (invoice_id,))
        self._run("UPDATE payments p SET p.supplier_invoice_id=(SELECT MIN(i.id)"
                  " FROM supplier_invoice_orders x JOIN supplier_invoices i ON i.id=x.invoice_id"
                  " AND i.voided=0 WHERE x.order_id=p.purchase_order_id)"
                  " WHERE p.supplier_id=%s AND p.purchase_order_id IS NOT NULL"
                  " AND p.supplier_invoice_id IS NULL AND p.voided=0", (supplier_id,))
