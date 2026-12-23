"""Contabilidad básica: cobros a clientes, pagos a proveedores, saldos y extractos.

- Un cobro/pago puede imputarse a una factura (cliente) o a un pedido recibido (proveedor),
  o quedar «a cuenta» (anticipo). La imputación nunca puede superar lo pendiente: se bloquea
  la fila del documento durante la operación para que dos cobros simultáneos no se pisen.
- Los movimientos no se borran: se anulan con motivo y dejan de contar en los saldos.
"""
from __future__ import annotations

from dataclasses import replace
from datetime import date
from decimal import Decimal
from typing import Callable

from ..core import permissions
from ..core.errors import ConflictError, NotFoundError, ValidationError
from ..core.models import User
from ..domain.accounting import (BalanceRow, OpenItem, Payment, StatementLine, build_statement,
                                 clean_payment)
from ..domain.tax import compute_totals
from .ledger import ensure_open


def _eur(d: Decimal) -> str:
    return f"{d:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".") + " €"


def collect(uow, actor: User, p: Payment, today: date) -> int:
    """Registra un cobro dentro de la transacción de quien llama."""
    p = clean_payment(replace(p, user_id=actor.id), today)
    ensure_open(uow, p.paid_on)
    if uow.customers.get(p.customer_id) is None:
        raise ValidationError("El cliente no existe.")
    if p.sales_document_id is not None:
        doc = uow.sales.get(p.sales_document_id, for_update=True)
        if doc is None or doc.customer_id != p.customer_id:
            raise ValidationError("La factura no existe o no pertenece a ese cliente.")
        if doc.doc_type != "factura" or doc.status != "emitido":
            raise ConflictError("Solo se pueden imputar cobros a facturas emitidas "
                                "y no rectificadas.")
        if doc.issue_date and p.paid_on < doc.issue_date:
            raise ValidationError(
                f"La fecha del cobro es anterior a la de la factura ({doc.issue_date:%d/%m/%Y}).")
        credited = compute_totals(uow.sales.rectified_lines(doc.id)).total
        pending = doc.total - credited - uow.payments.paid_for_document(doc.id)
        if p.amount > pending:
            raise ConflictError(
                f"El cobro ({_eur(p.amount)}) supera el pendiente de la factura "
                f"{doc.full_number} ({_eur(pending)}).")
    pid = uow.payments.insert(p)
    uow.audit.log(actor.id, "cobro", "payments", pid,
                  f"{_eur(p.amount)} cliente={p.customer_id} factura={p.sales_document_id}")
    return pid


def pay(uow, actor: User, p: Payment, today: date) -> int:
    """Registra un pago dentro de la transacción de quien llama."""
    p = clean_payment(replace(p, user_id=actor.id), today)
    ensure_open(uow, p.paid_on)
    # Se bloquea antes que la factura, en el mismo orden que al registrarla
    if uow.suppliers.get(p.supplier_id, for_update=True) is None:
        raise ValidationError("El proveedor no existe.")
    if p.supplier_invoice_id is not None:
        if p.purchase_order_id is not None:
            raise ValidationError("Impute el pago a la factura o al pedido, no a los dos.")
        inv = uow.expenses.get(p.supplier_invoice_id, for_update=True)
        if inv is None or inv.supplier_id != p.supplier_id:
            raise ValidationError("La factura no existe o no es de ese proveedor.")
        if inv.voided:
            raise ConflictError("La factura está anulada: no se puede pagar.")
        if p.amount > inv.pending:
            raise ConflictError(f"El pago ({_eur(p.amount)}) supera lo pendiente de la factura "
                                f"{inv.display_number} ({_eur(inv.pending)}).")
    if p.purchase_order_id is not None:
        order = uow.purchases.get(p.purchase_order_id, for_update=True)
        if order is None or order.supplier_id != p.supplier_id:
            raise ValidationError("El pedido no existe o no pertenece a ese proveedor.")
        if order.status not in ("parcial", "recibido"):
            raise ConflictError("El pedido aún no tiene mercancía recibida: "
                                "no hay nada que pagar.")
        invoice = uow.expenses.invoice_for_order(order.id)
        if invoice:
            raise ConflictError(f"El pedido {order.number} ya está en la factura {invoice}. "
                                "Actualice la lista e impute el pago a esa factura.")
        pending = order.received_total - uow.payments.paid_for_order(order.id)
        if p.amount > pending:
            raise ConflictError(
                f"El pago ({_eur(p.amount)}) supera lo pendiente del pedido "
                f"{order.number} ({_eur(pending)}).")
    pid = uow.payments.insert(p)
    uow.audit.log(actor.id, "pago", "payments", pid,
                  f"{_eur(p.amount)} proveedor={p.supplier_id} pedido={p.purchase_order_id}"
                  f" factura={p.supplier_invoice_id}")
    return pid


