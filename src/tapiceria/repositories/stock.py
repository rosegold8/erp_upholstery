"""Acceso a datos de movimientos de stock y ajustes."""
from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

from ..domain.stock import StockMovement
from .base import Repository, Where


class StockRepository(Repository):
    def apply_delta(self, product_id: int, delta: Decimal) -> None:
        """Debe llamarse con la fila del producto ya bloqueada (get(..., for_update=True))."""
        self._run("UPDATE products SET stock = stock + %s WHERE id=%s", (delta, product_id))

    def add_movement(self, product_id: int, movement_type: str, quantity: Decimal,
                     unit_cost: Decimal | None, reason: str | None, ref_type: str | None,
                     ref_id: int | None, user_id: int, lot_id: int | None = None) -> int:
        return self._insert("stock_movements", product_id=product_id, movement_type=movement_type, quantity=quantity,
                            unit_cost=unit_cost, reason=reason, ref_type=ref_type, ref_id=ref_id, user_id=user_id,
                            lot_id=lot_id)

    def list_movements(self, product_id: int | None = None, movement_type: str | None = None,
                       date_from: date | None = None, date_to: date | None = None,
                       limit: int = 500) -> list[StockMovement]:
        where = (Where().opt("m.product_id=%s", product_id).opt("m.movement_type=%s", movement_type)
                 .opt("m.created_at >= %s", date_from)
                 .opt("m.created_at < %s", date_to and date_to + timedelta(days=1)))
        sql = ("SELECT m.id, m.product_id, p.reference, p.name AS product_name, m.movement_type,"
               " m.quantity, m.unit_cost, m.reason, m.ref_type, m.ref_id,"
               " u.full_name AS user_name, m.created_at, m.lot_id"
               " FROM stock_movements m JOIN products p ON p.id=m.product_id"
               f" JOIN users u ON u.id=m.user_id{where} ORDER BY m.created_at DESC, m.id DESC LIMIT %s")
        return [StockMovement.from_row(r) for r in self._all(sql, [*where.params, int(limit)])]


class SettingsRepository(Repository):
    def get(self, key: str, default: str | None = None) -> str | None:
        row = self._one("SELECT v FROM settings WHERE k=%s", (key,))
        return row["v"] if row else default

    def set(self, key: str, value: str) -> None:
        self._run("INSERT INTO settings (k, v) VALUES (%s,%s) ON DUPLICATE KEY UPDATE v=VALUES(v)", (key, value))
