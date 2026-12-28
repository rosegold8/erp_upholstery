"""Adjuntar PDF y fotos. Lo usan otros servicios, que comprueban antes sus permisos."""
from __future__ import annotations

import io

from ..core.errors import NotFoundError, ValidationError
from ..domain.attachments import (
    MAX_BYTES,
    MAX_IMAGE_INPUT,
    Attachment,
    detect_mime,
    safe_filename,
)

IMAGE_MAX_PX = 1600


def prepare(filename: str, data: bytes) -> tuple[str, str, bytes]:
    """(nombre, tipo, contenido) listo para guardar. Las fotos se enderezan y se reducen."""
    mime = detect_mime(data)
    if mime != "application/pdf":
        if len(data) > MAX_IMAGE_INPUT:
            raise ValidationError("La imagen es demasiado grande. Haga la foto con menos resolución.")
        from PIL import Image, ImageOps
        try:
            img = ImageOps.exif_transpose(Image.open(io.BytesIO(data), formats=("PNG", "JPEG")))
            img.thumbnail((IMAGE_MAX_PX, IMAGE_MAX_PX))
            out = io.BytesIO()
            img.convert("RGB").save(out, "JPEG", quality=85)
        except (OSError, ValueError, SyntaxError, Image.DecompressionBombError):
            raise ValidationError("La imagen está dañada o no se puede leer.") from None
        data, mime = out.getvalue(), "image/jpeg"
    if len(data) > MAX_BYTES:
        raise ValidationError("El PDF no puede superar los 5 MB. Redúzcalo o divídalo en dos.")
    return safe_filename(filename, mime), mime, data


def attach(uow, user_id: int, entity: str, entity_id: int, prepared: tuple[str, str, bytes],
           label: str = "") -> int:
    """`prepared`: el resultado de `prepare`, hecho antes de abrir la transacción para no alargar los bloqueos."""
    name, mime, content = prepared
    new_id = uow.attachments.add(Attachment(entity, entity_id, name, mime, content, label=label), user_id)
    uow.audit.log(user_id, "adjunto_alta", entity, entity_id, name)
    return new_id


def must_get(uow, entity: str, attachment_id: int) -> Attachment:
    a = uow.attachments.get(attachment_id)
    if a is None or a.entity != entity:
        raise NotFoundError("El documento adjunto ya no existe.")
    return a