class AccountingService:
    def __init__(self, uow_factory: Callable, today: Callable[[], date] = date.today):
        self._uow = uow_factory
        self._today = today

    # ---------- registro ----------
    def register_collection(self, actor: User, customer_id: int, amount, method: str,
                            paid_on: date | None = None, sales_document_id: int | None = None,
                            notes: str | None = None) -> int:
        """Cobro a un cliente, imputado a una factura o a cuenta."""
        permissions.require(actor.role, "contabilidad.editar")
        payment = Payment("cobro", amount, method, paid_on or self._today(),
                          customer_id=customer_id, sales_document_id=sales_document_id,
                          notes=notes)
        with self._uow() as uow:
            return collect(uow, actor, payment, self._today())

    def register_payment(self, actor: User, supplier_id: int, amount, method: str,
                         paid_on: date | None = None, purchase_order_id: int | None = None,
                         notes: str | None = None, supplier_invoice_id: int | None = None) -> int:
        """Pago a un proveedor: de una factura recibida, de un pedido aún sin factura o a cuenta."""
        permissions.require(actor.role, "contabilidad.editar")
        payment = Payment("pago", amount, method, paid_on or self._today(),
                          supplier_id=supplier_id, purchase_order_id=purchase_order_id,
                          supplier_invoice_id=supplier_invoice_id,
                          notes=notes)
        with self._uow() as uow:
            return pay(uow, actor, payment, self._today())

    def void_payment(self, actor: User, payment_id: int, reason: str) -> None:
        permissions.require(actor.role, "contabilidad.editar")
        reason = (reason or "").strip()
        if not reason:
            raise ValidationError("Indique el motivo de la anulación.")
        if len(reason) > 200:
            raise ValidationError("El motivo no puede superar los 200 caracteres.")
        with self._uow() as uow:
            p = uow.payments.get(payment_id, for_update=True)
            if p is None:
                raise NotFoundError("El movimiento no existe.")
            if p.voided:
                raise ConflictError("El movimiento ya está anulado.")
            if uow.bank.is_matched(payment_id):
                raise ConflictError("Está conciliado con un movimiento del banco. Deshaga antes la conciliación en "
                                    "Tesorería.")
            ensure_open(uow, p.paid_on)
            uow.payments.void(payment_id, reason)
            uow.audit.log(actor.id, "movimiento_anulado", "payments", payment_id, reason)

    # ---------- consultas ----------
    def customer_balances(self, actor: User, include_zero: bool = False) -> list[BalanceRow]:
        permissions.require(actor.role, "contabilidad.ver")
        with self._uow() as uow:
            rows = uow.payments.customer_balances()
        return rows if include_zero else [r for r in rows if r.balance != 0]

    def supplier_balances(self, actor: User, include_zero: bool = False) -> list[BalanceRow]:
        permissions.require(actor.role, "contabilidad.ver")
        with self._uow() as uow:
            rows = uow.payments.supplier_balances()
        return rows if include_zero else [r for r in rows if r.balance != 0]

    def open_invoices(self, actor: User, customer_id: int | None = None,
                      overdue_only: bool = False) -> list[OpenItem]:
        permissions.require(actor.role, "contabilidad.ver")
        with self._uow() as uow:
            items = uow.payments.open_invoices(customer_id)
        return [i for i in items if not overdue_only or i.days_overdue(self._today()) > 0]

    def open_purchases(self, actor: User, supplier_id: int | None = None,
                       overdue_only: bool = False) -> list[OpenItem]:
        permissions.require(actor.role, "contabilidad.ver")
        with self._uow() as uow:
            items = uow.payments.open_purchases(supplier_id)
        return [i for i in items if not overdue_only or i.days_overdue(self._today()) > 0]

    def payments(self, actor: User, direction: str | None = None, party_id: int | None = None,
                 date_from: date | None = None, date_to: date | None = None,
                 include_voided: bool = False) -> list[Payment]:
        permissions.require(actor.role, "contabilidad.ver")
        with self._uow() as uow:
            return uow.payments.list(direction, party_id, date_from, date_to, include_voided)

    def customer_statement(self, actor: User, customer_id: int) -> list[StatementLine]:
        permissions.require(actor.role, "contabilidad.ver")
        with self._uow() as uow:
            return build_statement(uow.payments.customer_statement_lines(customer_id))

    def supplier_statement(self, actor: User, supplier_id: int) -> list[StatementLine]:
        permissions.require(actor.role, "contabilidad.ver")
        with self._uow() as uow:
            return build_statement(uow.payments.supplier_statement_lines(supplier_id))
