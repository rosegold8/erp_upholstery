"""Compras: pedidos a proveedores y recepción de mercancía.

Flujo: borrador → enviado (número OC-AAAA-NNNN) → parcial → recibido  (o cancelado / cierre).
Cada recepción es una transacción única: registra la recepción, suma lo recibido a las
líneas, crea las entradas de stock, actualiza el último coste y el importe pendiente de pago
al proveedor. Si algo falla, no queda nada a medias.
"""
from __future__ import annotations

from dataclasses import replace
from datetime import date
from decimal import Decimal
from typing import Callable

from ..core import permissions
from ..core.errors import ConflictError, NotFoundError, ValidationError
from ..core.models import User
from ..domain.changes import diff
from ..domain.purchases import (SERIES, GoodsReceipt, PurchaseOrder, SupplierPrice, clean_order,
                                received_value)
from ..domain.stock import parse_quantity
from ..repositories.sales import add_days
from .inventory import apply_movement


class PurchasesService:
    def __init__(self, uow_factory: Callable, today: Callable[[], date] = date.today):
        self._uow = uow_factory
        self._today = today

    # ---------- consultas ----------
    def search(self, actor: User, statuses: tuple[str, ...] | None = None,
               supplier_id: int | None = None, text: str = "", date_from: date | None = None,
               date_to: date | None = None) -> list[PurchaseOrder]:
        permissions.require(actor.role, "compras.ver")
        with self._uow() as uow:
            return uow.purchases.search(statuses, supplier_id, text, date_from, date_to)

    def get(self, actor: User, order_id: int) -> PurchaseOrder:
        permissions.require(actor.role, "compras.ver")
        with self._uow() as uow:
            order = self._must_get(uow, order_id)
            s = uow.suppliers.get(order.supplier_id)
            order.supplier_name = s.name if s else None
            return order

    def receipts(self, actor: User, order_id: int) -> list[GoodsReceipt]:
        permissions.require(actor.role, "compras.ver")
        with self._uow() as uow:
            return uow.purchases.list_receipts(order_id)

    def compare_prices(self, actor: User, product_id: int) -> list[SupplierPrice]:
        """Último precio de un material en cada proveedor, sin IVA, del más barato al más caro."""
        permissions.require(actor.role, "compras.ver")
        with self._uow() as uow:
            return uow.purchases.latest_prices(product_id)

    # ---------- borradores ----------
    def save_draft(self, actor: User, order: PurchaseOrder) -> int:
        permissions.require(actor.role, "compras.editar")
        order = replace(order, order_date=order.order_date or self._today())
        clean = clean_order(order)
        with self._uow() as uow:
            self._check_supplier(uow, clean.supplier_id)
            self._check_products(uow, clean)
            if clean.id is None:
                clean = replace(clean, created_by=actor.id)
                new_id = uow.purchases.insert(clean)
                uow.audit.log(actor.id, "compra_borrador_alta", "purchase_orders", new_id)
                return new_id
            current = self._lock(uow, clean.id)
            if current.status != "borrador":
                raise ConflictError("Solo se pueden modificar pedidos en borrador.")
            uow.purchases.replace_draft(clean)
            uow.audit.log(actor.id, "compra_borrador_edicion", "purchase_orders", clean.id,
                          changes=diff(current, clean, ("supplier_id", "subtotal", "vat_total",
                                                        "total", "notes")))
            return clean.id

    def delete_draft(self, actor: User, order_id: int) -> None:
        permissions.require(actor.role, "compras.editar")
        with self._uow() as uow:
            order = self._lock(uow, order_id)
            if order.status != "borrador":
                raise ConflictError("Solo se pueden eliminar borradores.")
            uow.purchases.delete_draft(order_id)
            uow.audit.log(actor.id, "compra_borrador_baja", "purchase_orders", order_id)

    # ---------- envío ----------
    def send(self, actor: User, order_id: int) -> PurchaseOrder:
        """Asigna el número definitivo y deja el pedido listo para recibir."""
        permissions.require(actor.role, "compras.editar")
        with self._uow() as uow:
            order = self._lock(uow, order_id)
            if order.status != "borrador":
                raise ConflictError("Solo se pueden enviar pedidos en borrador.")
            if not order.lines:
                raise ValidationError("El pedido no tiene líneas.")
            self._check_supplier(uow, order.supplier_id)
            self._check_products(uow, order)
            year = self._today().year
            n = uow.series.next_number(SERIES, year)
            number = f"{SERIES}-{year}-{n:04d}"
            uow.purchases.set_sent(order_id, number)
            uow.audit.log(actor.id, "compra_envio", "purchase_orders", order_id,
                          f"{number} total={order.total}")
            return uow.purchases.get(order_id)

    # ---------- recepción ----------
    def receive(self, actor: User, order_id: int, quantities: dict[int, object],
                notes: str | None = None) -> int:
        """Recibe mercancía. `quantities`: id de línea -> cantidad recibida ahora.
        Devuelve el id de la recepción."""
        permissions.require(actor.role, "compras.editar")
        notes = (notes or "").strip() or None
        if notes and len(notes) > 200:
            raise ValidationError("Las observaciones no pueden superar los 200 caracteres.")
        with self._uow() as uow:
            order = self._lock(uow, order_id)
            if order.status not in ("enviado", "parcial"):
                raise ConflictError("Solo se puede recibir mercancía de pedidos enviados o "
                                    "parcialmente recibidos.")
            by_id = {ln.id: ln for ln in order.lines}
            to_receive: list[tuple] = []
            for line_id, raw in quantities.items():
                ln = by_id.get(line_id)
                if ln is None:
                    raise ValidationError("Una de las líneas no pertenece a este pedido.")
                q = parse_quantity(raw, f"La cantidad de «{ln.product_name}»")
                if q < 0:
                    raise ValidationError("La cantidad recibida no puede ser negativa.")
                if q == 0:
                    continue
                if q > ln.pending:
                    raise ConflictError(
                        f"La cantidad recibida de «{ln.product_name}» ({q:.3f}) supera lo "
                        f"pendiente ({ln.pending:.3f}).")
                to_receive.append((ln, q))
            if not to_receive:
                raise ValidationError("Indique la cantidad recibida de al menos una línea.")

            receipt_id = uow.purchases.add_receipt(order_id, actor.id, notes)
            received = {ln.id: ln.received_qty for ln in order.lines}
            for ln, q in sorted(to_receive, key=lambda t: (t[0].product_id, t[0].id)):
                uow.purchases.add_receipt_line(receipt_id, ln.id, q)
                apply_movement(uow, actor.id, ln.product_id, "entrada", q,
                               reason=f"Recepción {order.number}", unit_cost=ln.unit_cost,
                               ref_type="recepcion", ref_id=receipt_id, allow_inactive=True)
                product = uow.products.get(ln.product_id)
                if product.cost_price != ln.unit_cost:               # último coste de compra
                    uow.products.set_cost(ln.product_id, ln.unit_cost)
                    uow.audit.log(actor.id, "producto_coste", "products", ln.product_id,
                                  f"Recepción {order.number}",
                                  changes=diff(product, replace(product, cost_price=ln.unit_cost),
                                               ("cost_price",)))
                received[ln.id] += q
            complete = all(received[ln.id] >= ln.quantity for ln in order.lines)
            supplier = uow.suppliers.get(order.supplier_id)
            due = add_days(self._today(), supplier.payment_terms_days) if supplier else None
            uow.purchases.set_received(order_id, "recibido" if complete else "parcial",
                                       received_value(order.lines, received), due)
            uow.audit.log(actor.id, "compra_recepcion", "purchase_orders", order_id,
                          f"{order.number} recepcion={receipt_id}")
            return receipt_id

    def close_partial(self, actor: User, order_id: int) -> None:
        """Da por recibido un pedido parcial (el proveedor no enviará el resto)."""
        permissions.require(actor.role, "compras.editar")
        with self._uow() as uow:
            order = self._lock(uow, order_id)
            if order.status != "parcial":
                raise ConflictError("Solo se puede cerrar un pedido parcialmente recibido.")
            uow.purchases.set_status(order_id, "recibido")
            uow.audit.log(actor.id, "compra_cierre_parcial", "purchase_orders", order_id,
                          order.number)

    def cancel(self, actor: User, order_id: int) -> None:
        permissions.require(actor.role, "compras.editar")
        with self._uow() as uow:
            order = self._lock(uow, order_id)
            if order.status != "enviado":
                raise ConflictError("Solo se puede cancelar un pedido enviado sin recepciones "
                                    "(los borradores se eliminan).")
            uow.purchases.set_status(order_id, "cancelado")
            uow.audit.log(actor.id, "compra_cancelacion", "purchase_orders", order_id,
                          order.number)

    def set_supplier_invoice(self, actor: User, order_id: int, ref: str | None,
                             due_date: date | None = None) -> None:
        """Registra la factura del proveedor y/o el vencimiento para cuentas a pagar."""
        permissions.require(actor.role, "compras.editar")
        ref = (ref or "").strip() or None
        if ref and len(ref) > 40:
            raise ValidationError("La referencia de factura no puede superar los 40 caracteres.")
        with self._uow() as uow:
            order = self._lock(uow, order_id)
            if order.status not in ("parcial", "recibido"):
                raise ConflictError("Solo se puede registrar factura de un pedido con mercancía "
                                    "recibida.")
            uow.purchases.set_supplier_invoice(order_id, ref, due_date or order.due_date)
            uow.audit.log(actor.id, "compra_factura_proveedor", "purchase_orders", order_id, ref)

    # ---------- utilidades ----------
    @staticmethod
    def _check_supplier(uow, supplier_id: int) -> None:
        s = uow.suppliers.get(supplier_id)
        if s is None:
            raise ValidationError("El proveedor seleccionado no existe.")
        if not s.active:
            raise ConflictError(f"El proveedor «{s.name}» está dado de baja.")

    @staticmethod
    def _check_products(uow, order: PurchaseOrder) -> None:
        for i, ln in enumerate(order.lines, start=1):
            p = uow.products.get(ln.product_id)
            if p is None:
                raise ValidationError(f"Línea {i}: el producto no existe.")
            if p.kind != "producto":
                raise ValidationError(f"Línea {i}: «{p.name}» es un servicio y no se compra.")
            if not p.active:
                raise ConflictError(f"Línea {i}: «{p.name}» está dado de baja.")

    @staticmethod
    def _must_get(uow, order_id: int) -> PurchaseOrder:
        o = uow.purchases.get(order_id)
        if o is None:
            raise NotFoundError("El pedido no existe.")
        return o

    @staticmethod
    def _lock(uow, order_id: int) -> PurchaseOrder:
        o = uow.purchases.get(order_id, for_update=True)
        if o is None:
            raise NotFoundError("El pedido no existe.")
        return o
