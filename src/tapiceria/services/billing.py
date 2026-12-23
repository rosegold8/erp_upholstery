"""Datos fijos y registro de cada factura. `freeze_parties` y `append_billing_record` se ejecutan
dentro de la transacción que asigna el número."""
from __future__ import annotations

from datetime import datetime
from typing import Callable

from ..core import permissions
from ..core.errors import ConflictError
from ..core.models import User
from ..domain.billing import BillingRecord, chain_problems, compute_hash, timestamp
from ..domain.company import FIELDS, Company
from ..domain.party import Party
from ..domain.sales import SalesDocument, missing_data
from .company import get_company


def party_data(p: Party) -> Company:
    """Datos fiscales de la ficha de un cliente. Lo que solo tiene la empresa queda vacío."""
    return Company(**{f: getattr(p, f, "") or "" for f in FIELDS})


def require_issuer(uow) -> Company:
    issuer = get_company(uow)
    missing = missing_data(issuer)
    if missing:
        raise ConflictError(f"Faltan datos de su empresa: {', '.join(missing)}. Una persona "
                            "administradora debe completarlos en «Datos de la empresa» antes de "
                            "emitir facturas.")
    return issuer


def freeze_parties(uow, document_id: int, issuer: Company, customer: Company) -> None:
    uow.billing.add_party(document_id, "emisor", issuer)
    uow.billing.add_party(document_id, "cliente", customer)


def append_billing_record(uow, doc: SalesDocument, issuer: Company, kind: str,
                          now: datetime) -> str:
    """Añade el registro y devuelve su huella. Bloquea la cadena: debe ser lo último de la transacción."""
    sign = -1 if doc.doc_type == "rectificativa" else 1
    _, prev = uow.billing.chain(for_update=True)
    rec = BillingRecord(doc.id, kind, issuer.tax_id, doc.full_number, doc.issue_date, doc.fiscal_type,
                        sign * doc.vat_total, sign * doc.total, prev, timestamp(now))
    rec.hash = compute_hash(rec)
    uow.billing.append(rec)
    return rec.hash


class BillingService:
    def __init__(self, uow_factory: Callable):
        self._uow = uow_factory

    def verify(self, actor: User) -> tuple[int, list[str]]:
        """(registros comprobados, problemas encontrados)."""
        permissions.require(actor.role, "ventas.ver")
        with self._uow() as uow:
            count, last = uow.billing.chain(for_update=True)      # que nadie emita mientras tanto
            records = uow.billing.records()
            problems = chain_problems(records, count, last)
            problems += [f"{n}: la factura no coincide con su registro."
                         for n in uow.billing.mismatched_documents()]
            return len(records), problems
