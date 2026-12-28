"""Registro de auditoría."""
from __future__ import annotations

import json

from .base import Repository


class AuditRepository(Repository):
    def log(self, user_id: int | None, action: str, entity: str | None = None,
            entity_id: int | None = None, detail: str | None = None, changes: dict | None = None) -> None:
        """`changes`: campo -> [valor anterior, valor nuevo] (ver domain/changes.py).
        Sin cambios no se nombra la columna: así se puede iniciar sesión en una base
        todavía sin actualizar para poder actualizarla."""
        extra = {"changes": json.dumps(changes, ensure_ascii=False)} if changes else {}
        self._insert("audit_log", user_id=user_id, action=action, entity=entity, entity_id=entity_id,
                     detail=detail, **extra)
