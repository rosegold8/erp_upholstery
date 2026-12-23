"""Acceso a datos de las órdenes de trabajo."""
from __future__ import annotations

from collections import defaultdict
from datetime import date
from decimal import Decimal

from ..domain.work import Material, StageMark, TimeEntry, WorkOrder

_SELECT = ("SELECT w.*, d.full_number, c.name AS customer_name, l.description, l.quantity, l.estimate_id,"
           " f.name AS furniture_name,"
           " (SELECT COALESCE(SUM(t.minutes),0) FROM work_time_entries t WHERE t.work_order_id=w.id) AS minutes,"
           " (SELECT COUNT(*) FROM work_time_entries t WHERE t.work_order_id=w.id AND t.minutes IS NULL) AS running"
           " FROM work_orders w JOIN sales_documents d ON d.id=w.sales_document_id"
           " JOIN customers c ON c.id=d.customer_id JOIN sales_document_lines l ON l.id=w.sales_line_id"
           " LEFT JOIN furniture_items f ON f.id=l.furniture_id")
_TIMES = "SELECT t.*, u.full_name FROM work_time_entries t JOIN users u ON u.id=t.user_id"
_MATERIALS = "SELECT m.*, p.name, p.unit FROM work_order_materials m JOIN products p ON p.id=m.product_id"


def _time(r: dict) -> TimeEntry:
    return TimeEntry(r["work_order_id"], r["stage"], r["user_id"], r["started_at"], r["minutes"], r["correction"],
                     r["full_name"], r["id"])


def _material(r: dict) -> Material:
    return Material(r["work_order_id"], r["product_id"], r["quantity"], r["unit_cost"], r["waste"], r["lot_id"],
                    r["from_shop"], r["from_line"], bool(r["returned"]), r["name"], r["unit"], r["created_at"], r["id"])


