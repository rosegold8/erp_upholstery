"""Registro de auditoría."""
from __future__ import annotations

import json
from datetime import date, timedelta

from ..domain.home import Event
from .base import Repository

_EVENTS = (
    "SELECT a.created_at, a.action, COALESCE(a.detail,'') AS detail, COALESCE(s.doc_type,'') AS doc_type,"
    " COALESCE(s.full_number,o.number,'') AS number, COALESCE(c.name,v.name,'') AS party,"
    " COALESCE(s.total,y.amount,o.total,g.total) AS amount, COALESCE(p.name,'') AS product,"
    " COALESCE(p.unit,'') AS unit, COALESCE(f.name,l.description,'') AS work"
    " FROM audit_log a"
    " LEFT JOIN sales_documents s ON a.entity='sales_documents' AND s.id=a.entity_id"
    " LEFT JOIN payments y ON a.entity='payments' AND y.id=a.entity_id"
    " LEFT JOIN purchase_orders o ON a.entity='purchase_orders' AND o.id=a.entity_id"
    " LEFT JOIN supplier_invoices g ON a.entity='supplier_invoices' AND g.id=a.entity_id"
    " LEFT JOIN work_orders w ON a.entity='work_orders' AND w.id=a.entity_id"
    " LEFT JOIN sales_document_lines l ON l.id=w.sales_line_id"
    " LEFT JOIN furniture_items f ON f.id=l.furniture_id"
    " LEFT JOIN stock_lots t ON a.entity='stock_lots' AND t.id=a.entity_id"
    " LEFT JOIN products p ON p.id=IF(a.entity='products', a.entity_id, t.product_id)"
    " LEFT JOIN customers c ON c.id=COALESCE(s.customer_id, y.customer_id)"
    " LEFT JOIN suppliers v ON v.id=COALESCE(y.supplier_id, o.supplier_id, g.supplier_id)")


class AuditRepository(Repository):
    def log(self, user_id: int | None, action: str, entity: str | None = None,
            entity_id: int | None = None, detail: str | None = None, changes: dict | None = None) -> None:
        """`changes`: campo -> [valor anterior, valor nuevo] (ver domain/changes.py).
        Sin cambios no se nombra la columna: así se puede iniciar sesión en una base
        todavía sin actualizar para poder actualizarla."""
        extra = {"changes": json.dumps(changes, ensure_ascii=False)} if changes else {}
        self._insert("audit_log", user_id=user_id, action=action, entity=entity, entity_id=entity_id,
                     detail=detail, **extra)

    def events(self, day: date, actions: list[str], limit: int) -> list[Event]:
        """Lo que ha pasado en un día, lo último primero. Lo anulado después no sale como cobro, pago ni gasto."""
        if not actions:
            return []
        rows = self._all(f"{_EVENTS} WHERE a.created_at>=%s AND a.created_at<%s"
                         f" AND a.action IN ({', '.join(['%s'] * len(actions))})"
                         " AND COALESCE(y.voided,g.voided,0)=0 ORDER BY a.id DESC LIMIT %s",
                         (day, day + timedelta(days=1), *actions, int(limit)))
        return [Event(*r.values()) for r in rows]
