"""Inventario: entradas, salidas, ajustes, historial y alertas de stock bajo.

`apply_movement` es la única vía para cambiar el stock. Los demás módulos (ventas,
compras) la llaman dentro de SU transacción para que factura/recepción y stock sean atómicos.
"""
from __future__ import annotations

from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from typing import Callable

from ..core import permissions
from ..core.errors import ConflictError, NotFoundError, ValidationError
from ..core.models import User
from ..domain.product import Product
from ..domain.stock import (StockMovement, check_resulting_stock, movement_delta,
                            parse_quantity)


def apply_movement(uow, user_id: int, product_id: int, movement_type: str, quantity,
                   *, reason: str | None = None, unit_cost=None, ref_type: str | None = None,
                   ref_id: int | None = None, allow_inactive: bool = False) -> Decimal:
    """Registra un movimiento y actualiza el stock. Devuelve el stock resultante.
    Debe ejecutarse dentro de una transacción abierta (`with uow`)."""
    product = uow.products.get(product_id, for_update=True)  # bloquea la fila: sin carreras
    if product is None:
        raise NotFoundError("El producto no existe.")
    if product.kind != "producto":
        raise ConflictError(f"«{product.name}» es un servicio y no tiene stock.")
    if not product.active and not allow_inactive:
        raise ConflictError(f"«{product.name}» está dado de baja.")
    reason = (reason or "").strip() or None
    if reason and len(reason) > 200:
        raise ValidationError("El motivo no puede superar los 200 caracteres.")
    if movement_type == "ajuste" and not reason:
        raise ValidationError("Indique el motivo del ajuste.")
    cost = None
    if unit_cost is not None:
        cost = parse_quantity(unit_cost, "El coste unitario").quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP)
        if cost < 0:
            raise ValidationError("El coste unitario no puede ser negativo.")
    delta = movement_delta(movement_type, quantity, product.stock)
    allow_negative = uow.settings.get("allow_negative_stock", "0") == "1"
    new_stock = check_resulting_stock(product.stock, delta, allow_negative, product.name)
    uow.stock.add_movement(product_id, movement_type, delta, cost, reason, ref_type, ref_id,
                           user_id)
    uow.stock.apply_delta(product_id, delta)
    return new_stock


class InventoryService:
    def __init__(self, uow_factory: Callable):
        self._uow = uow_factory

    # ---------- operaciones ----------
    def register_entry(self, actor: User, product_id: int, quantity, reason: str | None = None,
                       unit_cost=None) -> Decimal:
        permissions.require(actor.role, "stock.editar")
        with self._uow() as uow:
            new = apply_movement(uow, actor.id, product_id, "entrada", quantity,
                                 reason=reason, unit_cost=unit_cost, ref_type="manual")
            uow.audit.log(actor.id, "stock_entrada", "products", product_id, str(quantity))
        return new

    def register_exit(self, actor: User, product_id: int, quantity,
                      reason: str | None = None) -> Decimal:
        permissions.require(actor.role, "stock.editar")
        with self._uow() as uow:
            new = apply_movement(uow, actor.id, product_id, "salida", quantity,
                                 reason=reason, ref_type="manual")
            uow.audit.log(actor.id, "stock_salida", "products", product_id, str(quantity))
        return new

    def adjust_to_count(self, actor: User, product_id: int, counted, reason: str) -> Decimal:
        """Ajuste de inventario: fija el stock al valor realmente contado."""
        permissions.require(actor.role, "stock.editar")
        with self._uow() as uow:
            new = apply_movement(uow, actor.id, product_id, "ajuste", counted,
                                 reason=reason, ref_type="manual")
            uow.audit.log(actor.id, "stock_ajuste", "products", product_id,
                          f"contado={counted} motivo={reason}")
        return new

    # ---------- consultas ----------
    def stock_list(self, actor: User, text: str = "", category_id: int | None = None,
                   low_stock_only: bool = False) -> list[Product]:
        permissions.require(actor.role, "stock.ver")
        with self._uow() as uow:
            products = uow.products.search(text, category_id, False, low_stock_only)
        return [p for p in products if p.kind == "producto"]

    def low_stock_alerts(self, actor: User) -> list[Product]:
        """Productos en o bajo su stock mínimo, los más urgentes (mayor faltante) primero."""
        items = self.stock_list(actor, low_stock_only=True)
        return sorted(items, key=lambda p: p.stock - p.min_stock)

    def movements(self, actor: User, product_id: int | None = None,
                  movement_type: str | None = None, date_from: date | None = None,
                  date_to: date | None = None, limit: int = 500) -> list[StockMovement]:
        permissions.require(actor.role, "stock.ver")
        with self._uow() as uow:
            return uow.stock.list_movements(product_id, movement_type, date_from, date_to, limit)
