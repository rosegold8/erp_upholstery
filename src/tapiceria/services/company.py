"""Datos fiscales de la empresa y logotipo, que aparecen en los documentos."""
from __future__ import annotations

import io
from dataclasses import replace

from ..core import permissions
from ..core.errors import ValidationError
from ..core.models import User
from ..domain.changes import diff
from ..domain.company import FIELDS, Company, clean_company
from .base import Service, get_company

LOGO_MAX_PX = 800
LOGO_MAX_BYTES = 10 * 1024 * 1024


def normalize_logo(raw: bytes) -> bytes:
    """Convierte la imagen a PNG de tamaño razonable. Rechaza lo que no sea una imagen."""
    from PIL import Image  # solo la necesita esta función
    if len(raw) > LOGO_MAX_BYTES:
        raise ValidationError("El logotipo no puede superar los 10 MB.")
    try:
        img = Image.open(io.BytesIO(raw), formats=("PNG", "JPEG"))
        img = img.convert("RGBA")
        img.thumbnail((LOGO_MAX_PX, LOGO_MAX_PX))
        out = io.BytesIO()
        img.save(out, "PNG")
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError):
        raise ValidationError("El logotipo debe ser una imagen PNG o JPG válida.") from None
    return out.getvalue()


class CompanyService(Service):
    def get(self, actor: User) -> Company:
        with self._tx(actor, "empresa.editar") as uow:
            return get_company(uow)

    def save(self, actor: User, data: Company) -> Company:
        """Guarda los datos. `data.logo` es la imagen que debe quedar (None = sin logotipo)."""
        permissions.require(actor.role, "empresa.editar")
        clean = clean_company(data)
        with self._uow() as uow:
            current = get_company(uow)
            if clean.logo is not None and clean.logo != current.logo:
                clean = replace(clean, logo=normalize_logo(clean.logo))
            changes = diff(current, clean, FIELDS)
            for f in changes:
                uow.settings.set(f"company_{f}", getattr(clean, f))
            if clean.logo != current.logo:
                uow.company.set_logo(clean.logo)
                changes["logo"] = ["sí" if current.logo else "no", "sí" if clean.logo else "no"]
            if changes:
                uow.audit.log(actor.id, "empresa_edicion", "settings", None, clean.name,
                              changes=changes)
        return clean
