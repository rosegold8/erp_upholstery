"""Documentos adjuntos, guardados dentro de la base para que entren en las copias."""
from __future__ import annotations

from ..domain.attachments import Attachment
from .base import Repository

_COLS = "id, entity, entity_id, filename, mime, size, created_at, label"


class AttachmentsRepository(Repository):
    def add(self, a: Attachment, user_id: int) -> int:
        return self._insert("attachments", entity=a.entity, entity_id=a.entity_id, filename=a.filename, mime=a.mime,
                            size=len(a.data), data=a.data, created_by=user_id, label=a.label)

    def list(self, entity: str, entity_id: int) -> list[Attachment]:
        """Sin el contenido, que puede pesar varios MB."""
        return [Attachment(**r) for r in self._all(
            f"SELECT {_COLS} FROM attachments WHERE entity=%s AND entity_id=%s ORDER BY id", (entity, entity_id))]

    def get(self, attachment_id: int) -> Attachment | None:
        row = self._one(f"SELECT {_COLS}, data FROM attachments WHERE id=%s", (attachment_id,))
        return Attachment(**row) if row else None

    def delete(self, attachment_id: int) -> None:
        self._run("DELETE FROM attachments WHERE id=%s", (attachment_id,))
