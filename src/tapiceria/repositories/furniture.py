"""Acceso a datos de los muebles de los clientes."""
from __future__ import annotations

from ..domain.furniture import Furniture, Job

_SELECT = ("SELECT f.*, c.name AS customer_name,"
           " (SELECT COUNT(*) FROM attachments a WHERE a.entity='furniture' AND a.entity_id=f.id) AS photos,"
           " (SELECT MAX(COALESCE(d.issue_date, DATE(d.created_at))) FROM sales_document_lines l"
           "  JOIN sales_documents d ON d.id=l.document_id WHERE l.furniture_id=f.id AND d.status<>'anulado') AS last_job"
           " FROM furniture_items f JOIN customers c ON c.id=f.customer_id")


def _item(r: dict) -> Furniture:
    return Furniture(r["customer_id"], r["name"], r["notes"] or "", bool(r["active"]), r["id"], r["customer_name"],
                     r["photos"], r["last_job"])


class FurnitureRepository:
    def __init__(self, conn):
        self._conn = conn

    def _all(self, sql: str, params) -> list[dict]:
        with self._conn.cursor() as cur:
            cur.execute(sql, params)
            return cur.fetchall()

    def lock(self, item_id: int) -> None:
        self._all("SELECT id FROM furniture_items WHERE id=%s FOR UPDATE", (item_id,))

    def get(self, item_id: int) -> Furniture | None:
        rows = self._all(_SELECT + " WHERE f.id=%s", (item_id,))
        return _item(rows[0]) if rows else None

    def search(self, text: str = "", customer_id: int | None = None, include_inactive: bool = False) -> list[Furniture]:
        sql, params = _SELECT + " WHERE 1=1", []
        if not include_inactive:
            sql += " AND f.active=1"
        if customer_id is not None:
            sql += " AND f.customer_id=%s"
            params.append(customer_id)
        if (text or "").strip():
            sql += " AND (f.name LIKE %s OR f.notes LIKE %s OR c.name LIKE %s)"
            params += [f"%{text.strip()}%"] * 3
        return [_item(r) for r in self._all(sql + " ORDER BY c.name, f.name, f.id LIMIT 1000", params)]

    def jobs(self, item_id: int) -> list[Job]:
        """Del más reciente al más antiguo."""
        rows = self._all("SELECT d.id, d.doc_type, d.full_number, COALESCE(d.issue_date, DATE(d.created_at)) AS day,"
                         " d.status, l.description, l.quantity, l.line_subtotal FROM sales_document_lines l"
                         " JOIN sales_documents d ON d.id=l.document_id WHERE l.furniture_id=%s"
                         " ORDER BY day DESC, d.id DESC, l.line_no", (item_id,))
        return [Job(r["id"], r["doc_type"], r["full_number"], r["day"], r["status"], r["description"], r["quantity"],
                    r["line_subtotal"]) for r in rows]

    def insert(self, f: Furniture) -> int:
        with self._conn.cursor() as cur:
            cur.execute("INSERT INTO furniture_items (customer_id, name, notes) VALUES (%s,%s,%s)",
                        (f.customer_id, f.name, f.notes))
            return cur.lastrowid

    def update(self, f: Furniture) -> None:
        with self._conn.cursor() as cur:
            cur.execute("UPDATE furniture_items SET customer_id=%s, name=%s, notes=%s, active=%s WHERE id=%s",
                        (f.customer_id, f.name, f.notes, f.active, f.id))
