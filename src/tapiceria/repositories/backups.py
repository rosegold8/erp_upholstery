"""Registro de copias de seguridad en la base de datos."""
from __future__ import annotations

from .base import Repository


class BackupsRepository(Repository):
    def add(self, file_path: str, kind: str, ok: bool) -> None:
        self._insert("backups_log", file_path=file_path[:255], kind=kind, ok=int(ok))
