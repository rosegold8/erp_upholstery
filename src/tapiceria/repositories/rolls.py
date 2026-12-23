"""Acceso a datos de rollos, retales y reservas."""
from __future__ import annotations

from decimal import Decimal

from ..domain.rolls import Lot, Reservation

_SELECT = "SELECT l.*, p.name AS product_name FROM stock_lots l JOIN products p ON p.id=l.product_id"


def _lot(r: dict) -> Lot:
    return Lot(r["product_id"], r["width_cm"], r["length_m"], r["quantity"], r["kind"], r["supplier_lot"],
               r["location"], r["parent_id"], r["created_at"], r["product_name"], r["id"])


class RollsRepository:
    """Los cambios de cantidad se hacen con la fila del producto bloqueada."""

    def __init__(self, conn):
        self._conn = conn

    def _all(self, sql: str, params=()) -> list[dict]:
        with self._conn.cursor() as cur:
            cur.execute(sql, params)
            return cur.fetchall()

    # ---------- rollos y retales ----------
    def get(self, lot_id: int) -> Lot | None:
        rows = self._all(_SELECT + " WHERE l.id=%s", (lot_id,))
        return _lot(rows[0]) if rows else None

    def of_product(self, product_id: int) -> list[Lot]:
        return [_lot(r) for r in self._all(_SELECT + " WHERE l.product_id=%s AND l.quantity>0 ORDER BY l.id",
                                           (product_id,))]

    def search(self, text: str = "", kind: str | None = None, include_empty: bool = False) -> list[Lot]:
        sql, params = _SELECT + " WHERE 1=1", []
        if not include_empty:
            sql += " AND l.quantity>0"
        if kind:
            sql += " AND l.kind=%s"
            params.append(kind)
        if (text or "").strip():
            sql += " AND (p.name LIKE %s OR p.reference LIKE %s OR l.supplier_lot LIKE %s OR l.location LIKE %s)"
            params += [f"%{text.strip()}%"] * 4
        return [_lot(r) for r in self._all(sql + " ORDER BY p.name, l.kind, l.id LIMIT 1000", params)]

    def insert(self, lot: Lot) -> int:
        with self._conn.cursor() as cur:
            cur.execute("INSERT INTO stock_lots (product_id, kind, supplier_lot, location, width_cm, length_m, quantity,"
                        " parent_id) VALUES (%s,%s,%s,%s,%s,%s,%s,%s)",
                        (lot.product_id, lot.kind, lot.supplier_lot, lot.location, lot.width_cm, lot.length_m,
                         lot.quantity, lot.parent_id))
            return cur.lastrowid

    def update(self, lot: Lot) -> None:
        with self._conn.cursor() as cur:
            cur.execute("UPDATE stock_lots SET kind=%s, supplier_lot=%s, location=%s, width_cm=%s, length_m=%s,"
                        " quantity=%s WHERE id=%s",
                        (lot.kind, lot.supplier_lot, lot.location, lot.width_cm, lot.length_m, lot.quantity, lot.id))

    # ---------- reservas ----------
    def reserve(self, r: Reservation) -> None:
        with self._conn.cursor() as cur:
            cur.execute("INSERT INTO stock_reservations (sales_document_id, product_id, on_invoice, quantity)"
                        " VALUES (%s,%s,%s,%s)", (r.sales_document_id, r.product_id, r.on_invoice, r.quantity))

    def set_reserved(self, r: Reservation, quantity: Decimal) -> None:
        key = (r.sales_document_id, r.product_id, r.on_invoice)
        where = " WHERE sales_document_id=%s AND product_id=%s AND on_invoice=%s"
        with self._conn.cursor() as cur:
            if quantity > 0:
                cur.execute("UPDATE stock_reservations SET quantity=%s" + where, (quantity, *key))
            else:
                cur.execute("DELETE FROM stock_reservations" + where, key)

    def release(self, document_id: int) -> None:
        with self._conn.cursor() as cur:
            cur.execute("DELETE FROM stock_reservations WHERE sales_document_id=%s", (document_id,))

    def reservations(self, product_id: int | None = None) -> list[Reservation]:
        sql = ("SELECT r.*, d.full_number, p.name, p.unit, p.stock,"
               " (SELECT SUM(x.quantity) FROM stock_reservations x WHERE x.product_id=p.id) AS reserved"
               " FROM stock_reservations r JOIN sales_documents d ON d.id=r.sales_document_id"
               " JOIN products p ON p.id=r.product_id")
        params: tuple = ()
        if product_id is not None:
            sql, params = sql + " WHERE r.product_id=%s", (product_id,)
        return [Reservation(r["sales_document_id"], r["product_id"], bool(r["on_invoice"]), r["quantity"],
                            r["full_number"], r["name"], r["unit"], r["stock"], r["reserved"])
                for r in self._all(sql + " ORDER BY d.issue_date, d.id, p.name", params)]
