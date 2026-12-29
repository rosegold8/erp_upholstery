"""Ventas y facturación: presupuestos, pedidos, facturas y rectificativas.

Flujo:  presupuesto → pedido → factura   (cada paso copia las líneas al nuevo borrador)
- Los documentos nacen en `borrador` (sin número, editables, eliminables).
- Al emitir se asigna el número correlativo de su serie, en la MISMA transacción que
  el resto de efectos (stock, estado del pedido…). Si algo falla, todo se deshace y el
  contador no avanza: no hay huecos en la numeración.
- Al emitir una factura se fijan los datos de la empresa y del cliente y se añade su registro
  encadenado (services/billing.py), también en esa transacción.
- Una factura emitida es inmutable. Se corrige con rectificativas (serie R), totales o parciales,
  con o sin devolución del material. Cuando no queda nada por rectificar pasa a «anulado».
- El adelanto de un pedido es una factura más (`is_advance`). La factura final lo descuenta con
  líneas negativas que calcula este servicio: nunca se aceptan las que lleguen de fuera.
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import replace
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Callable

from ..core import permissions
from ..core.errors import ConflictError, NotFoundError, ValidationError
from ..core.models import User
from ..domain.accounting import Payment, clean_payment
from ..domain.changes import diff
from ..domain.sales import (allowed_actions, next_step, COMPLETE, FISCAL_TYPES, LABELS, RECTIFIES, SERIES, SIMPLIFIED, SIMPLIFIED_SERIES, DocLine,
                            SalesDocument, advance_lines, clean_document, clean_pct, deduction_lines, format_number,
                            invoice_type, missing_data, pending_quantities, rectification_lines, with_lines)
from ..domain.tax import compute_totals
from .base import Service
from .billing import append_billing_record, freeze_parties, party_data, require_issuer
from .estimates import estimate_ids, get_defaults, price_estimates, store_estimates
from .furniture import check_lines
from .inventory import apply_movement, release_order, reserve_order
from .ledger import ensure_open
from .work_orders import cancel_work_orders, open_work_orders


class SalesService(Service):
    REPORT_PERMISSION = "ventas.ver"

    def __init__(self, uow_factory: Callable, today: Callable[[], date] = date.today,
                 now: Callable[[], datetime] = datetime.now):
        super().__init__(uow_factory, today)
        self._now = now

    # ---------- consultas ----------
    def search(self, actor: User, doc_type: str | None = None, status: str | None = None,
               customer_id: int | None = None, text: str = "", date_from: date | None = None,
               date_to: date | None = None) -> list[SalesDocument]:
        with self._tx(actor, "ventas.ver") as uow:
            return uow.sales.search(doc_type, status, customer_id, text, date_from, date_to)

    def unanswered_quotes(self, actor: User) -> tuple[int, list[SalesDocument]]:
        """(días, presupuestos emitidos hace más de esos días y sin aceptar ni anular), el más antiguo primero."""
        with self._tx(actor, "ventas.ver") as uow:
            days = get_defaults(uow).followup_days
            docs = uow.sales.search("presupuesto", "emitido", date_to=self._today() - timedelta(days=days + 1))
        return days, sorted(docs, key=lambda d: (d.issue_date, d.id))

    def get(self, actor: User, doc_id: int) -> SalesDocument:
        with self._tx(actor, "ventas.ver") as uow:
            doc = self._must_get(uow, doc_id)
            cust = uow.customers.get(doc.customer_id)
            doc.customer_name = cust.name if cust else None
            doc.customer_tax_id = cust.tax_id if cust else None
            doc.recipient = party_data(cust) if cust else None
            fixed = uow.billing.parties(doc_id)
            doc.issuer = fixed.get("emisor")
            if "cliente" in fixed:
                doc.recipient = fixed["cliente"]
                doc.customer_name = doc.recipient.name
                doc.customer_tax_id = doc.recipient.tax_id or None
            return doc

    def options(self, actor: User, doc_id: int) -> tuple[frozenset[str], str | None]:
        """(acciones que admite el documento y permite el rol, paso siguiente o None)."""
        with self._tx(actor, "ventas.ver") as uow:
            doc = self._must_get(uow, doc_id)
            derived = uow.sales.children(doc_id)
            discounted = doc.is_advance and self._final_invoice(uow, doc) is not None
        allowed = frozenset(a for a in allowed_actions(doc, derived, discounted) if permissions.can(
            actor.role, "ventas.rectificar" if a == "rectificar" else "ventas.editar"))
        step = next_step(doc, derived)
        return allowed, step if step == "pdf" or step in allowed else None

    def for_pdf(self, actor: User, doc_id: int) -> tuple[SalesDocument, dict]:
        """Documento y cabecera para imprimir. Lo ya emitido usa los datos fijados al emitirlo;
        el logotipo es siempre el actual."""
        doc = self.get(actor, doc_id)
        header = self.company_info(actor)
        if doc.issuer:
            header = {**doc.issuer.as_header(), "company_logo": header["company_logo"]}
        if doc.doc_type == "factura" and doc.parent_id:
            doc.order_number = self.get(actor, doc.parent_id).full_number
        return doc, header

    # ---------- borradores ----------
    def save_draft(self, actor: User, doc: SalesDocument) -> int:
        """Crea o actualiza un borrador (presupuesto, pedido o factura)."""
        permissions.require(actor.role, "ventas.editar")
        if doc.doc_type == "rectificativa":
            raise ConflictError("Las rectificativas se generan desde la factura original.")
        if doc.operation_date and doc.doc_type != "factura":
            raise ValidationError("La fecha de entrega solo se indica en las facturas.")
        if any(ln.estimate for ln in doc.lines):
            permissions.require(actor.role, "presupuestos.ver_margen")
        lines = price_estimates([ln for ln in doc.lines if not ln.advance_id])
        clean = clean_document(replace(doc, lines=lines))
        with self._uow() as uow:
            self._check_customer(uow, clean.customer_id)
            check_lines(uow, clean.customer_id, clean.lines)
            if clean.id is None:
                clean = replace(clean, status="borrador", created_by=actor.id, parent_id=None, is_advance=False, series=None,
                                year=None, number=None, full_number=None,
                                lines=store_estimates(uow, clean.lines, []))
                new_id = uow.sales.insert(clean)
                uow.audit.log(actor.id, "venta_borrador_alta", "sales_documents", new_id,
                              clean.doc_type)
                return new_id
            current = self._lock(uow, clean.id)
            if current.status != "borrador":
                raise ConflictError("Solo se pueden modificar documentos en borrador.")
            if current.doc_type != clean.doc_type:
                raise ValidationError("No se puede cambiar el tipo de un documento.")
            if current.parent_id and current.customer_id != clean.customer_id:
                raise ConflictError("Este documento viene de otro y conserva su cliente. Para otro cliente, "
                                    "cree un documento nuevo.")
            clean = clean_document(replace(clean, parent_id=current.parent_id,
                                           lines=store_estimates(uow, clean.lines, current.lines)))
            clean = self._with_deductions(uow, clean)
            uow.sales.replace_draft(clean)
            uow.estimates.delete_unused(estimate_ids(current.lines) - estimate_ids(clean.lines))
            uow.audit.log(actor.id, "venta_borrador_edicion", "sales_documents", clean.id,
                          clean.doc_type,
                          changes=diff(current, clean, ("customer_id", "subtotal", "vat_total",
                                                        "total", "notes", "operation_date")))
            return clean.id

    def delete_draft(self, actor: User, doc_id: int) -> None:
        """Un borrador nunca tuvo número, así que puede eliminarse sin dejar huecos."""
        with self._tx(actor, "ventas.editar") as uow:
            doc = self._lock(uow, doc_id)
            if doc.status != "borrador":
                raise ConflictError("Solo se pueden eliminar borradores.")
            uow.sales.delete_draft(doc_id)
            uow.estimates.delete_unused(estimate_ids(doc.lines))
            uow.audit.log(actor.id, "venta_borrador_baja", "sales_documents", doc_id, doc.doc_type)

    # ---------- emisión ----------
    def issue(self, actor: User, doc_id: int, issue_date: date | None = None) -> SalesDocument:
        with self._tx(actor, "ventas.editar") as uow:
            doc = self._lock(uow, doc_id)
            if doc.status != "borrador":
                raise ConflictError("Solo se pueden emitir documentos en borrador.")
            if doc.doc_type == "rectificativa":
                raise ConflictError("Las rectificativas se generan desde la factura original.")
            if not doc.lines:
                raise ValidationError("El documento no tiene líneas.")
            customer = self._check_customer(uow, doc.customer_id)
            when = issue_date or self._today()
            if when > self._today():
                raise ValidationError("La fecha de emisión no puede ser futura.")
            if doc.doc_type == "factura":
                full = self._issue_invoice(uow, actor, doc, customer, when)
            else:
                full = self._assign_number(uow, doc, SERIES[doc.doc_type], when, None)
            doc = uow.sales.get(doc.id)
            if doc.doc_type == "pedido":
                reserve_order(uow, doc)
                open_work_orders(uow, doc)
            uow.audit.log(actor.id, "venta_emision", "sales_documents", doc.id,
                          f"{LABELS[doc.doc_type]} {full} total={doc.total}")
            return doc

    def _issue_invoice(self, uow, actor: User, doc: SalesDocument, customer, when: date) -> str:
        """Número, datos fijos, existencias, pedido de origen y registro encadenado."""
        ensure_open(uow, when)
        if doc.operation_date and doc.operation_date > when:
            raise ValidationError("La fecha de entrega no puede ser posterior a la de la factura. Si el trabajo "
                                  "aún no se ha entregado, quítela.")
        issuer, recipient = require_issuer(uow), party_data(customer)
        parent = uow.sales.get(doc.parent_id, for_update=True) if doc.parent_id else None
        order = parent if parent and parent.doc_type == "pedido" else None
        if order and order.status != "emitido":
            raise ConflictError(f"El pedido {order.full_number} ya está facturado o anulado.")
        changed = None
        if not doc.is_advance:
            updated = self._with_deductions(uow, doc)
            if updated.lines != doc.lines:              # se rectificó un adelanto tras hacer el borrador
                changed = doc = updated
            if any(base < 0 for base, _ in compute_totals(doc.lines).breakdown.values()):
                raise ConflictError("Los adelantos ya facturados superan el importe de esta factura. "
                                    "Rectifique antes el adelanto que sobra.")
        ftype = invoice_type(self._operation_total(doc, order), recipient)
        series = SERIES["factura"] if ftype == COMPLETE else SIMPLIFIED_SERIES["factura"]
        full = self._assign_number(uow, doc, series, when,
                                   when + timedelta(days=customer.payment_terms_days), ftype, changed)
        freeze_parties(uow, doc.id, issuer, recipient)
        # lo que ya se gastó en el taller no vuelve a salir
        already_out = uow.work.already_out(order.id) if order and not doc.is_advance else {}
        self._move_stock(uow, actor, doc.lines, "salida", doc.id, f"Factura {full}", already_out=already_out)
        if order and not doc.is_advance:
            uow.sales.set_status(order.id, "facturado")
            release_order(uow, order.id)
        append_billing_record(uow, uow.sales.get(doc.id), issuer, "alta", self._now())
        return full

    @staticmethod
    def _operation_total(doc: SalesDocument, order: SalesDocument | None) -> Decimal:
        """El límite de la factura simplificada mira el encargo entero, no cada parte cobrada."""
        return max(doc.total, order.total) if order else doc.total

    def simplified_notice(self, actor: User, doc_id: int) -> str:
        """Aviso para mostrar antes de emitir si la factura saldría simplificada; vacío si no."""
        with self._tx(actor, "ventas.ver") as uow:
            doc = self._must_get(uow, doc_id)
            if doc.doc_type != "factura" or doc.status != "borrador":
                return ""
            customer = party_data(uow.customers.get(doc.customer_id))
            order = uow.sales.get(doc.parent_id) if doc.parent_id else None
            if invoice_type(self._operation_total(doc, order), customer) != SIMPLIFIED:
                return ""
            return (f"Falta en la ficha del cliente: {', '.join(missing_data(customer))}. Se emitirá "
                    "como factura SIMPLIFICADA. Si el cliente la necesita para su negocio, complete "
                    "antes sus datos.")

    # ---------- adelantos ----------
    def _with_deductions(self, uow, doc: SalesDocument) -> SalesDocument:
        """Factura final de un pedido: sustituye las líneas de adelanto por las que corresponden hoy."""
        lines = [ln for ln in doc.lines if not ln.advance_id]
        if doc.doc_type == "factura" and doc.parent_id and not doc.is_advance:
            for child in sorted(uow.sales.children(doc.parent_id), key=lambda d: d.id):
                if child.is_advance and child.status == "emitido":
                    lines += deduction_lines(uow.sales.get(child.id),
                                             uow.sales.rectified_lines(child.id))
        return with_lines(doc, lines)

    def _advanced(self, uow, order_id: int) -> dict[Decimal, Decimal]:
        """Base ya adelantada por tipo de IVA."""
        probe = self._with_deductions(uow, SalesDocument("factura", parent_id=order_id))
        return {rate: -base for rate, (base, _) in compute_totals(probe.lines).breakdown.items()}

    def advance_info(self, actor: User, order_id: int) -> tuple[SalesDocument, Decimal, Decimal]:
        """(pedido, porcentaje propuesto, total con IVA ya adelantado)."""
        with self._tx(actor, "ventas.editar") as uow:
            order = self._must_get(uow, order_id)
            self._check_advance_order(uow, order)
            done = -self._with_deductions(uow, SalesDocument("factura", parent_id=order_id)).total
            return order, clean_pct(uow.settings.get("advance_pct", "60")), done

    def issue_advance(self, actor: User, order_id: int, pct, method: str | None = None,
                      remember: bool = False) -> SalesDocument:
        """Emite la factura del adelanto de un pedido y, con `method`, registra su cobro. Con `remember`, el
        porcentaje queda como el propuesto, en la misma transacción."""
        permissions.require(actor.role, "ventas.editar")
        if method:
            permissions.require(actor.role, "contabilidad.editar")
        if remember:
            permissions.require(actor.role, "empresa.editar")
        pct, when = clean_pct(pct), self._today()
        with self._uow() as uow:
            order = self._lock(uow, order_id)
            self._check_advance_order(uow, order)
            customer = self._check_customer(uow, order.customer_id)
            doc = with_lines(SalesDocument("factura", order.customer_id, parent_id=order.id,
                                           created_by=actor.id, is_advance=True),
                             advance_lines(order, pct))
            if not doc.lines:
                raise ConflictError("El pedido no tiene importe que adelantar.")
            done, limit = self._advanced(uow, order_id), compute_totals(order.lines).breakdown
            for rate, (base, _) in compute_totals(doc.lines).breakdown.items():
                if base + done.get(rate, Decimal(0)) > limit[rate][0]:
                    raise ConflictError("Los adelantos superarían el importe del pedido. "
                                        "Indique un porcentaje menor.")
            doc.id = uow.sales.insert(doc)
            full = self._issue_invoice(uow, actor, doc, customer, when)
            if method:
                pay = clean_payment(Payment("cobro", doc.total, method, when,
                                            customer_id=order.customer_id, sales_document_id=doc.id,
                                            notes=f"Adelanto del pedido {order.full_number}",
                                            user_id=actor.id), when)
                pid = uow.payments.insert(pay)
                uow.audit.log(actor.id, "cobro", "payments", pid, f"{doc.total} factura={full}")
            if remember:
                self._remember_advance_pct(uow, actor, pct)
            uow.audit.log(actor.id, "adelanto_emision", "sales_documents", doc.id,
                          f"{full} total={doc.total} pedido={order.full_number}")
            return uow.sales.get(doc.id)

    @staticmethod
    def _remember_advance_pct(uow, actor: User, value: Decimal) -> None:
        old = uow.settings.get("advance_pct")
        if old is None or clean_pct(old) != value:
            uow.settings.set("advance_pct", str(value))
            uow.audit.log(actor.id, "adelanto_porcentaje", "settings", None, None,
                          changes={"advance_pct": [old, str(value)]})

    @staticmethod
    def _check_advance_order(uow, order: SalesDocument) -> None:
        if order.doc_type != "pedido" or order.status != "emitido":
            raise ConflictError("El adelanto se factura desde un pedido emitido. Si tiene un "
                                "presupuesto, conviértalo en pedido y emítalo.")
        if any(c.doc_type == "factura" and not c.is_advance and c.status != "anulado"
               for c in uow.sales.children(order.id)):
            raise ConflictError("Este pedido ya tiene su factura final. Si es un borrador, elimínelo "
                                "antes de facturar otro adelanto.")

    # ---------- flujo entre documentos ----------
    def accept_quote(self, actor: User, doc_id: int) -> None:
        with self._tx(actor, "ventas.editar") as uow:
            doc = self._lock(uow, doc_id)
            if doc.doc_type != "presupuesto" or doc.status != "emitido":
                raise ConflictError("Solo se puede aceptar un presupuesto emitido.")
            uow.sales.set_status(doc_id, "aceptado")
            uow.audit.log(actor.id, "presupuesto_aceptado", "sales_documents", doc_id)

    def convert(self, actor: User, doc_id: int) -> int:
        """presupuesto → pedido (borrador)  |  pedido → factura (borrador)."""
        with self._tx(actor, "ventas.editar") as uow:
            doc = self._lock(uow, doc_id)
            if doc.doc_type == "presupuesto" and doc.status in ("emitido", "aceptado"):
                target = "pedido"
            elif doc.doc_type == "pedido" and doc.status == "emitido":
                target = "factura"
            else:
                raise ConflictError(
                    "Solo se puede convertir un presupuesto emitido/aceptado en pedido, "
                    "o un pedido emitido en factura.")
            if any(c.doc_type == target and not c.is_advance and c.status != "anulado"
                   for c in uow.sales.children(doc_id)):
                raise ConflictError(f"Este documento ya tiene un {target} asociado.")
            self._check_customer(uow, doc.customer_id)
            lines = [replace(ln, id=None) for ln in doc.lines]
            new = clean_document(SalesDocument(
                doc_type=target, customer_id=doc.customer_id, lines=lines, notes=doc.notes,
                parent_id=doc.id, created_by=actor.id))
            new_id = uow.sales.insert(self._with_deductions(uow, new))
            if doc.doc_type == "presupuesto":
                uow.sales.set_status(doc_id, "aceptado")
            uow.audit.log(actor.id, "venta_conversion", "sales_documents", new_id,
                          f"{doc.doc_type}→{target} desde {doc.full_number}")
            return new_id

    def cancel(self, actor: User, doc_id: int) -> None:
        """Anula un presupuesto o pedido (las facturas se rectifican, no se anulan)."""
        with self._tx(actor, "ventas.editar") as uow:
            doc = self._lock(uow, doc_id)
            if doc.doc_type not in ("presupuesto", "pedido"):
                raise ConflictError("Una factura emitida solo puede corregirse con una rectificativa.")
            if doc.status not in ("borrador", "emitido", "aceptado"):
                raise ConflictError("El documento no se puede anular en su estado actual.")
            if any(c.status != "anulado" for c in uow.sales.children(doc_id)):
                raise ConflictError("Tiene documentos derivados: anúlelos, elimínelos o, si "
                                    "son facturas, rectifíquelas primero.")
            uow.sales.set_status(doc_id, "anulado")
            release_order(uow, doc_id)
            cancel_work_orders(uow, doc_id, self._now())
            uow.audit.log(actor.id, "venta_anulacion", "sales_documents", doc_id, doc.doc_type)

    def rectifiable(self, actor: User, invoice_id: int) -> tuple[SalesDocument, dict[int, Decimal]]:
        """(factura, {id de línea: cantidad que aún se puede rectificar})."""
        with self._tx(actor, "ventas.rectificar") as uow:
            inv = self._must_get(uow, invoice_id)
            self._check_rectifiable(uow, inv)
            return inv, pending_quantities(inv, uow.sales.rectified_lines(invoice_id))

    def rectify(self, actor: User, invoice_id: int, reason: str,
                quantities: dict[int, Decimal] | None = None, restock: bool = True) -> int:
        """Genera y emite una rectificativa. `quantities`: {id de línea: cantidad}; None = todo lo
        que quede. `restock`: si el material vuelve al almacén."""
        permissions.require(actor.role, "ventas.rectificar")
        reason = (reason or "").strip()
        if not reason:
            raise ValidationError("Indique el motivo de la rectificación.")
        with self._uow() as uow:
            peek = self._must_get(uow, invoice_id)
            if peek.is_advance:     # primero el pedido, como al emitir la factura final: si no, se descuenta dos veces
                self._lock(uow, peek.parent_id)
            inv = self._lock(uow, invoice_id)
            self._check_rectifiable(uow, inv)
            issuer = require_issuer(uow)
            recipient = party_data(uow.customers.get(inv.customer_id))
            if inv.fiscal_type == COMPLETE and missing_data(recipient):
                raise ConflictError(f"Falta en la ficha de «{recipient.name}»: "
                                    f"{', '.join(missing_data(recipient))}. Complétela antes de rectificar.")
            when = self._today()
            ensure_open(uow, when)
            before = uow.sales.rectified_lines(invoice_id)
            rect = with_lines(SalesDocument(
                doc_type="rectificativa", customer_id=inv.customer_id,
                notes=f"Rectifica a la factura {inv.full_number} de {inv.issue_date:%d/%m/%Y}. "
                      f"Motivo: {reason}",
                parent_id=inv.id, created_by=actor.id),
                rectification_lines(inv, before, quantities))
            if rect.total < 0:
                raise ValidationError("Lo elegido suma un importe negativo. Rectifique también las "
                                      "líneas del trabajo, no solo el adelanto descontado.")
            ftype = RECTIFIES[inv.fiscal_type or COMPLETE]
            series = (SERIES if ftype == "R1" else SIMPLIFIED_SERIES)["rectificativa"]
            number = uow.series.next_number(series, when.year)
            self._check_chronology(uow, series, when)
            full = format_number(series, when.year, number)
            rect = replace(rect, status="emitido", series=series, year=when.year, number=number,
                           full_number=full, issue_date=when, fiscal_type=ftype)
            if restock:
                self._lock_products(uow, rect.lines)
            rect.id = rect_id = uow.sales.insert(rect)
            freeze_parties(uow, rect_id, issuer, recipient)
            if restock:
                self._move_stock(uow, actor, rect.lines, "entrada", rect_id,
                                 f"Rectificativa {full} de {inv.full_number}", allow_inactive=True)
            left = pending_quantities(inv, before + rect.lines)
            if not any(left.values()):
                uow.sales.set_status(invoice_id, "anulado")
            uow.audit.log(actor.id, "factura_rectificada", "sales_documents", rect_id,
                          f"{full} rectifica {inv.full_number} total={rect.total} "
                          f"{'con' if restock else 'sin'} devolución de material: {reason}")
            append_billing_record(uow, rect, issuer, "alta", self._now())
            return rect_id

    @staticmethod
    def _final_invoice(uow, advance: SalesDocument) -> SalesDocument | None:
        """Factura final ya emitida que descuenta este adelanto."""
        return next((c for c in uow.sales.children(advance.parent_id) if c.doc_type == "factura"
                     and not c.is_advance and c.status == "emitido"), None)

    @staticmethod
    def _check_rectifiable(uow, inv: SalesDocument) -> None:
        if inv.doc_type != "factura" or inv.status != "emitido":
            raise ConflictError("Solo se puede rectificar una factura emitida que no esté ya anulada.")
        if inv.is_advance:
            final = SalesService._final_invoice(uow, inv)
            if final:
                raise ConflictError(f"Este adelanto ya se descontó en la factura {final.full_number}. "
                                    "Rectifique primero esa factura.")

    # ---------- utilidades internas ----------
    def _assign_number(self, uow, doc: SalesDocument, series: str, when: date, due: date | None,
                       fiscal_type: str | None = None,
                       changed: SalesDocument | None = None) -> str:
        """`changed`: borrador con líneas recalculadas, que se guarda antes de numerarlo."""
        number = uow.series.next_number(series, when.year)     # bloquea la serie
        if doc.doc_type in FISCAL_TYPES:
            self._check_chronology(uow, series, when)
        if changed:
            self._lock_products(uow, changed.lines)
            uow.sales.replace_draft(changed)
        return uow.sales.set_issued(doc.id, "emitido", series, when.year, number, when, due,
                                    fiscal_type)

    @staticmethod
    def _check_chronology(uow, series: str, when: date) -> None:
        last = uow.sales.max_issue_date(series, when.year)
        if last and when < last:
            raise ConflictError(
                f"La fecha {when:%d/%m/%Y} es anterior a la de la última factura emitida "
                f"({last:%d/%m/%Y}): la numeración debe seguir el orden cronológico.")

    @staticmethod
    def _lock_products(uow, lines: list[DocLine]) -> None:
        """Guardar una línea bloquea su producto en modo compartido y mover existencias, en exclusivo.
        Se pide el exclusivo desde el principio: si no, dos operaciones a la vez se interbloquean.
        Orden de bloqueo de toda la aplicación: documento, serie, productos y cadena de registros."""
        for product_id in sorted({ln.product_id for ln in lines if ln.product_id is not None}):
            uow.products.get(product_id, for_update=True)

    @staticmethod
    def _move_stock(uow, actor: User, lines: list[DocLine], movement: str, doc_id: int,
                    reason: str, allow_inactive: bool = False,
                    already_out: dict[int, Decimal] | None = None) -> None:
        totals: dict[int, Decimal] = defaultdict(Decimal)
        for ln in lines:
            if ln.product_id is not None:
                totals[ln.product_id] += ln.quantity
        for product_id, quantity in (already_out or {}).items():
            if product_id in totals:
                totals[product_id] = max(totals[product_id] - quantity, Decimal(0))
        for product_id in sorted(totals):          # orden fijo: evita interbloqueos
            product = uow.products.get(product_id)
            if product is None or product.kind != "producto":
                continue                           # servicios y líneas libres no mueven stock
            if not totals[product_id]:
                continue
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
