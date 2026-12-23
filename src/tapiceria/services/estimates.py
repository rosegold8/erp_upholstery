"""Presupuestos de tapicería: cálculo de cada trabajo, tipos de pieza y valores propuestos.

El cálculo se guarda junto con el documento, en la transacción de `SalesService.save_draft`. Un cálculo
guardado no se modifica: si cambia, se guarda otro y se borra el anterior cuando nadie más lo usa.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from decimal import Decimal
from typing import Callable

from ..core import permissions
from ..core.errors import ConflictError, NotFoundError, ValidationError
from ..core.models import User
from ..domain.changes import diff
from ..domain.estimates import Estimate, PieceType, clean_estimate, clean_margin, clean_piece_type, whole
from ..domain.sales import DocLine

MARGIN, FOLLOWUP = "estimate_margin_pct", "quote_followup_days"


@dataclass(frozen=True)
class EstimateDefaults:
    margin_pct: Decimal
    followup_days: int


def get_defaults(uow) -> EstimateDefaults:
    return EstimateDefaults(clean_margin(uow.settings.get(MARGIN, "40")),
                            whole(uow.settings.get(FOLLOWUP, "15"), "Días sin respuesta"))


def line_from_estimate(e: Estimate, vat_rate: Decimal) -> DocLine:
    """Línea del documento. El cliente ve la descripción y el precio, nunca el coste ni el margen."""
    e = clean_estimate(e)
    return DocLine(e.description, Decimal(e.quantity), e.unit_price, vat_rate=vat_rate, estimate=e)


def price_estimates(lines: list[DocLine]) -> list[DocLine]:
    """Vuelve a calcular las líneas que traen un cálculo nuevo: el precio no se acepta de fuera."""
    return [replace(line_from_estimate(ln.estimate, ln.vat_rate), furniture_id=ln.furniture_id) if ln.estimate else ln
            for ln in lines]


def store_estimates(uow, lines: list[DocLine], current: list[DocLine]) -> list[DocLine]:
    """Guarda los cálculos nuevos. Los que no han cambiado conservan la línea que ya tenían."""
    known = {ln.estimate_id: ln for ln in current if ln.estimate_id}
    out = []
    for ln in lines:
        if ln.estimate:
            for c in ln.estimate.components:
                if c.product_id is not None and uow.products.get(c.product_id) is None:
                    raise ValidationError(f"El producto de «{c.description}» ya no existe. Elija otro.")
            out.append(replace(ln, estimate_id=uow.estimates.insert(ln.estimate), estimate=None))
        elif ln.estimate_id:
            if ln.estimate_id not in known:
                raise ValidationError(f"El cálculo de «{ln.description}» no es de este documento. Vuelva a abrirlo.")
            out.append(replace(known[ln.estimate_id], vat_rate=ln.vat_rate, line_no=ln.line_no,
                               furniture_id=ln.furniture_id))
        else:
            out.append(ln)
    return out


def estimate_ids(lines: list[DocLine]) -> set[int]:
    return {ln.estimate_id for ln in lines if ln.estimate_id}


class EstimatesService:
    def __init__(self, uow_factory: Callable):
        self._uow = uow_factory

    def get(self, actor: User, estimate_id: int) -> Estimate:
        permissions.require(actor.role, "presupuestos.ver_margen")
        with self._uow() as uow:
            e = uow.estimates.get(estimate_id)
        if e is None:
            raise NotFoundError("El cálculo ya no existe. Cierre el documento y vuelva a abrirlo.")
        return e

    def defaults(self, actor: User) -> EstimateDefaults:
        permissions.require(actor.role, "ventas.ver")
        with self._uow() as uow:
            return get_defaults(uow)

    def set_defaults(self, actor: User, d: EstimateDefaults) -> None:
        permissions.require(actor.role, "empresa.editar")
        new = EstimateDefaults(clean_margin(d.margin_pct), whole(d.followup_days, "Días sin respuesta"))
        with self._uow() as uow:
            old = get_defaults(uow)
            changes = diff(old, new, ("margin_pct", "followup_days"))
            if changes:
                uow.settings.set(MARGIN, str(new.margin_pct))
                uow.settings.set(FOLLOWUP, str(new.followup_days))
                uow.audit.log(actor.id, "presupuestos_ajustes", "settings", None, None, changes=changes)

    def piece_types(self, actor: User, include_inactive: bool = False) -> list[PieceType]:
        permissions.require(actor.role, "presupuestos.ver_margen")
        with self._uow() as uow:
            return uow.estimates.types(include_inactive)

    def save_piece_type(self, actor: User, data: PieceType) -> int:
        """Cambiar el precio no toca los presupuestos ya hechos: cada uno guarda el suyo."""
        permissions.require(actor.role, "empresa.editar")
        p = clean_piece_type(data)
        with self._uow() as uow:
            types = {t.id: t for t in uow.estimates.types(include_inactive=True)}
            if any(t.name.casefold() == p.name.casefold() and t.id != p.id for t in types.values()):
                raise ConflictError(f"Ya existe el tipo de pieza «{p.name}». Edítelo o reactívelo.")
            if p.id is None:
                pid = uow.estimates.insert_type(p)
                uow.audit.log(actor.id, "tipo_pieza_alta", "piece_types", pid, f"{p.name}: {p.labour_price}")
                return pid
            if p.id not in types:
                raise NotFoundError("El tipo de pieza no existe.")
            uow.estimates.update_type(p)
            uow.audit.log(actor.id, "tipo_pieza_edicion", "piece_types", p.id, p.name,
                          changes=diff(types[p.id], p, ("name", "labour_price", "active")))
            return p.id
