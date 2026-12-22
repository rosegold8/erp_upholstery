"""Casos de uso de clientes y proveedores (alta, edición, búsqueda y baja lógica)."""
from __future__ import annotations

from dataclasses import replace
from typing import Callable

from ..core import permissions
from ..core.errors import ConflictError, NotFoundError, ValidationError
from ..core.models import User
from ..domain import validators as v
from ..domain.changes import diff
from ..domain.party import Party

_AUDITED = ("name", "tax_id", "email", "phone", "address", "city", "postal_code", "province",
            "payment_terms_days", "notes")
_KINDS = {
    "customer": ("customers", "clientes", "cliente"),
    "supplier": ("suppliers", "proveedores", "proveedor"),
}


class PartiesService:
    def __init__(self, uow_factory: Callable, kind: str):
        self._uow = uow_factory
        self._attr, self._perm, self._label = _KINDS[kind]

    def _repo(self, uow):
        return getattr(uow, self._attr)

    # ---------- consultas ----------
    def search(self, actor: User, text: str = "", include_inactive: bool = False) -> list[Party]:
        permissions.require(actor.role, f"{self._perm}.ver")
        with self._uow() as uow:
            return self._repo(uow).search(text, include_inactive)

    def get(self, actor: User, party_id: int) -> Party:
        permissions.require(actor.role, f"{self._perm}.ver")
        with self._uow() as uow:
            return self._must_get(uow, party_id)

    # ---------- altas y cambios ----------
    def create(self, actor: User, data: Party) -> int:
        permissions.require(actor.role, f"{self._perm}.editar")
        party = self._clean(data)
        with self._uow() as uow:
            repo = self._repo(uow)
            self._check_unique(repo, party)
            if not party.code:
                party.code = repo.next_code()
            elif repo.find_by_code(party.code):
                raise ConflictError(f"Ya existe un {self._label} con el código «{party.code}».")
            pid = repo.create(party)
            uow.audit.log(actor.id, f"{self._label}_alta", self._attr, pid, party.name)
        return pid

    def update(self, actor: User, data: Party) -> None:
        permissions.require(actor.role, f"{self._perm}.editar")
        if data.id is None:
            raise ValidationError("Falta el identificador del registro.")
        party = self._clean(data)
        with self._uow() as uow:
            repo = self._repo(uow)
            current = self._must_get(uow, party.id, for_update=True)
            party.code = current.code  # el código no se modifica
            self._check_unique(repo, party)
            repo.update(party)
            uow.audit.log(actor.id, f"{self._label}_edicion", self._attr, party.id, party.name,
                          changes=diff(current, party, _AUDITED))

    def set_active(self, actor: User, party_id: int, active: bool) -> None:
        """Baja lógica (active=False) o reactivación. Nunca se borra el registro."""
        permissions.require(actor.role, f"{self._perm}.editar")
        with self._uow() as uow:
            self._must_get(uow, party_id, for_update=True)
            self._repo(uow).set_active(party_id, active)
            uow.audit.log(actor.id, f"{self._label}_{'alta_logica' if active else 'baja'}",
                          self._attr, party_id)

    # ---------- utilidades ----------
    def _must_get(self, uow, party_id: int, for_update: bool = False) -> Party:
        party = self._repo(uow).get(party_id, for_update)
        if party is None:
            raise NotFoundError(f"El {self._label} no existe.")
        return party

    def _check_unique(self, repo, party: Party) -> None:
        if party.tax_id:
            other = repo.find_by_tax_id(party.tax_id)
            if other and other.id != party.id:
                raise ConflictError(
                    f"El NIF/CIF {party.tax_id} ya pertenece a «{other.name}».")

    def _clean(self, data: Party) -> Party:
        name = (data.name or "").strip()
        if not name:
            raise ValidationError("El nombre o razón social es obligatorio.")
        if len(name) > 150:
            raise ValidationError("El nombre no puede superar los 150 caracteres.")
        days = data.payment_terms_days
        if not isinstance(days, int) or not 0 <= days <= 365:
            raise ValidationError("El plazo de pago debe estar entre 0 y 365 días.")

        def text(value, limit, label):
            s = (value or "").strip() or None
            if s and len(s) > limit:
                raise ValidationError(f"{label} no puede superar los {limit} caracteres.")
            return s

        return replace(
            data,
            name=name,
            code=(data.code or "").strip().upper(),
            tax_id=v.validate_tax_id(data.tax_id),
            email=v.validate_email(data.email),
            phone=v.validate_phone(data.phone),
            postal_code=v.validate_postal_code(data.postal_code),
            address=text(data.address, 200, "La dirección"),
            city=text(data.city, 80, "La población"),
            province=text(data.province, 60, "La provincia"),
            notes=(data.notes or "").strip() or None,
        )
