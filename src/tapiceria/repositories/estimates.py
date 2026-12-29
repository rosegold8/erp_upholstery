"""Acceso a datos de los cálculos de tapicería y los tipos de pieza."""
from __future__ import annotations

from ..domain.estimates import Component, Estimate, PieceType, calc_from_json
from .base import Repository


class EstimatesRepository(Repository):
    # ---------- cálculos ----------
    def insert(self, e: Estimate) -> int:
        item_id = self._insert("estimate_items", piece_type_id=e.piece_type_id, description=e.description,
                               quantity=e.quantity, labour_price=e.labour_price, margin_pct=e.margin_pct,
                               fixed_price=e.fixed_price, materials_cost=e.materials_cost, unit_price=e.unit_price)
        for i, c in enumerate(e.components, start=1):
            self._insert("estimate_components", item_id=item_id, line_no=i, kind=c.calc.kind, product_id=c.product_id,
                         description=c.description, data=c.calc.to_json(), quantity=c.quantity,
                         unit_cost=c.unit_cost, cost=c.cost)
        return item_id

    def get(self, item_id: int) -> Estimate | None:
        r = self._one("SELECT * FROM estimate_items WHERE id=%s", (item_id,))
        if not r:
            return None
        parts = tuple(Component(c["description"], c["unit_cost"], calc_from_json(c["kind"], c["data"]),
                                c["product_id"], c["quantity"], c["cost"])
                      for c in self._all("SELECT * FROM estimate_components WHERE item_id=%s ORDER BY line_no",
                                         (item_id,)))
        return Estimate(r["description"], r["quantity"], r["labour_price"], r["margin_pct"], parts, r["fixed_price"],
                        r["piece_type_id"], r["materials_cost"], r["unit_price"], r["id"])

    def delete_unused(self, ids) -> None:
        """Borra los que ya no usa ninguna línea. Un pedido puede compartir el de su presupuesto."""
        for item_id in sorted(ids):
            if not self._one("SELECT 1 FROM sales_document_lines WHERE estimate_id=%s LIMIT 1", (item_id,)):
                self._run("DELETE FROM estimate_items WHERE id=%s", (item_id,))

    # ---------- tipos de pieza ----------
    def types(self, include_inactive: bool = False) -> list[PieceType]:
        where = "" if include_inactive else " WHERE active=1"
        return [PieceType(r["name"], r["labour_price"], bool(r["active"]), r["id"])
                for r in self._all(f"SELECT * FROM piece_types{where} ORDER BY name")]

    def insert_type(self, p: PieceType) -> int:
        return self._insert("piece_types", name=p.name, labour_price=p.labour_price, active=p.active)

    def update_type(self, p: PieceType) -> None:
        self._update("piece_types", p.id, name=p.name, labour_price=p.labour_price, active=p.active)
