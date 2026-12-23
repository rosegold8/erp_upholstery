"""Acceso a datos de los cálculos de tapicería y los tipos de pieza."""
from __future__ import annotations

from ..domain.estimates import Component, Estimate, PieceType, calc_from_json


class EstimatesRepository:
    def __init__(self, conn):
        self._conn = conn

    # ---------- cálculos ----------
    def insert(self, e: Estimate) -> int:
        with self._conn.cursor() as cur:
            cur.execute("INSERT INTO estimate_items (piece_type_id, description, quantity, labour_price, margin_pct,"
                        " fixed_price, materials_cost, unit_price) VALUES (%s,%s,%s,%s,%s,%s,%s,%s)",
                        (e.piece_type_id, e.description, e.quantity, e.labour_price, e.margin_pct, e.fixed_price,
                         e.materials_cost, e.unit_price))
            item_id = cur.lastrowid
            for i, c in enumerate(e.components, start=1):
                cur.execute("INSERT INTO estimate_components (item_id, line_no, kind, product_id, description, data,"
                            " quantity, unit_cost, cost) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                            (item_id, i, c.calc.kind, c.product_id, c.description, c.calc.to_json(), c.quantity,
                             c.unit_cost, c.cost))
        return item_id

    def get(self, item_id: int) -> Estimate | None:
        with self._conn.cursor() as cur:
            cur.execute("SELECT * FROM estimate_items WHERE id=%s", (item_id,))
            r = cur.fetchone()
            if not r:
                return None
            cur.execute("SELECT * FROM estimate_components WHERE item_id=%s ORDER BY line_no", (item_id,))
            parts = tuple(Component(c["description"], c["unit_cost"], calc_from_json(c["kind"], c["data"]),
                                    c["product_id"], c["quantity"], c["cost"]) for c in cur.fetchall())
        return Estimate(r["description"], r["quantity"], r["labour_price"], r["margin_pct"], parts, r["fixed_price"],
                        r["piece_type_id"], r["materials_cost"], r["unit_price"], r["id"])

    def delete_unused(self, ids) -> None:
        """Borra los que ya no usa ninguna línea. Un pedido puede compartir el de su presupuesto."""
        with self._conn.cursor() as cur:
            for item_id in sorted(ids):
                cur.execute("SELECT 1 FROM sales_document_lines WHERE estimate_id=%s LIMIT 1", (item_id,))
                if not cur.fetchone():
                    cur.execute("DELETE FROM estimate_items WHERE id=%s", (item_id,))

    # ---------- tipos de pieza ----------
    def types(self, include_inactive: bool = False) -> list[PieceType]:
        with self._conn.cursor() as cur:
            cur.execute("SELECT * FROM piece_types" + ("" if include_inactive else " WHERE active=1")
                        + " ORDER BY name")
            return [PieceType(r["name"], r["labour_price"], bool(r["active"]), r["id"]) for r in cur.fetchall()]

    def insert_type(self, p: PieceType) -> int:
        with self._conn.cursor() as cur:
            cur.execute("INSERT INTO piece_types (name, labour_price, active) VALUES (%s,%s,%s)",
                        (p.name, p.labour_price, p.active))
            return cur.lastrowid

    def update_type(self, p: PieceType) -> None:
        with self._conn.cursor() as cur:
            cur.execute("UPDATE piece_types SET name=%s, labour_price=%s, active=%s WHERE id=%s",
                        (p.name, p.labour_price, p.active, p.id))
