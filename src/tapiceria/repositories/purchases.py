"""Acceso a datos de pedidos de compra y recepciones."""
from __future__ import annotations

from datetime import date
from decimal import Decimal

from ..domain.purchases import GoodsReceipt, PurchaseLine, PurchaseOrder, SupplierPrice

_SELECT = ("SELECT o.*, s.name AS supplier_name,"
           " (SELECT GROUP_CONCAT(COALESCE(i.number,'(sin número)') ORDER BY i.id SEPARATOR ', ')"
           "   FROM supplier_invoice_orders x JOIN supplier_invoices i ON i.id=x.invoice_id AND i.voided=0"
           "   WHERE x.order_id=o.id) AS invoices FROM purchase_orders o"
           " JOIN suppliers s ON s.id = o.supplier_id")


class PurchasesRepository:
    def __init__(self, conn):
        self._conn = conn

    # ---------- lectura ----------
    def get(self, order_id: int, for_update: bool = False) -> PurchaseOrder | None:
        with self._conn.cursor() as cur:
            if for_update:  # sin JOIN: solo se bloquea la fila del pedido
                cur.execute("SELECT o.*, NULL AS supplier_name FROM purchase_orders o"
                            " WHERE o.id=%s FOR UPDATE", (order_id,))
            else:
                cur.execute(_SELECT + " WHERE o.id=%s", (order_id,))
            row = cur.fetchone()
            if not row:
                return None
            order = PurchaseOrder.from_row(row)
            cur.execute(
                "SELECT l.*, p.reference, p.name AS product_name FROM purchase_order_lines l"
                " JOIN products p ON p.id = l.product_id WHERE l.order_id=%s ORDER BY l.id",
                (order_id,))
            order.lines = [PurchaseLine.from_row(r) for r in cur.fetchall()]
        return order

    def search(self, statuses: tuple[str, ...] | None = None, supplier_id: int | None = None,
               text: str = "", date_from: date | None = None, date_to: date | None = None,
               limit: int = 500) -> list[PurchaseOrder]:
        sql, params = _SELECT + " WHERE 1=1", []
        if statuses:
            sql += " AND o.status IN (" + ",".join(["%s"] * len(statuses)) + ")"
            params += list(statuses)
        if supplier_id is not None:
            sql += " AND o.supplier_id=%s"
            params.append(supplier_id)
        text = (text or "").strip()
        if text:
            sql += " AND (o.number LIKE %s OR s.name LIKE %s OR o.supplier_invoice_ref LIKE %s)"
            params += [f"%{text}%"] * 3
        if date_from:
            sql += " AND o.order_date >= %s"
            params.append(date_from)
        if date_to:
            sql += " AND o.order_date <= %s"
            params.append(date_to)
        sql += " ORDER BY o.order_date DESC, o.id DESC LIMIT %s"
        params.append(int(limit))
        with self._conn.cursor() as cur:
            cur.execute(sql, params)
            return [PurchaseOrder.from_row(r) for r in cur.fetchall()]

    def latest_prices(self, product_id: int) -> list[SupplierPrice]:
        """Último precio de cada proveedor, del más barato al más caro."""
        with self._conn.cursor() as cur:
            cur.execute(
                "SELECT * FROM (SELECT s.name, l.unit_cost, o.order_date, o.number,"
                " ROW_NUMBER() OVER (PARTITION BY o.supplier_id ORDER BY o.order_date DESC, l.id DESC) AS n"
                " FROM purchase_order_lines l JOIN purchase_orders o ON o.id=l.order_id"
                " JOIN suppliers s ON s.id=o.supplier_id"
                " WHERE l.product_id=%s AND o.status IN ('enviado','parcial','recibido')) t"
                " WHERE n=1 ORDER BY unit_cost, order_date DESC, name", (product_id,))
            return [SupplierPrice(r["name"], r["unit_cost"], r["order_date"], r["number"])
                    for r in cur.fetchall()]

    def list_receipts(self, order_id: int) -> list[GoodsReceipt]:
        out: list[GoodsReceipt] = []
        with self._conn.cursor() as cur:
            cur.execute("SELECT r.id, r.order_id, r.received_at, r.notes, u.full_name AS user_name"
                        " FROM goods_receipts r JOIN users u ON u.id=r.user_id"
                        " WHERE r.order_id=%s ORDER BY r.id", (order_id,))
            for r in cur.fetchall():
                out.append(GoodsReceipt(r["id"], r["order_id"], r["received_at"], r["user_name"],
                                        r["notes"]))
            for rec in out:
                cur.execute(
                    "SELECT p.reference, p.name, rl.quantity FROM goods_receipt_lines rl"
                    " JOIN purchase_order_lines l ON l.id=rl.order_line_id"
                    " JOIN products p ON p.id=l.product_id WHERE rl.receipt_id=%s ORDER BY rl.id",
                    (rec.id,))
                rec.lines = [(x["reference"], x["name"], x["quantity"]) for x in cur.fetchall()]
        return out

    # ---------- escritura ----------
    def _insert_lines(self, cur, order_id: int, lines: list[PurchaseLine]) -> None:
        for ln in lines:
            cur.execute(
                "INSERT INTO purchase_order_lines (order_id, product_id, quantity, unit_cost,"
                " vat_rate) VALUES (%s,%s,%s,%s,%s)",
                (order_id, ln.product_id, ln.quantity, ln.unit_cost, ln.vat_rate))

    def insert(self, o: PurchaseOrder) -> int:
        with self._conn.cursor() as cur:
            cur.execute(
                "INSERT INTO purchase_orders (supplier_id, status, order_date, expected_date,"
                " subtotal, vat_total, total, notes, created_by) VALUES (%s,'borrador',%s,%s,%s,%s,%s,%s,%s)",
                (o.supplier_id, o.order_date, o.expected_date, o.subtotal, o.vat_total, o.total,
                 o.notes, o.created_by))
            order_id = cur.lastrowid
            self._insert_lines(cur, order_id, o.lines)
        return order_id

    def replace_draft(self, o: PurchaseOrder) -> None:
        with self._conn.cursor() as cur:
            cur.execute(
                "UPDATE purchase_orders SET supplier_id=%s, order_date=%s, expected_date=%s,"
                " subtotal=%s, vat_total=%s, total=%s, notes=%s WHERE id=%s AND status='borrador'",
                (o.supplier_id, o.order_date, o.expected_date, o.subtotal, o.vat_total, o.total,
                 o.notes, o.id))
            cur.execute("DELETE FROM purchase_order_lines WHERE order_id=%s", (o.id,))
            self._insert_lines(cur, o.id, o.lines)

    def delete_draft(self, order_id: int) -> None:
        with self._conn.cursor() as cur:
            cur.execute("DELETE FROM purchase_orders WHERE id=%s AND status='borrador'", (order_id,))

    def set_status(self, order_id: int, status: str) -> None:
        with self._conn.cursor() as cur:
            cur.execute("UPDATE purchase_orders SET status=%s WHERE id=%s", (status, order_id))

    def set_sent(self, order_id: int, number: str) -> None:
        with self._conn.cursor() as cur:
            cur.execute("UPDATE purchase_orders SET status='enviado', number=%s WHERE id=%s",
                        (number, order_id))

    def set_supplier_invoice(self, order_id: int, ref: str | None, due: date | None) -> None:
        with self._conn.cursor() as cur:
            cur.execute("UPDATE purchase_orders SET supplier_invoice_ref=%s, due_date=%s"
                        " WHERE id=%s", (ref, due, order_id))

    def add_receipt(self, order_id: int, user_id: int, notes: str | None) -> int:
        with self._conn.cursor() as cur:
            cur.execute("INSERT INTO goods_receipts (order_id, user_id, notes) VALUES (%s,%s,%s)",
                        (order_id, user_id, notes))
            return cur.lastrowid

    def add_receipt_line(self, receipt_id: int, order_line_id: int, quantity: Decimal) -> None:
        with self._conn.cursor() as cur:
            cur.execute("INSERT INTO goods_receipt_lines (receipt_id, order_line_id, quantity)"
                        " VALUES (%s,%s,%s)", (receipt_id, order_line_id, quantity))
            cur.execute("UPDATE purchase_order_lines SET received_qty = received_qty + %s"
                        " WHERE id=%s", (quantity, order_line_id))

    def set_received(self, order_id: int, status: str, received_total: Decimal,
                     due_date: date | None) -> None:
        with self._conn.cursor() as cur:
            cur.execute("UPDATE purchase_orders SET status=%s, received_total=%s,"
                        " due_date=COALESCE(due_date, %s) WHERE id=%s",
                        (status, received_total, due_date, order_id))
