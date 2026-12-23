"""Acceso a datos de productos y categorías."""
from __future__ import annotations

from ..domain.product import Category, Product

_RESERVED = "COALESCE((SELECT SUM(r.quantity) FROM stock_reservations r WHERE r.product_id=p.id),0)"
_SELECT = (f"SELECT p.*, {_RESERVED} AS reserved, c.name AS category_name FROM products p "
           "LEFT JOIN categories c ON c.id = p.category_id")


class ProductsRepository:
    def __init__(self, conn):
        self._conn = conn

    def _one(self, sql, params) -> Product | None:
        with self._conn.cursor() as cur:
            cur.execute(sql, params)
            row = cur.fetchone()
        return Product.from_row(row) if row else None

    def get(self, product_id: int, for_update: bool = False) -> Product | None:
        if for_update:  # sin JOIN, para bloquear únicamente la fila del producto
            return self._one(f"SELECT p.*, {_RESERVED} AS reserved, NULL AS category_name FROM products p"
                             " WHERE p.id=%s FOR UPDATE", (product_id,))
        return self._one(_SELECT + " WHERE p.id=%s", (product_id,))

    def find_by_reference(self, reference: str) -> Product | None:
        return self._one(_SELECT + " WHERE p.reference=%s", (reference,))

    def search(self, text: str = "", category_id: int | None = None,
               include_inactive: bool = False, low_stock_only: bool = False,
               limit: int = 1000) -> list[Product]:
        sql, params = _SELECT + " WHERE 1=1", []
        if not include_inactive:
            sql += " AND p.active=1"
        if category_id is not None:
            sql += " AND p.category_id=%s"
            params.append(category_id)
        if low_stock_only:
            sql += (f" AND p.kind='producto' AND (p.stock<{_RESERVED}"
                    f" OR (p.min_stock>0 AND p.stock-{_RESERVED}<=p.min_stock))")
        text = (text or "").strip()
        if text:
            like = f"%{text}%"
            sql += " AND (p.reference LIKE %s OR p.name LIKE %s OR p.description LIKE %s)"
            params += [like] * 3
        sql += " ORDER BY p.name LIMIT %s"
        params.append(int(limit))
        with self._conn.cursor() as cur:
            cur.execute(sql, params)
            return [Product.from_row(r) for r in cur.fetchall()]

    def create(self, p: Product) -> int:
        with self._conn.cursor() as cur:
            cur.execute(
                "INSERT INTO products (reference, name, description, category_id, kind, unit,"
                " sale_price, cost_price, vat_rate, min_stock, usable_width_cm, pattern_repeat_cm, by_roll)"
                " VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                (p.reference, p.name, p.description, p.category_id, p.kind, p.unit,
                 p.sale_price, p.cost_price, p.vat_rate, p.min_stock, p.usable_width_cm, p.pattern_repeat_cm,
                 p.by_roll))
            return cur.lastrowid

    def update(self, p: Product) -> None:
        """No modifica `stock`: solo lo cambian los movimientos de inventario."""
        with self._conn.cursor() as cur:
            cur.execute(
                "UPDATE products SET reference=%s, name=%s, description=%s, category_id=%s,"
                " kind=%s, unit=%s, sale_price=%s, cost_price=%s, vat_rate=%s, min_stock=%s,"
                " usable_width_cm=%s, pattern_repeat_cm=%s, by_roll=%s"
                " WHERE id=%s",
                (p.reference, p.name, p.description, p.category_id, p.kind, p.unit,
                 p.sale_price, p.cost_price, p.vat_rate, p.min_stock, p.usable_width_cm,
                 p.pattern_repeat_cm, p.by_roll, p.id))

    def set_active(self, product_id: int, active: bool) -> None:
        with self._conn.cursor() as cur:
            cur.execute("UPDATE products SET active=%s WHERE id=%s", (int(active), product_id))

    def set_cost(self, product_id: int, cost) -> None:
        with self._conn.cursor() as cur:
            cur.execute("UPDATE products SET cost_price=%s WHERE id=%s", (cost, product_id))


class CategoriesRepository:
    def __init__(self, conn):
        self._conn = conn

    def _one(self, sql, params) -> Category | None:
        with self._conn.cursor() as cur:
            cur.execute(sql, params)
            r = cur.fetchone()
        return Category(r["name"], r["id"], bool(r["active"])) if r else None

    def get(self, category_id: int) -> Category | None:
        return self._one("SELECT * FROM categories WHERE id=%s", (category_id,))

    def find_by_name(self, name: str) -> Category | None:
        return self._one("SELECT * FROM categories WHERE name=%s", (name,))

    def list(self, include_inactive: bool = False) -> list[Category]:
        sql = "SELECT * FROM categories" + ("" if include_inactive else " WHERE active=1")
        with self._conn.cursor() as cur:
            cur.execute(sql + " ORDER BY name")
            return [Category(r["name"], r["id"], bool(r["active"])) for r in cur.fetchall()]

    def create(self, name: str) -> int:
        with self._conn.cursor() as cur:
            cur.execute("INSERT INTO categories (name) VALUES (%s)", (name,))
            return cur.lastrowid

    def rename(self, category_id: int, name: str) -> None:
        with self._conn.cursor() as cur:
            cur.execute("UPDATE categories SET name=%s WHERE id=%s", (name, category_id))

    def set_active(self, category_id: int, active: bool) -> None:
        with self._conn.cursor() as cur:
            cur.execute("UPDATE categories SET active=%s WHERE id=%s", (int(active), category_id))
