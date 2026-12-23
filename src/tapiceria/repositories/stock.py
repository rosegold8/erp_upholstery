"""Acceso a datos de movimientos de stock y ajustes."""
from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

from ..domain.stock import StockMovement


class StockRepository:
    def __init__(self, conn):
        self._conn = conn

    def apply_delta(self, product_id: int, delta: Decimal) -> None:
        """Debe llamarse con la fila del producto ya bloqueada (get(..., for_update=True))."""
        with self._conn.cursor() as cur:
            cur.execute("UPDATE products SET stock = stock + %s WHERE id=%s", (delta, product_id))

    def add_movement(self, product_id: int, movement_type: str, quantity: Decimal,
                     unit_cost: Decimal | None, reason: str | None, ref_type: str | None,
                     ref_id: int | None, user_id: int, lot_id: int | None = None) -> int:
        with self._conn.cursor() as cur:
            cur.execute(
                "INSERT INTO stock_movements (product_id, movement_type, quantity, unit_cost,"
                " reason, ref_type, ref_id, user_id, lot_id) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                (product_id, movement_type, quantity, unit_cost, reason, ref_type, ref_id,
                 user_id, lot_id))
            return cur.lastrowid

    def list_movements(self, product_id: int | None = None, movement_type: str | None = None,
                       date_from: date | None = None, date_to: date | None = None,
                       limit: int = 500) -> list[StockMovement]:
        sql = ("SELECT m.id, m.product_id, p.reference, p.name AS product_name, m.movement_type,"
               " m.quantity, m.unit_cost, m.reason, m.ref_type, m.ref_id,"
               " u.full_name AS user_name, m.created_at, m.lot_id"
               " FROM stock_movements m JOIN products p ON p.id=m.product_id"
               " JOIN users u ON u.id=m.user_id WHERE 1=1")
        params: list = []
        if product_id is not None:
            sql += " AND m.product_id=%s"
            params.append(product_id)
        if movement_type:
            sql += " AND m.movement_type=%s"
            params.append(movement_type)
        if date_from:
            sql += " AND m.created_at >= %s"
            params.append(date_from)
        if date_to:
            sql += " AND m.created_at < %s"
            params.append(date_to + timedelta(days=1))
        sql += " ORDER BY m.created_at DESC, m.id DESC LIMIT %s"
        params.append(int(limit))
        with self._conn.cursor() as cur:
            cur.execute(sql, params)
            return [StockMovement.from_row(r) for r in cur.fetchall()]


class SettingsRepository:
    def __init__(self, conn):
        self._conn = conn

    def get(self, key: str, default: str | None = None) -> str | None:
        with self._conn.cursor() as cur:
            cur.execute("SELECT v FROM settings WHERE k=%s", (key,))
            row = cur.fetchone()
        return row["v"] if row else default

    def set(self, key: str, value: str) -> None:
        with self._conn.cursor() as cur:
            cur.execute("INSERT INTO settings (k, v) VALUES (%s,%s)"
                        " ON DUPLICATE KEY UPDATE v=VALUES(v)", (key, value))
