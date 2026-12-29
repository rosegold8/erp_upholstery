"""Acceso a datos de los muebles de los clientes."""
from __future__ import annotations

from ..domain.furniture import Furniture, Job
from .base import Repository, Where

_SELECT = ("SELECT f.*, c.name AS customer_name,"
           " (SELECT COUNT(*) FROM attachments a WHERE a.entity='furniture' AND a.entity_id=f.id) AS photos,"
           " (SELECT MAX(COALESCE(d.issue_date, DATE(d.created_at))) FROM sales_document_lines l"
           "  JOIN sales_documents d ON d.id=l.document_id WHERE l.furniture_id=f.id AND d.status<>'anulado') AS last_job"
           " FROM furniture_items f JOIN customers c ON c.id=f.customer_id")


def _item(r: dict) -> Furniture:
    return Furniture(r["customer_id"], r["name"], r["notes"] or "", bool(r["active"]), r["id"], r["customer_name"],
                     r["photos"], r["last_job"])


class FurnitureRepository(Repository):
    def lock(self, item_id: int) -> None:
        self._all("SELECT id FROM furniture_items WHERE id=%s FOR UPDATE", (item_id,))

    def get(self, item_id: int) -> Furniture | None:
        row = self._one(_SELECT + " WHERE f.id=%s", (item_id,))
        return _item(row) if row else None

    def search(self, text: str = "", customer_id: int | None = None, include_inactive: bool = False) -> list[Furniture]:
        where = Where().opt("f.customer_id=%s", customer_id).like(text, "f.name", "f.notes", "c.name")
        if not include_inactive:
            where.add("f.active=1")
        return [_item(r) for r in self._all(f"{_SELECT}{where} ORDER BY c.name, f.name, f.id LIMIT 1000",
                                            where.params)]

    def jobs(self, item_id: int) -> list[Job]:
        """Del más reciente al más antiguo."""
        rows = self._all("SELECT d.id, d.doc_type, d.full_number, COALESCE(d.issue_date, DATE(d.created_at)) AS day,"
                         " d.status, l.description, l.quantity, l.line_subtotal FROM sales_document_lines l"
                         " JOIN sales_documents d ON d.id=l.document_id WHERE l.furniture_id=%s"
                         " ORDER BY day DESC, d.id DESC, l.line_no", (item_id,))
        return [Job(r["id"], r["doc_type"], r["full_number"], r["day"], r["status"], r["description"], r["quantity"],
                    r["line_subtotal"]) for r in rows]

    def insert(self, f: Furniture) -> int:
        return self._insert("furniture_items", customer_id=f.customer_id, name=f.name, notes=f.notes)

    def update(self, f: Furniture) -> None:
        self._update("furniture_items", f.id, customer_id=f.customer_id, name=f.name, notes=f.notes, active=f.active)
