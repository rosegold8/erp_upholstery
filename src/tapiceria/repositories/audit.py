"""Registro de auditoría."""
from __future__ import annotations


class AuditRepository:
    def __init__(self, conn):
        self._conn = conn

    def log(self, user_id: int | None, action: str, entity: str | None = None,
            entity_id: int | None = None, detail: str | None = None) -> None:
        with self._conn.cursor() as cur:
            cur.execute(
                "INSERT INTO audit_log (user_id, action, entity, entity_id, detail)"
                " VALUES (%s,%s,%s,%s,%s)",
                (user_id, action, entity, entity_id, detail),
            )
