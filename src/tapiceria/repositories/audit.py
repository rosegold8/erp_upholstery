"""Registro de auditoría."""
from __future__ import annotations

import json


class AuditRepository:
    def __init__(self, conn):
        self._conn = conn

    def log(self, user_id: int | None, action: str, entity: str | None = None,
            entity_id: int | None = None, detail: str | None = None,
            changes: dict | None = None) -> None:
        """`changes`: campo -> [valor anterior, valor nuevo] (ver domain/changes.py).
        Sin cambios no se nombra la columna: así se puede iniciar sesión en una base
        todavía sin actualizar para poder actualizarla."""
        cols, values = "user_id, action, entity, entity_id, detail", [user_id, action, entity,
                                                                      entity_id, detail]
        if changes:
            cols += ", changes"
            values.append(json.dumps(changes, ensure_ascii=False))
        with self._conn.cursor() as cur:
            cur.execute(
                f"INSERT INTO audit_log ({cols}) VALUES ({', '.join(['%s'] * len(values))})",
                values,
            )
