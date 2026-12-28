"""Acceso a datos de rollos, retales y reservas."""
from __future__ import annotations

from dataclasses import asdict
from decimal import Decimal

from ..domain.rolls import Lot, Reservation
from .base import Repository, Where

_SELECT = "SELECT l.*, p.name AS product_name FROM stock_lots l JOIN products p ON p.id=l.product_id"
_EDITABLE = ("kind", "supplier_lot", "location", "width_cm", "length_m", "quantity")
_RESERVATION = " WHERE sales_document_id=%s AND product_id=%s AND on_invoice=%s"


def _lot(r: dict) -> Lot:
    return Lot(r["product_id"], r["width_cm"], r["length_m"], r["quantity"], r["kind"], r["supplier_lot"],
               r["location"], r["parent_id"], r["created_at"], r["product_name"], r["id"])


class RollsRepository(Repository):
    """Los cambios de cantidad se hacen con la fila del producto bloqueada."""

    # ---------- rollos y retales ----------
    def get(self, lot_id: int) -> Lot | None:
        row = self._one(_SELECT + " WHERE l.id=%s", (lot_id,))
        return _lot(row) if row else None

    def of_product(self, product_id: int) -> list[Lot]:
        return [_lot(r) for r in self._all(_SELECT + " WHERE l.product_id=%s AND l.quantity>0 ORDER BY l.id",
                                           (product_id,))]

    def search(self, text: str = "", kind: str | None = None, include_empty: bool = False) -> list[Lot]:
        where = Where().opt("l.kind=%s", kind).like(text, "p.name", "p.reference", "l.supplier_lot", "l.location")
        if not include_empty:
            where.add("l.quantity>0")
        return [_lot(r) for r in self._all(f"{_SELECT}{where} ORDER BY p.name, l.kind, l.id LIMIT 1000", where.params)]

    def insert(self, lot: Lot) -> int:
        fields = asdict(lot)
        return self._insert("stock_lots", product_id=lot.product_id, parent_id=lot.parent_id,
                            **{f: fields[f] for f in _EDITABLE})

    def update(self, lot: Lot) -> None:
        self._update("stock_lots", lot.id, **{f: getattr(lot, f) for f in _EDITABLE})

    # ---------- reservas ----------
    def reserve(self, r: Reservation) -> None:
        self._insert("stock_reservations", sales_document_id=r.sales_document_id, product_id=r.product_id,
                     on_invoice=r.on_invoice, quantity=r.quantity)

    def set_reserved(self, r: Reservation, quantity: Decimal) -> None:
        key = (r.sales_document_id, r.product_id, r.on_invoice)
        if quantity > 0:
            self._run("UPDATE stock_reservations SET quantity=%s" + _RESERVATION, (quantity, *key))
        else:
            self._run("DELETE FROM stock_reservations" + _RESERVATION, key)

    def release(self, document_id: int) -> None:
        self._run("DELETE FROM stock_reservations WHERE sales_document_id=%s", (document_id,))

    def reservations(self, product_id: int | None = None) -> list[Reservation]:
        where = Where().opt("r.product_id=%s", product_id)
        rows = self._all(
            "SELECT r.*, d.full_number, p.name, p.unit, p.stock,"
            " (SELECT SUM(x.quantity) FROM stock_reservations x WHERE x.product_id=p.id) AS reserved"
            " FROM stock_reservations r JOIN sales_documents d ON d.id=r.sales_document_id"
            f" JOIN products p ON p.id=r.product_id{where} ORDER BY d.issue_date, d.id, p.name", where.params)
        return [Reservation(r["sales_document_id"], r["product_id"], bool(r["on_invoice"]), r["quantity"],
                            r["full_number"], r["name"], r["unit"], r["stock"], r["reserved"]) for r in rows]
