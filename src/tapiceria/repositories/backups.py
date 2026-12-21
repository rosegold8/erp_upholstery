"""Registro de copias de seguridad en la base de datos."""
from __future__ import annotations


class BackupsRepository:
    def __init__(self, conn):
        self._conn = conn

    def add(self, file_path: str, kind: str, ok: bool) -> None:
        with self._conn.cursor() as cur:
            cur.execute("INSERT INTO backups_log (file_path, kind, ok) VALUES (%s,%s,%s)",
                        (file_path[:255], kind, int(ok)))

    def recent(self, limit: int = 50) -> list[dict]:
        with self._conn.cursor() as cur:
            cur.execute("SELECT file_path, kind, ok, created_at FROM backups_log"
                        " ORDER BY id DESC LIMIT %s", (int(limit),))
            return list(cur.fetchall())
