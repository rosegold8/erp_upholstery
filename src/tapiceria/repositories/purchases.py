"""Acceso a datos de pedidos de compra y recepciones."""
from __future__ import annotations

from datetime import date
from decimal import Decimal

from ..domain.purchases import GoodsReceipt, PurchaseLine, PurchaseOrder, SupplierPrice
from .base import Repository, Where

_SELECT = ("SELECT o.*, s.name AS supplier_name,"
           " (SELECT GROUP_CONCAT(COALESCE(i.number,'(sin número)') ORDER BY i.id SEPARATOR ', ')"
           "   FROM supplier_invoice_orders x JOIN supplier_invoices i ON i.id=x.invoice_id AND i.voided=0"
           "   WHERE x.order_id=o.id) AS invoices FROM purchase_orders o"
           " JOIN suppliers s ON s.id = o.supplier_id")


_DRAFT_FIELDS = ("supplier_id", "order_date", "expected_date", "subtotal", "vat_total", "total", "notes")


class PurchasesRepository(Repository):
    # ---------- lectura ----------
    def get(self, order_id: int, for_update: bool = False) -> PurchaseOrder | None:
        if for_update:  # sin JOIN: solo se bloquea la fila del pedido
            row = self._one("SELECT o.*, NULL AS supplier_name FROM purchase_orders o WHERE o.id=%s FOR UPDATE",
                            (order_id,))
        else:
            row = self._one(_SELECT + " WHERE o.id=%s", (order_id,))
        if not row:
            return None
        order = PurchaseOrder.from_row(row)
        order.lines = [PurchaseLine.from_row(r) for r in self._all(
            "SELECT l.*, p.reference, p.name AS product_name FROM purchase_order_lines l"
            " JOIN products p ON p.id = l.product_id WHERE l.order_id=%s ORDER BY l.id", (order_id,))]
        return order

    def search(self, statuses: tuple[str, ...] | None = None, supplier_id: int | None = None,
               text: str = "", date_from: date | None = None, date_to: date | None = None,
               limit: int = 500) -> list[PurchaseOrder]:
        where = (Where().opt("o.supplier_id=%s", supplier_id).like(text, "o.number", "s.name", "o.supplier_invoice_ref")
                 .opt("o.order_date >= %s", date_from).opt("o.order_date <= %s", date_to))
        if statuses:
            where.add("o.status IN (" + ",".join(["%s"] * len(statuses)) + ")", *statuses)
        return [PurchaseOrder.from_row(r) for r in self._all(
            f"{_SELECT}{where} ORDER BY o.order_date DESC, o.id DESC LIMIT %s", [*where.params, int(limit)])]

    def latest_prices(self, product_id: int) -> list[SupplierPrice]:
        """Último precio de cada proveedor, del más barato al más caro."""
        return [SupplierPrice(r["name"], r["unit_cost"], r["order_date"], r["number"]) for r in self._all(
            "SELECT * FROM (SELECT s.name, l.unit_cost, o.order_date, o.number,"
            " ROW_NUMBER() OVER (PARTITION BY o.supplier_id ORDER BY o.order_date DESC, l.id DESC) AS n"
            " FROM purchase_order_lines l JOIN purchase_orders o ON o.id=l.order_id"
            " JOIN suppliers s ON s.id=o.supplier_id"
            " WHERE l.product_id=%s AND o.status IN ('enviado','parcial','recibido')) t"
            " WHERE n=1 ORDER BY unit_cost, order_date DESC, name", (product_id,))]

    def list_receipts(self, order_id: int) -> list[GoodsReceipt]:
        out = [GoodsReceipt(r["id"], r["received_at"], r["user_name"], r["notes"]) for r in self._all(
            "SELECT r.id, r.received_at, r.notes, u.full_name AS user_name FROM goods_receipts r"
            " JOIN users u ON u.id=r.user_id WHERE r.order_id=%s ORDER BY r.id", (order_id,))]
        for rec in out:
            rec.lines = [(x["reference"], x["name"], x["quantity"]) for x in self._all(
                "SELECT p.reference, p.name, rl.quantity FROM goods_receipt_lines rl"
                " JOIN purchase_order_lines l ON l.id=rl.order_line_id"
                " JOIN products p ON p.id=l.product_id WHERE rl.receipt_id=%s ORDER BY rl.id", (rec.id,))]
        return out

    # ---------- escritura ----------
    def _insert_lines(self, order_id: int, lines: list[PurchaseLine]) -> None:
        for ln in lines:
            self._insert("purchase_order_lines", order_id=order_id, product_id=ln.product_id, quantity=ln.quantity,
                         unit_cost=ln.unit_cost, vat_rate=ln.vat_rate)

    def insert(self, o: PurchaseOrder) -> int:
        order_id = self._insert("purchase_orders", status="borrador", created_by=o.created_by,
                                **{f: getattr(o, f) for f in _DRAFT_FIELDS})
        self._insert_lines(order_id, o.lines)
        return order_id

    def replace_draft(self, o: PurchaseOrder) -> None:
        self._update("purchase_orders", o.id, " AND status='borrador'", **{f: getattr(o, f) for f in _DRAFT_FIELDS})
        self._run("DELETE FROM purchase_order_lines WHERE order_id=%s", (o.id,))
        self._insert_lines(o.id, o.lines)

    def delete_draft(self, order_id: int) -> None:
        self._run("DELETE FROM purchase_orders WHERE id=%s AND status='borrador'", (order_id,))

    def set_status(self, order_id: int, status: str) -> None:
        self._update("purchase_orders", order_id, status=status)

    def set_sent(self, order_id: int, number: str) -> None:
        self._update("purchase_orders", order_id, status="enviado", number=number)

    def set_supplier_invoice(self, order_id: int, ref: str | None, due: date | None) -> None:
        self._update("purchase_orders", order_id, supplier_invoice_ref=ref, due_date=due)

    def add_receipt(self, order_id: int, user_id: int, notes: str | None) -> int:
        return self._insert("goods_receipts", order_id=order_id, user_id=user_id, notes=notes)

    def add_receipt_line(self, receipt_id: int, order_line_id: int, quantity: Decimal) -> None:
        self._insert("goods_receipt_lines", receipt_id=receipt_id, order_line_id=order_line_id, quantity=quantity)
        self._run("UPDATE purchase_order_lines SET received_qty = received_qty + %s WHERE id=%s",
                  (quantity, order_line_id))

    def set_received(self, order_id: int, status: str, received_total: Decimal, due_date: date | None) -> None:
        self._run("UPDATE purchase_orders SET status=%s, received_total=%s, due_date=COALESCE(due_date, %s)"
                  " WHERE id=%s", (status, received_total, due_date, order_id))
