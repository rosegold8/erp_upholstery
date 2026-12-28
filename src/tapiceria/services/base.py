"""Lo común a los servicios: abrir una transacción solo si la persona tiene permiso y leer «o explicar por qué no»."""
from __future__ import annotations

from datetime import date
from typing import Callable, TypeVar

from ..core import permissions
from ..core.errors import NotFoundError
from ..core.models import User
from ..domain.company import FIELDS, Company

T = TypeVar("T")


def found(entity: T | None, message: str) -> T:
    if entity is None:
        raise NotFoundError(message)
    return entity


def get_company(uow) -> Company:
    """Datos de la empresa, dentro de la transacción de quien llama."""
    return Company(**{f: uow.settings.get(f"company_{f}", "") or "" for f in FIELDS}, logo=uow.company.logo())


class Service:
    REPORT_PERMISSION = ""                     # quién puede leer los datos de empresa que encabezan sus documentos

    def __init__(self, uow_factory: Callable, today: Callable[[], date] = date.today):
        self._uow = uow_factory
        self._today = today

    def _tx(self, actor: User, *required: str):
        """`with self._tx(actor, "modulo.accion") as uow:` — una transacción por caso de uso."""
        for permission in required:
            permissions.require(actor.role, permission)
        return self._uow()

    def company_info(self, actor: User) -> dict:
        with self._tx(actor, self.REPORT_PERMISSION) as uow:
            return get_company(uow).as_header()
