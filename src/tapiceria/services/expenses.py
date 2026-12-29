"""Facturas recibidas y gastos.

- Una factura se vincula a cero, uno o varios pedidos. Desde ese momento lo que se debe es la
  factura, no lo recibido en esos pedidos, y los pagos que ya tenían pasan a contar en ella.
- Se puede corregir (queda en el registro de cambios) o anular con motivo; nunca se borra.
- Orden de bloqueo: proveedor, factura, pedidos y pagos. Bloquear el proveedor impide además que
  dos personas registren a la vez la misma factura.
"""
from __future__ import annotations

from dataclasses import replace
from datetime import date
from decimal import Decimal
from typing import Callable

from ..core import permissions
from ..core.errors import ConflictError, NotFoundError, ValidationError
from ..core.models import User
from ..domain.accounting import Payment, clean_payment
from ..domain.attachments import Attachment
from ..domain.changes import diff
from ..domain.expenses import (ExpenseCategory, ExpenseLine, SupplierInvoice, clean_category,
                               clean_expense, number_key)
from ..domain.ledger import Account
from ..domain.purchases import PurchaseOrder
from ..domain.tax import HUNDRED, compute_totals, line_amounts, round2
from ..repositories.sales import add_days
from . import attachments
from .ledger import ensure_open

ENTITY = "supplier_invoice"
_AUDITED = ("kind", "number", "invoice_date", "posted_on", "due_date", "subtotal", "vat_total",
            "total", "withholding_total", "order_ids", "notes")


def vat_deductible(uow, date_from: date, date_to: date) -> list[tuple[Decimal, Decimal, Decimal]]:
    """[(tipo, base, cuota deducible)] de lo registrado en el periodo, para la liquidación del IVA."""
    acc: dict[Decimal, list[Decimal]] = {}
    for inv, _, lines in uow.expenses.with_lines(date_from, date_to):
        for ln in lines:
            if inv.kind == "factura" and ln.vat_rate and ln.vat_pct:
                a = acc.setdefault(ln.vat_rate, [Decimal("0.00"), Decimal("0.00")])
                a[0] += round2(ln.base * ln.vat_pct / HUNDRED)
                a[1] += ln.deductible_vat
    return [(rate, *acc[rate]) for rate in sorted(acc)]


