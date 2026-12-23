"""Muebles de los clientes: ficha, trabajos anteriores y fotos de antes y después."""
from __future__ import annotations

from dataclasses import replace
from typing import Callable

from ..core import permissions
from ..core.errors import ConflictError, NotFoundError, ValidationError
from ..core.models import User
from ..domain.attachments import Attachment, detect_mime
from ..domain.changes import diff
from ..domain.furniture import STAGES, Furniture, Job, clean_furniture
from . import attachments

ENTITY = "furniture"


def check_lines(uow, customer_id: int, lines) -> None:
    """Los muebles de un documento deben ser de su cliente."""
    for furniture_id in sorted({ln.furniture_id for ln in lines if ln.furniture_id}):
        f = uow.furniture.get(furniture_id)
        if f is None:
            raise ValidationError("Uno de los muebles ya no existe. Elija otro en la línea.")
        if f.customer_id != customer_id:
            raise ConflictError(f"«{f.name}» es de {f.customer_name}, no del cliente de este documento. Cambie el "
                                "cliente o quite el mueble de la línea.")


class FurnitureService:
    def __init__(self, uow_factory: Callable):
        self._uow = uow_factory

    # ---------- ficha ----------
    def search(self, actor: User, text: str = "", customer_id: int | None = None,
               include_inactive: bool = False) -> list[Furniture]:
        permissions.require(actor.role, "trabajos.ver")
        with self._uow() as uow:
            return uow.furniture.search(text, customer_id, include_inactive)

    def get(self, actor: User, item_id: int) -> tuple[Furniture, list[Job]]:
        """Ficha y trabajos, del más reciente al más antiguo."""
        permissions.require(actor.role, "trabajos.ver")
        with self._uow() as uow:
            return self._must_get(uow, item_id), uow.furniture.jobs(item_id)

    def save(self, actor: User, data: Furniture) -> int:
        permissions.require(actor.role, "trabajos.editar")
        f = clean_furniture(data)
        with self._uow() as uow:
            customer = uow.customers.get(f.customer_id)
            if customer is None:
                raise ValidationError("El cliente seleccionado no existe.")
            if f.id is None:
                if not customer.active:
                    raise ConflictError(f"El cliente «{customer.name}» está dado de baja.")
                new_id = uow.furniture.insert(f)
                uow.audit.log(actor.id, "mueble_alta", "furniture_items", new_id, f.name)
                return new_id
            uow.furniture.lock(f.id)
            current = self._must_get(uow, f.id)
            if current.customer_id != f.customer_id and uow.furniture.jobs(f.id):
                raise ConflictError("Este mueble ya tiene trabajos de su cliente. Si ha cambiado de dueño, cree una "
                                    "ficha nueva para el cliente nuevo.")
            uow.furniture.update(f)
            uow.audit.log(actor.id, "mueble_edicion", "furniture_items", f.id, f.name,
                          changes=diff(current, f, ("customer_id", "name", "notes", "active")))
            return f.id

    def set_active(self, actor: User, item_id: int, active: bool) -> None:
        permissions.require(actor.role, "trabajos.editar")
        with self._uow() as uow:
            uow.furniture.lock(item_id)
            f = self._must_get(uow, item_id)
            uow.furniture.update(replace(f, active=active))
            uow.audit.log(actor.id, "mueble_reactivar" if active else "mueble_baja", "furniture_items", item_id, f.name)

    # ---------- fotos ----------
    def photos(self, actor: User, item_id: int) -> list[Attachment]:
        """Con su contenido, por orden de llegada."""
        permissions.require(actor.role, "trabajos.ver")
        with self._uow() as uow:
            self._must_get(uow, item_id)
            return [uow.attachments.get(a.id) for a in uow.attachments.list(ENTITY, item_id)]

    def add_photo(self, actor: User, item_id: int, stage: str, filename: str, data: bytes) -> int:
        permissions.require(actor.role, "trabajos.editar")
        if stage not in STAGES:
            raise ValidationError("Indique si la foto es de antes o de después.")
        if detect_mime(data) == "application/pdf":
            raise ValidationError("Aquí solo se guardan fotos, en JPG o PNG.")
        with self._uow() as uow:
            self._must_get(uow, item_id)
            return attachments.attach(uow, actor.id, ENTITY, item_id, filename, data, stage)

    def delete_photo(self, actor: User, photo_id: int) -> None:
        permissions.require(actor.role, "trabajos.editar")
        with self._uow() as uow:
            a = attachments.must_get(uow, ENTITY, photo_id)
            uow.attachments.delete(photo_id)
            uow.audit.log(actor.id, "adjunto_baja", ENTITY, a.entity_id, a.filename)

    @staticmethod
    def _must_get(uow, item_id: int) -> Furniture:
        f = uow.furniture.get(item_id)
        if f is None:
            raise NotFoundError("El mueble no existe. Actualice la lista.")
        return f
