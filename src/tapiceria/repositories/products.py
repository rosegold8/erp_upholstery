"""Acceso a datos de productos y categorías."""
from __future__ import annotations

from ..domain.product import Category, Product
from .base import Repository, Where

_RESERVED = "COALESCE((SELECT SUM(r.quantity) FROM stock_reservations r WHERE r.product_id=p.id),0)"
_SELECT = (f"SELECT p.*, {_RESERVED} AS reserved, c.name AS category_name FROM products p "
           "LEFT JOIN categories c ON c.id = p.category_id")


_FIELDS = ("reference", "name", "description", "category_id", "kind", "unit", "sale_price", "cost_price",
           "vat_rate", "min_stock", "usable_width_cm", "pattern_repeat_cm", "by_roll")


class ProductsRepository(Repository):
    def _product(self, sql: str, params) -> Product | None:
        row = self._one(sql, params)
        return Product.from_row(row) if row else None

    def get(self, product_id: int, for_update: bool = False) -> Product | None:
        if for_update:  # sin JOIN, para bloquear únicamente la fila del producto
            return self._product(f"SELECT p.*, {_RESERVED} AS reserved, NULL AS category_name FROM products p"
                                 " WHERE p.id=%s FOR UPDATE", (product_id,))
        return self._product(_SELECT + " WHERE p.id=%s", (product_id,))

    def find_by_reference(self, reference: str) -> Product | None:
        return self._product(_SELECT + " WHERE p.reference=%s", (reference,))

    def search(self, text: str = "", category_id: int | None = None, include_inactive: bool = False,
               low_stock_only: bool = False, limit: int = 10_000) -> list[Product]:
        where = Where().opt("p.category_id=%s", category_id).like(text, "p.reference", "p.name", "p.description")
        if not include_inactive:
            where.add("p.active=1")
        if low_stock_only:
            where.add(f"p.kind='producto' AND (p.stock<{_RESERVED}"
                      f" OR (p.min_stock>0 AND p.stock-{_RESERVED}<=p.min_stock))")
        return [Product.from_row(r) for r in self._all(f"{_SELECT}{where} ORDER BY p.name LIMIT %s",
                                                       [*where.params, int(limit)])]

    def create(self, p: Product) -> int:
        return self._insert("products", **{f: getattr(p, f) for f in _FIELDS})

    def update(self, p: Product) -> None:
        """No modifica `stock`: solo lo cambian los movimientos de inventario."""
        self._update("products", p.id, **{f: getattr(p, f) for f in _FIELDS})

    def set_active(self, product_id: int, active: bool) -> None:
        self._update("products", product_id, active=int(active))

    def set_cost(self, product_id: int, cost) -> None:
        self._update("products", product_id, cost_price=cost)


def _category(r: dict) -> Category:
    return Category(r["name"], r["id"], bool(r["active"]))


class CategoriesRepository(Repository):
    def _category_by(self, column: str, value) -> Category | None:
        row = self._one(f"SELECT * FROM categories WHERE {column}=%s", (value,))
        return _category(row) if row else None

    def get(self, category_id: int) -> Category | None:
        return self._category_by("id", category_id)

    def find_by_name(self, name: str) -> Category | None:
        return self._category_by("name", name)

    def list(self, include_inactive: bool = False) -> list[Category]:
        where = "" if include_inactive else " WHERE active=1"
        return [_category(r) for r in self._all(f"SELECT * FROM categories{where} ORDER BY name")]

    def create(self, name: str) -> int:
        return self._insert("categories", name=name)

    def rename(self, category_id: int, name: str) -> None:
        self._update("categories", category_id, name=name)

    def set_active(self, category_id: int, active: bool) -> None:
        self._update("categories", category_id, active=int(active))
