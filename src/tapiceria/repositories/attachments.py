"""Documentos adjuntos, guardados dentro de la base para que entren en las copias."""
from __future__ import annotations

from ..domain.attachments import Attachment

_COLS = "id, entity, entity_id, filename, mime, size, created_at, label"


class AttachmentsRepository:
    def __init__(self, conn):
        self._conn = conn

    def add(self, a: Attachment, user_id: int) -> int:
        with self._conn.cursor() as cur:
            cur.execute("INSERT INTO attachments (entity, entity_id, filename, mime, size, data, created_by, label)"
                        " VALUES (%s,%s,%s,%s,%s,%s,%s,%s)",
                        (a.entity, a.entity_id, a.filename, a.mime, len(a.data), a.data, user_id, a.label))
            return cur.lastrowid

    def list(self, entity: str, entity_id: int) -> list[Attachment]:
        """Sin el contenido, que puede pesar varios MB."""
        with self._conn.cursor() as cur:
            cur.execute(f"SELECT {_COLS} FROM attachments WHERE entity=%s AND entity_id=%s ORDER BY id",
                        (entity, entity_id))
            return [Attachment(**r) for r in cur.fetchall()]

    def get(self, attachment_id: int) -> Attachment | None:
        with self._conn.cursor() as cur:
            cur.execute(f"SELECT {_COLS}, data FROM attachments WHERE id=%s", (attachment_id,))
            row = cur.fetchone()
            return Attachment(**row) if row else None

    def delete(self, attachment_id: int) -> None:
        with self._conn.cursor() as cur:
            cur.execute("DELETE FROM attachments WHERE id=%s", (attachment_id,))