class WorkOrdersRepository:
    def __init__(self, conn):
        self._conn = conn

    def _run(self, sql: str, params=()):
        with self._conn.cursor() as cur:
            cur.execute(sql, params)
            return cur.fetchall() if cur.description else cur.lastrowid

    # ---------- órdenes ----------
    def _orders(self, where: str, params=()) -> list[WorkOrder]:
        rows = self._run(_SELECT + where, params)
        marks: dict[int, dict[str, StageMark]] = defaultdict(dict)
        if rows:
            ids = [r["id"] for r in rows]
            for m in self._run("SELECT * FROM work_order_stages WHERE work_order_id IN ("
                               + ",".join(["%s"] * len(ids)) + ")", ids):
                marks[m["work_order_id"]][m["stage"]] = StageMark(m["stage"], bool(m["skipped"]), m["reason"],
                                                                  m["closed_at"])
        return [WorkOrder(r["sales_document_id"], r["sales_line_id"], r["status"], r["promised_on"], r["delivered_on"],
                          r["notes"] or "", r["full_number"], r["customer_name"], r["description"], r["quantity"],
                          r["furniture_name"] or "", r["estimate_id"], marks[r["id"]], int(r["minutes"]),
                          bool(r["running"]), r["id"]) for r in rows]

    def lock(self, order_id: int) -> None:
        self._run("SELECT id FROM work_orders WHERE id=%s FOR UPDATE", (order_id,))

    def get(self, order_id: int) -> WorkOrder | None:
        return next(iter(self._orders(" WHERE w.id=%s", (order_id,))), None)

    def of_document(self, document_id: int) -> list[WorkOrder]:
        return self._orders(" WHERE w.sales_document_id=%s ORDER BY w.id", (document_id,))

    def search(self, text: str = "", status: str | None = None) -> list[WorkOrder]:
        sql, params = " WHERE 1=1", []
        if status:
            sql += " AND w.status=%s"
            params.append(status)
        if (text or "").strip():
            sql += " AND (d.full_number LIKE %s OR c.name LIKE %s OR l.description LIKE %s OR f.name LIKE %s)"
            params += [f"%{text.strip()}%"] * 4
        return self._orders(sql + " ORDER BY w.promised_on IS NULL, w.promised_on, w.id LIMIT 1000", params)

    def insert(self, document_id: int, line_id: int) -> int:
        return self._run("INSERT INTO work_orders (sales_document_id, sales_line_id) VALUES (%s,%s)",
                         (document_id, line_id))

    def update(self, order_id: int, promised_on: date | None, notes: str) -> None:
        self._run("UPDATE work_orders SET promised_on=%s, notes=%s WHERE id=%s", (promised_on, notes, order_id))

    def set_status(self, order_id: int, status: str, delivered_on: date | None = None) -> None:
        self._run("UPDATE work_orders SET status=%s, delivered_on=%s WHERE id=%s", (status, delivered_on, order_id))

    # ---------- fases ----------
    def close_stage(self, order_id: int, m: StageMark, user_id: int) -> None:
        self._run("INSERT INTO work_order_stages (work_order_id, stage, skipped, reason, closed_at, user_id)"
                  " VALUES (%s,%s,%s,%s,%s,%s)", (order_id, m.stage, m.skipped, m.reason, m.closed_at, user_id))

    def reopen_stage(self, order_id: int, stage: str) -> None:
        self._run("DELETE FROM work_order_stages WHERE work_order_id=%s AND stage=%s", (order_id, stage))

    # ---------- tiempos ----------
    def times(self, order_id: int) -> list[TimeEntry]:
        return [_time(r) for r in self._run(_TIMES + " WHERE t.work_order_id=%s ORDER BY t.started_at, t.id",
                                            (order_id,))]

    def time(self, entry_id: int) -> TimeEntry | None:
        rows = self._run(_TIMES + " WHERE t.id=%s", (entry_id,))
        return _time(rows[0]) if rows else None

    def running(self, user_id: int) -> TimeEntry | None:
        rows = self._run(_TIMES + " WHERE t.user_id=%s AND t.minutes IS NULL", (user_id,))
        return _time(rows[0]) if rows else None

    def insert_time(self, t: TimeEntry) -> int:
        return self._run("INSERT INTO work_time_entries (work_order_id, stage, user_id, started_at, minutes, correction)"
                         " VALUES (%s,%s,%s,%s,%s,%s)",
                         (t.work_order_id, t.stage, t.user_id, t.started_at, t.minutes, t.correction))

    def set_minutes(self, entry_id: int, minutes: int, correction: str = "") -> None:
        self._run("UPDATE work_time_entries SET minutes=%s, correction=%s WHERE id=%s", (minutes, correction, entry_id))

    # ---------- material ----------
    def materials(self, order_id: int) -> list[Material]:
        return [_material(r) for r in self._run(_MATERIALS + " WHERE m.work_order_id=%s ORDER BY m.id", (order_id,))]

    def material(self, material_id: int) -> Material | None:
        rows = self._run(_MATERIALS + " WHERE m.id=%s", (material_id,))
        return _material(rows[0]) if rows else None

    def insert_material(self, m: Material, user_id: int) -> int:
        return self._run("INSERT INTO work_order_materials (work_order_id, product_id, lot_id, quantity, waste, unit_cost,"
                         " from_shop, from_line, user_id) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                         (m.work_order_id, m.product_id, m.lot_id, m.quantity, m.waste, m.unit_cost, m.from_shop,
                          m.from_line, user_id))

    def set_returned(self, material_id: int) -> None:
        self._run("UPDATE work_order_materials SET returned=1 WHERE id=%s", (material_id,))

    def already_out(self, document_id: int) -> dict[int, Decimal]:
        """Por producto, lo que las órdenes de un pedido ya sacaron de sus líneas de venta."""
        return {r["product_id"]: r["q"] for r in self._run(
            "SELECT m.product_id, SUM(m.from_line) AS q FROM work_order_materials m JOIN work_orders w"
            " ON w.id=m.work_order_id WHERE w.sales_document_id=%s AND m.returned=0 GROUP BY m.product_id"
            " HAVING q>0", (document_id,))}
