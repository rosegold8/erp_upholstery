"""Ventas y facturación: presupuestos, pedidos, facturas y rectificativas.

Flujo:  presupuesto → pedido → factura   (cada paso copia las líneas al nuevo borrador)
- Los documentos nacen en `borrador` (sin número, editables, eliminables).
- Al emitir se asigna el número correlativo de su serie, en la MISMA transacción que
  el resto de efectos (stock, estado del pedido…). Si algo falla, todo se deshace y el
  contador no avanza: no hay huecos en la numeración.
- Una factura emitida es inmutable. Se corrige con una factura rectificativa (serie R)
  que la anula íntegramente y devuelve el stock.
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import replace
from datetime import date
from decimal import Decimal
from typing import Callable

from ..core import permissions
from ..core.errors import ConflictError, NotFoundError, ValidationError
from ..core.models import User
from ..domain.changes import diff
from ..domain.sales import (FISCAL_TYPES, LABELS, SERIES, SIMPLIFIED_INVOICE_LIMIT, DocLine,
                            SalesDocument, clean_document, format_number)
from ..repositories.sales import add_days
from .company import get_company
from .inventory import apply_movement


class SalesService:
    def __init__(self, uow_factory: Callable, today: Callable[[], date] = date.today):
        self._uow = uow_factory
        self._today = today

    # ---------- consultas ----------
    def search(self, actor: User, doc_type: str | None = None, status: str | None = None,
               customer_id: int | None = None, text: str = "", date_from: date | None = None,
               date_to: date | None = None) -> list[SalesDocument]:
        permissions.require(actor.role, "ventas.ver")
        with self._uow() as uow:
            return uow.sales.search(doc_type, status, customer_id, text, date_from, date_to)

    def get(self, actor: User, doc_id: int) -> SalesDocument:
        permissions.require(actor.role, "ventas.ver")
        with self._uow() as uow:
            doc = self._must_get(uow, doc_id)
            cust = uow.customers.get(doc.customer_id)
            doc.customer_name = cust.name if cust else None
            doc.customer_tax_id = cust.tax_id if cust else None
            return doc

    def company_info(self, actor: User) -> dict:
        permissions.require(actor.role, "ventas.ver")
        with self._uow() as uow:
            return get_company(uow).as_header()

    # ---------- borradores ----------
    def save_draft(self, actor: User, doc: SalesDocument) -> int:
        """Crea o actualiza un borrador (presupuesto, pedido o factura)."""
        permissions.require(actor.role, "ventas.editar")
        if doc.doc_type == "rectificativa":
            raise ConflictError("Las rectificativas se generan desde la factura original.")
        clean = clean_document(doc)
        with self._uow() as uow:
            self._check_customer(uow, clean.customer_id)
            if clean.id is None:
                clean = replace(clean, status="borrador", created_by=actor.id, series=None,
                                year=None, number=None, full_number=None)
                new_id = uow.sales.insert(clean)
                uow.audit.log(actor.id, "venta_borrador_alta", "sales_documents", new_id,
                              clean.doc_type)
                return new_id
            current = self._lock(uow, clean.id)
            if current.status != "borrador":
                raise ConflictError("Solo se pueden modificar documentos en borrador.")
            if current.doc_type != clean.doc_type:
                raise ValidationError("No se puede cambiar el tipo de un documento.")
            uow.sales.replace_draft(clean)
            uow.audit.log(actor.id, "venta_borrador_edicion", "sales_documents", clean.id,
                          clean.doc_type,
                          changes=diff(current, clean, ("customer_id", "subtotal", "vat_total",
                                                        "total", "notes")))
            return clean.id

    def delete_draft(self, actor: User, doc_id: int) -> None:
        """Un borrador nunca tuvo número, así que puede eliminarse sin dejar huecos."""
        permissions.require(actor.role, "ventas.editar")
        with self._uow() as uow:
            doc = self._lock(uow, doc_id)
            if doc.status != "borrador":
                raise ConflictError("Solo se pueden eliminar borradores.")
            uow.sales.delete_draft(doc_id)
            uow.audit.log(actor.id, "venta_borrador_baja", "sales_documents", doc_id, doc.doc_type)

    # ---------- emisión ----------
    def issue(self, actor: User, doc_id: int, issue_date: date | None = None) -> SalesDocument:
        permissions.require(actor.role, "ventas.editar")
        with self._uow() as uow:
            doc = self._lock(uow, doc_id)
            if doc.status != "borrador":
                raise ConflictError("Solo se pueden emitir documentos en borrador.")
            if doc.doc_type == "rectificativa":
                raise ConflictError("Las rectificativas se generan desde la factura original.")
            if not doc.lines:
                raise ValidationError("El documento no tiene líneas.")
            customer = self._check_customer(uow, doc.customer_id)
            if (doc.doc_type == "factura" and doc.total > SIMPLIFIED_INVOICE_LIMIT
                    and not customer.tax_id):
                raise ConflictError(
                    f"Las facturas de más de {SIMPLIFIED_INVOICE_LIMIT} € exigen el NIF/CIF del "
                    f"cliente. Complete los datos de «{customer.name}».")
            when = issue_date or self._today()
            if when > self._today():
                raise ValidationError("La fecha de emisión no puede ser futura.")
            full = self._assign_number(uow, doc, when,
                                       add_days(when, customer.payment_terms_days)
                                       if doc.doc_type == "factura" else None)
            if doc.doc_type == "factura":
                self._move_stock(uow, actor, doc.lines, "salida", doc.id, f"Factura {full}")
                if doc.parent_id:
                    parent = uow.sales.get(doc.parent_id, for_update=True)
                    if parent and parent.doc_type == "pedido" and parent.status == "emitido":
                        uow.sales.set_status(parent.id, "facturado")
            uow.audit.log(actor.id, "venta_emision", "sales_documents", doc.id,
                          f"{LABELS[doc.doc_type]} {full} total={doc.total}")
            return uow.sales.get(doc.id)

    # ---------- flujo entre documentos ----------
    def accept_quote(self, actor: User, doc_id: int) -> None:
        permissions.require(actor.role, "ventas.editar")
        with self._uow() as uow:
            doc = self._lock(uow, doc_id)
            if doc.doc_type != "presupuesto" or doc.status != "emitido":
                raise ConflictError("Solo se puede aceptar un presupuesto emitido.")
            uow.sales.set_status(doc_id, "aceptado")
            uow.audit.log(actor.id, "presupuesto_aceptado", "sales_documents", doc_id)

    def convert(self, actor: User, doc_id: int) -> int:
        """presupuesto → pedido (borrador)  |  pedido → factura (borrador)."""
        permissions.require(actor.role, "ventas.editar")
        with self._uow() as uow:
            doc = self._lock(uow, doc_id)
            if doc.doc_type == "presupuesto" and doc.status in ("emitido", "aceptado"):
                target = "pedido"
            elif doc.doc_type == "pedido" and doc.status == "emitido":
                target = "factura"
            else:
                raise ConflictError(
                    "Solo se puede convertir un presupuesto emitido/aceptado en pedido, "
                    "o un pedido emitido en factura.")
            if any(c.doc_type == target and c.status != "anulado"
                   for c in uow.sales.children(doc_id)):
                raise ConflictError(f"Este documento ya tiene un {target} asociado.")
            self._check_customer(uow, doc.customer_id)
            lines = [replace(ln, id=None) for ln in doc.lines]
            new = clean_document(SalesDocument(
                doc_type=target, customer_id=doc.customer_id, lines=lines, notes=doc.notes,
                parent_id=doc.id, created_by=actor.id))
            new_id = uow.sales.insert(new)
            if doc.doc_type == "presupuesto":
                uow.sales.set_status(doc_id, "aceptado")
            uow.audit.log(actor.id, "venta_conversion", "sales_documents", new_id,
                          f"{doc.doc_type}→{target} desde {doc.full_number}")
            return new_id

    def cancel(self, actor: User, doc_id: int) -> None:
        """Anula un presupuesto o pedido (las facturas se rectifican, no se anulan)."""
        permissions.require(actor.role, "ventas.editar")
        with self._uow() as uow:
            doc = self._lock(uow, doc_id)
            if doc.doc_type not in ("presupuesto", "pedido"):
                raise ConflictError("Una factura emitida solo puede corregirse con una rectificativa.")
            if doc.status not in ("borrador", "emitido", "aceptado"):
                raise ConflictError("El documento no se puede anular en su estado actual.")
            if any(c.status != "anulado" for c in uow.sales.children(doc_id)):
                raise ConflictError("Tiene documentos derivados: anúlelos o elimínelos primero.")
            uow.sales.set_status(doc_id, "anulado")
            uow.audit.log(actor.id, "venta_anulacion", "sales_documents", doc_id, doc.doc_type)

    def rectify(self, actor: User, invoice_id: int, reason: str) -> int:
        """Genera y emite la rectificativa que anula íntegramente una factura emitida."""
        permissions.require(actor.role, "ventas.rectificar")
        reason = (reason or "").strip()
        if not reason:
            raise ValidationError("Indique el motivo de la rectificación.")
        with self._uow() as uow:
            inv = self._lock(uow, invoice_id)
            if inv.doc_type != "factura" or inv.status != "emitido":
                raise ConflictError("Solo se puede rectificar una factura emitida.")
            if any(c.doc_type == "rectificativa" for c in uow.sales.children(invoice_id)):
                raise ConflictError("Esta factura ya ha sido rectificada.")
            when = self._today()
            series = SERIES["rectificativa"]
            number = uow.series.next_number(series, when.year)
            self._check_chronology(uow, series, when)
            lines = [replace(ln, id=None) for ln in inv.lines]
            rect = clean_document(SalesDocument(
                doc_type="rectificativa", customer_id=inv.customer_id, lines=lines,
                notes=f"Rectifica a la factura {inv.full_number}. Motivo: {reason}",
                parent_id=inv.id, created_by=actor.id))
            full = format_number(series, when.year, number)
            rect = replace(rect, status="emitido", series=series, year=when.year, number=number,
                           full_number=full, issue_date=when)
            rect_id = uow.sales.insert(rect)
            self._move_stock(uow, actor, rect.lines, "entrada", rect_id,
                             f"Rectificativa {full} de {inv.full_number}", allow_inactive=True)
            uow.sales.set_status(invoice_id, "anulado")
            uow.audit.log(actor.id, "factura_rectificada", "sales_documents", rect_id,
                          f"{full} anula {inv.full_number}: {reason}")
            return rect_id

    # ---------- utilidades internas ----------
    def _assign_number(self, uow, doc: SalesDocument, when: date, due: date | None) -> str:
        series = SERIES[doc.doc_type]
        number = uow.series.next_number(series, when.year)     # bloquea la serie
        if doc.doc_type in FISCAL_TYPES:
            self._check_chronology(uow, series, when)
        return uow.sales.set_issued(doc.id, "emitido", series, when.year, number, when, due)

    @staticmethod
    def _check_chronology(uow, series: str, when: date) -> None:
        last = uow.sales.max_issue_date(series, when.year)
        if last and when < last:
            raise ConflictError(
                f"La fecha {when:%d/%m/%Y} es anterior a la de la última factura emitida "
                f"({last:%d/%m/%Y}): la numeración debe seguir el orden cronológico.")

    @staticmethod
    def _move_stock(uow, actor: User, lines: list[DocLine], movement: str, doc_id: int,
                    reason: str, allow_inactive: bool = False) -> None:
        totals: dict[int, Decimal] = defaultdict(Decimal)
        for ln in lines:
            if ln.product_id is not None:
                totals[ln.product_id] += ln.quantity
        for product_id in sorted(totals):          # orden fijo: evita interbloqueos
            product = uow.products.get(product_id)
            if product is None or product.kind != "producto":
                continue                           # servicios y líneas libres no mueven stock
            apply_movement(uow, actor.id, product_id, movement, totals[product_id],
                           reason=reason, ref_type="venta", ref_id=doc_id,
                           allow_inactive=allow_inactive)

    @staticmethod
    def _check_customer(uow, customer_id: int):
        c = uow.customers.get(customer_id)
        if c is None:
            raise ValidationError("El cliente seleccionado no existe.")
        if not c.active:
            raise ConflictError(f"El cliente «{c.name}» está dado de baja.")
        return c

    @staticmethod
    def _must_get(uow, doc_id: int) -> SalesDocument:
        doc = uow.sales.get(doc_id)
        if doc is None:
            raise NotFoundError("El documento no existe.")
        return doc

    @staticmethod
    def _lock(uow, doc_id: int) -> SalesDocument:
        doc = uow.sales.get(doc_id, for_update=True)
        if doc is None:
            raise NotFoundError("El documento no existe.")
        return doc
