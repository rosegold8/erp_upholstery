"""Documentos adjuntos (Python puro)."""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime

from ..core.errors import ValidationError

# Al restaurar una copia cada fichero viaja en una sola orden y ocupa el doble. MariaDB admite
# 16 MB por orden de fábrica: con 5 MB hay margen de sobra.
MAX_BYTES = 5 * 1024 * 1024
MAX_IMAGE_INPUT = 40 * 1024 * 1024         # las fotos se reducen antes de guardarlas
EXTENSIONS = {"application/pdf": ".pdf", "image/jpeg": ".jpg", "image/png": ".png"}


@dataclass
class Attachment:
    entity: str
    entity_id: int
    filename: str
    mime: str
    data: bytes = b""
    size: int = 0
    id: int | None = None
    created_at: datetime | None = None
    label: str = ""                       # en las fotos de un mueble, si es de antes o de después


def detect_mime(data: bytes) -> str:
    """Tipo según el contenido: la extensión puede engañar."""
    if data.startswith(b"%PDF-"):
        return "application/pdf"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    raise ValidationError("Solo se pueden adjuntar archivos PDF, JPG o PNG.")


def safe_filename(name: str, mime: str) -> str:
    """Nombre sin rutas ni caracteres problemáticos y con la extensión de su contenido real."""
    stem = re.split(r"[\\/]", name or "")[-1].rsplit(".", 1)[0]
    stem = re.sub(r'[<>:"|?*\x00-\x1f]', "_", stem).strip(" .")[:120] or "documento"
    return stem + EXTENSIONS[mime]