class ExpensesService:
    def __init__(self, uow_factory: Callable, today: Callable[[], date] = date.today):
        self._uow = uow_factory
        self._today = today

    # ---------- consultas ----------
    def search(self, actor: User, text: str = "", category_id: int | None = None,
               date_from: date | None = None, date_to: date | None = None,
               include_voided: bool = False) -> list[SupplierInvoice]:
        permissions.require(actor.role, "gastos.ver")
        with self._uow() as uow:
            return uow.expenses.search(text, category_id, date_from, date_to, include_voided)

    def get(self, actor: User, invoice_id: int) -> SupplierInvoice:
        permissions.require(actor.role, "gastos.ver")
        with self._uow() as uow:
            return self._must_get(uow, invoice_id)

    def linkable_orders(self, actor: User, supplier_id: int) -> list[PurchaseOrder]:
        """Pedidos de ese proveedor que se pueden vincular a una factura."""
        permissions.require(actor.role, "gastos.ver")
        with self._uow() as uow:
            return uow.purchases.search(("enviado", "parcial", "recibido"), supplier_id)

    def from_order(self, actor: User, order_id: int) -> SupplierInvoice:
        """Propuesta de factura a partir de lo recibido en un pedido (o de lo pedido, si no hay nada)."""
        permissions.require(actor.role, "gastos.editar")
        with self._uow() as uow:
            order = uow.purchases.get(order_id)
            if order is None or order.status not in ("enviado", "parcial", "recibido"):
                raise ConflictError("Solo se registra la factura de un pedido ya enviado.")
            some = any(ln.received_qty for ln in order.lines)
            for ln in order.lines:
                ln.line_subtotal, ln.line_vat = line_amounts(
                    ln.received_qty if some else ln.quantity, ln.unit_cost, Decimal("0"), ln.vat_rate)
            cats = uow.expenses.categories()
            cat = min(cats, key=lambda c: c.id) if cats else ExpenseCategory("")
            lines = [ExpenseLine(cat.id or 0, base, rate, vat, f"Pedido {order.number}", cat.vat_pct,
                                 cat.expense_pct, category_name=cat.name)
                     for rate, (base, vat) in compute_totals(order.lines).breakdown.items() if base]
            return SupplierInvoice(order.supplier_id, lines, number=order.supplier_invoice_ref,
                                   invoice_date=self._today(), due_date=None, order_ids=(order.id,))

    # ---------- alta y corrección ----------
    def save(self, actor: User, inv: SupplierInvoice, paid_with: str | None = None,
             documents: list[tuple[str, bytes]] = ()) -> int:
        """Registra o corrige una factura. `paid_with`: si ya está pagada, la forma de pago.
        `documents`: (nombre, contenido) de los PDF o fotos."""
        permissions.require(actor.role, "gastos.editar")
        if paid_with:
            permissions.require(actor.role, "contabilidad.editar")
        clean = clean_expense(inv, self._today())
        with self._uow() as uow:
            ensure_open(uow, clean.posted_on, clean.invoice_date if paid_with else None)
            supplier = uow.suppliers.get(clean.supplier_id, for_update=True)
            if supplier is None:
                raise ValidationError("El proveedor seleccionado no existe.")
            current = None
            if clean.id is not None:
                current = self._must_get(uow, clean.id, for_update=True)
                ensure_open(uow, current.posted_on)
                if current.voided:
                    raise ConflictError("Esta factura está anulada y no se puede modificar.")
                if current.supplier_id != clean.supplier_id:
                    raise ConflictError("No se puede cambiar el proveedor. Anule la factura y regístrela "
                                        "de nuevo.")
            elif not supplier.active:
                raise ConflictError(f"El proveedor «{supplier.name}» está dado de baja.")
            key = number_key(clean.number)
            if key and uow.expenses.find_duplicate(supplier.id, clean.invoice_date.year, key, clean.id):
                raise ConflictError(f"La factura {clean.number} de «{supplier.name}» ya está registrada en "
                                    f"{clean.invoice_date.year}. Búsquela en la lista de gastos.")
            clean = self._check_categories(uow, clean)
            self._check_orders(uow, clean)
            if clean.due_date is None and supplier.payment_terms_days:
                clean = replace(clean, due_date=add_days(clean.invoice_date, supplier.payment_terms_days))
            if current is None:
                invoice_id = uow.expenses.insert(replace(clean, created_by=actor.id))
                uow.audit.log(actor.id, "gasto_alta", "supplier_invoices", invoice_id,
                              f"{supplier.name} {clean.number or ''} total={clean.total}")
            else:
                invoice_id = clean.id
                uow.expenses.update(clean)
                changes = diff(current, clean, _AUDITED)
                lines = [[_line_text(ln) for ln in x.lines] for x in (current, clean)]
                if lines[0] != lines[1]:
                    changes["lines"] = lines
                uow.audit.log(actor.id, "gasto_edicion", "supplier_invoices", invoice_id,
                              clean.number, changes=changes)
            uow.expenses.reassign_order_payments(supplier.id, invoice_id)
            saved = uow.expenses.get(invoice_id)
            if (current is not None and saved.payable < current.payable
                    and current.paid <= current.payable and saved.paid > max(saved.payable, 0)):
                raise ConflictError(f"Ya se han pagado {saved.paid} € de esta factura, más que el nuevo "
                                    "importe. Anule antes el pago que sobra en «Cobros y pagos».")
            if paid_with and saved.pending > 0:
                pay = clean_payment(Payment("pago", saved.pending, paid_with, clean.invoice_date,
                                            supplier_id=supplier.id, supplier_invoice_id=invoice_id,
                                            user_id=actor.id), self._today())
                pid = uow.payments.insert(pay)
                uow.audit.log(actor.id, "pago", "payments", pid, f"{pay.amount} factura={clean.number}")
            for name, data in documents:
                attachments.attach(uow, actor.id, ENTITY, invoice_id, name, data)
            return invoice_id

    def void(self, actor: User, invoice_id: int, reason: str) -> None:
        permissions.require(actor.role, "gastos.editar")
        reason = (reason or "").strip()
        if not reason or len(reason) > 200:
            raise ValidationError("Indique el motivo de la anulación (200 caracteres como máximo).")
        with self._uow() as uow:
            inv = self._must_get(uow, invoice_id)
            ensure_open(uow, inv.posted_on)
            uow.suppliers.get(inv.supplier_id, for_update=True)
            inv = self._must_get(uow, invoice_id, for_update=True)
            if inv.voided:
                raise ConflictError("Esta factura ya está anulada.")
            uow.expenses.void(invoice_id, reason)
            uow.expenses.reassign_order_payments(inv.supplier_id, invoice_id)    # vuelven a su pedido
            if uow.expenses.get(invoice_id).paid:
                raise ConflictError("La factura tiene pagos registrados. Anúlelos antes en «Cobros y pagos».")
            uow.audit.log(actor.id, "gasto_anulado", "supplier_invoices", invoice_id, reason)

    # ---------- adjuntos ----------
    def documents(self, actor: User, invoice_id: int) -> list[Attachment]:
        permissions.require(actor.role, "gastos.ver")
        with self._uow() as uow:
            return uow.attachments.list(ENTITY, invoice_id)

    def document(self, actor: User, attachment_id: int) -> Attachment:
        permissions.require(actor.role, "gastos.ver")
        with self._uow() as uow:
            return attachments.must_get(uow, ENTITY, attachment_id)

    def add_document(self, actor: User, invoice_id: int, filename: str, data: bytes) -> int:
        permissions.require(actor.role, "gastos.editar")
        with self._uow() as uow:
            self._must_get(uow, invoice_id)
            return attachments.attach(uow, actor.id, ENTITY, invoice_id, filename, data)

    def delete_document(self, actor: User, attachment_id: int) -> None:
        permissions.require(actor.role, "gastos.editar")
        with self._uow() as uow:
            a = attachments.must_get(uow, ENTITY, attachment_id)
            uow.attachments.delete(attachment_id)
            uow.audit.log(actor.id, "adjunto_baja", ENTITY, a.entity_id, a.filename)

    # ---------- categorías ----------
    def categories(self, actor: User, include_inactive: bool = False) -> list[ExpenseCategory]:
        permissions.require(actor.role, "gastos.ver")
        with self._uow() as uow:
            return uow.expenses.categories(include_inactive)

    @staticmethod
    def _expense_accounts(uow) -> list[Account]:
        return [a for a in uow.ledger.accounts() if a.code[0] == "6" and a.active]

    def expense_accounts(self, actor: User) -> list[Account]:
        """Cuentas contables que se pueden asignar a una categoría."""
        permissions.require(actor.role, "gastos.ver")
        with self._uow() as uow:
            return self._expense_accounts(uow)

    def save_category(self, actor: User, category: ExpenseCategory) -> int:
        """Cambiar los porcentajes afecta a los gastos nuevos, no a los ya registrados."""
        permissions.require(actor.role, "gastos.editar")
        clean = clean_category(category)
        with self._uow() as uow:
            others = {c.id: c for c in uow.expenses.categories(include_inactive=True)}
            if clean.account not in [a.code for a in self._expense_accounts(uow)]:
                raise ValidationError("Elija una cuenta de gastos (grupo 6) del plan de cuentas.")
            if any(c.name.casefold() == clean.name.casefold() and c.id != clean.id for c in others.values()):
                raise ConflictError(f"Ya existe la categoría «{clean.name}».")
            new_id = uow.expenses.save_category(clean)
            old = others.get(clean.id)
            uow.audit.log(actor.id, "categoria_gasto", "expense_categories", new_id, clean.name,
                          changes=diff(old, clean, ("name", "vat_pct", "expense_pct", "active", "account")) if old else None)
            return new_id

    # ---------- utilidades ----------
    @staticmethod
    def _must_get(uow, invoice_id: int, for_update: bool = False) -> SupplierInvoice:
        inv = uow.expenses.get(invoice_id, for_update)
        if inv is None:
            raise NotFoundError("La factura recibida no existe.")
        return inv

    @staticmethod
    def _check_categories(uow, inv: SupplierInvoice) -> SupplierInvoice:
        cats = {c.id: c for c in uow.expenses.categories(include_inactive=True)}
        for i, ln in enumerate(inv.lines, start=1):
            if ln.category_id not in cats:
                raise ValidationError(f"Línea {i}: la categoría no existe.")
        return replace(inv, lines=[replace(ln, description=ln.description or cats[ln.category_id].name)
                                   for ln in inv.lines])

    @staticmethod
    def _check_orders(uow, inv: SupplierInvoice) -> None:
        for order_id in inv.order_ids:
            order = uow.purchases.get(order_id, for_update=True)
            if order is None or order.supplier_id != inv.supplier_id:
                raise ValidationError("Uno de los pedidos no existe o es de otro proveedor.")
            if order.status in ("borrador", "cancelado"):
                raise ConflictError(f"El pedido {order.display_number} no está enviado o se canceló: no se "
                                    "puede vincular.")


def _line_text(ln: ExpenseLine) -> str:
    text = f"{ln.description}: {ln.base} + {ln.line_vat} (IVA {ln.vat_rate}, deduce {ln.vat_pct}/{ln.expense_pct})"
    return text + (f", inversión {ln.asset_start} al {ln.asset_pct}" if ln.is_asset else "")
