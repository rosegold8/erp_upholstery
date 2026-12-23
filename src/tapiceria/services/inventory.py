"""Inventario: entradas, salidas, ajustes, historial y alertas de stock bajo.

`apply_movement` es la única vía para cambiar el stock. Los demás módulos (ventas,
compras) la llaman dentro de SU transacción para que factura/recepción y stock sean atómicos.
"""
from __future__ import annotations

from dataclasses import replace
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from typing import Callable

from ..core import permissions
from ..core.errors import ConflictError, NotFoundError, ReservedStockError, ValidationError
from ..core.models import User
from ..domain.changes import diff
from ..domain.product import Product
from ..domain.rolls import (Cut, CutResult, Lot, Reservation, clean_lot, cut_lot, metres, number, order_needs,
                            pick_lots, MAX_M)
from ..domain.stock import (StockMovement, check_resulting_stock, movement_delta,
                            parse_quantity)


def apply_movement(uow, user_id: int, product_id: int, movement_type: str, quantity,
                   *, reason: str | None = None, unit_cost=None, ref_type: str | None = None,
                   ref_id: int | None = None, allow_inactive: bool = False,
                   lot_id: int | None = None, new_lot: Lot | None = None) -> Decimal:
    """Registra un movimiento y actualiza el stock. Devuelve el stock resultante.
    Debe ejecutarse dentro de una transacción abierta (`with uow`).

    Si la tela se guarda por rollos, reparte el movimiento entre ellos. Una entrada crea un rollo (con los datos
    de `new_lot`); una salida sale de `lot_id` o, si no se indica, de los que elija `pick_lots`; y un ajuste es
    siempre de un rollo concreto, contado en metros de existencias."""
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
    if product.by_roll:
        for lot, delta in _lot_deltas(uow, product, movement_type, quantity, lot_id, new_lot):
            uow.stock.add_movement(product_id, movement_type, delta, cost, reason, ref_type, ref_id, user_id, lot.id)
            uow.rolls.update(lot.after(delta))
            uow.stock.apply_delta(product_id, delta)
            product.stock += delta
        return product.stock
    if lot_id is not None:
        raise ConflictError(f"«{product.name}» no se guarda por rollos.")
    delta = movement_delta(movement_type, quantity, product.stock)
    allow_negative = uow.settings.get("allow_negative_stock", "0") == "1"
    new_stock = check_resulting_stock(product.stock, delta, allow_negative, product.name)
    uow.stock.add_movement(product_id, movement_type, delta, cost, reason, ref_type, ref_id,
                           user_id)
    uow.stock.apply_delta(product_id, delta)
    return new_stock


def _lot_deltas(uow, product: Product, movement_type: str, quantity, lot_id: int | None,
                new_lot: Lot | None) -> list[tuple[Lot, Decimal]]:
    """Rollos que cambian y cuánto. El producto ya está bloqueado."""
    if movement_type == "entrada" and lot_id is None:
        delta = movement_delta(movement_type, quantity, product.stock)
        lot = clean_lot(replace(new_lot or Lot(width_cm=product.usable_width_cm), product_id=product.id, kind="rollo",
                                length_m=Decimal(0), quantity=Decimal(0), id=None))
        return [(replace(lot, id=uow.rolls.insert(lot)), delta)]
    if lot_id is not None:
        lot = uow.rolls.get(lot_id)
        if lot is None or lot.product_id != product.id:
            raise NotFoundError("El rollo no existe o es de otra tela. Actualice la lista.")
        return [(lot, movement_delta(movement_type, quantity, lot.quantity))]
    if movement_type == "ajuste":
        raise ConflictError(f"«{product.name}» se guarda por rollos. Recuente cada uno en la pestaña «Rollos y "
                            "retales» de Inventario.")
    needed = -movement_delta(movement_type, quantity, product.stock)
    return [(lot, -q) for lot, q in pick_lots(uow.rolls.of_product(product.id), needed, product.name)]


# ---------- reservas: las llama Ventas dentro de su transacción ----------
def reserve_order(uow, order) -> None:
    """Reserva el material de un pedido, aunque no haya bastante: así se ve lo que falta comprar."""
    estimates = {ln.estimate_id: uow.estimates.get(ln.estimate_id) for ln in order.lines if ln.estimate_id}
    ids = {ln.product_id for ln in order.lines} | {c.product_id for e in estimates.values() for c in e.components}
    products = {i: uow.products.get(i) for i in sorted(ids - {None})}
    for (product_id, on_invoice), quantity in sorted(order_needs(order.lines, estimates, products).items()):
        uow.rolls.reserve(Reservation(order.id, product_id, on_invoice, quantity))


def release_order(uow, order_id: int) -> None:
    uow.rolls.release(order_id)


def check_reserved(uow, product: Product, quantity: Decimal, order_id: int | None = None) -> None:
    """Avisa si una salida gasta lo que está reservado para otros pedidos."""
    others = [r for r in uow.rolls.reservations(product.id) if r.sales_document_id != order_id]
    reserved = sum((r.quantity for r in others), Decimal(0))
    if reserved and quantity > product.stock - reserved:
        orders = ", ".join(sorted({r.order_number for r in others}))
        free = metres(max(product.stock - reserved, Decimal(0)))[:-1] + product.unit
        raise ReservedStockError(f"Parte de «{product.name}» está reservada para {orders}. Libres quedan {free}.")


class InventoryService:
    def __init__(self, uow_factory: Callable):
        self._uow = uow_factory

    # ---------- operaciones ----------
    def register_entry(self, actor: User, product_id: int, quantity, reason: str | None = None,
                       unit_cost=None, lot: Lot | None = None) -> Decimal:
        permissions.require(actor.role, "stock.editar")
        with self._uow() as uow:
            new = apply_movement(uow, actor.id, product_id, "entrada", quantity,
                                 reason=reason, unit_cost=unit_cost, ref_type="manual", new_lot=lot)
            uow.audit.log(actor.id, "stock_entrada", "products", product_id, str(quantity))
        return new

    def register_exit(self, actor: User, product_id: int, quantity,
                      reason: str | None = None, use_reserved: bool = False) -> Decimal:
        """Con `use_reserved` se acepta gastar material reservado para pedidos."""
        permissions.require(actor.role, "stock.editar")
        with self._uow() as uow:
            product = uow.products.get(product_id, for_update=True)
            if product and not use_reserved:
                check_reserved(uow, product, parse_quantity(quantity))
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

    # ---------- rollos y retales ----------
    def lots(self, actor: User, text: str = "", kind: str | None = None, include_empty: bool = False) -> list[Lot]:
        permissions.require(actor.role, "stock.ver")
        with self._uow() as uow:
            return uow.rolls.search(text, kind, include_empty)

    def reservations(self, actor: User, product_id: int | None = None) -> list[Reservation]:
        permissions.require(actor.role, "stock.ver")
        with self._uow() as uow:
            return uow.rolls.reservations(product_id)

    @staticmethod
    def _lock_lot(uow, lot_id: int) -> tuple[Lot, Product]:
        lot = uow.rolls.get(lot_id)
        if lot is None:
            raise NotFoundError("El rollo no existe. Actualice la lista.")
        product = uow.products.get(lot.product_id, for_update=True)     # desde aquí nadie más cambia sus rollos
        return uow.rolls.get(lot_id), product

    def cut(self, actor: User, lot_id: int, cut: Cut, order_id: int | None = None, reason: str = "",
            use_reserved: bool = False) -> CutResult:
        """Corta de un rollo o retal. Lo gastado y la merma salen de las existencias; el retal sigue en ellas.
        Con `order_id`, lo que sale se descuenta de lo reservado para los trabajos de ese pedido."""
        permissions.require(actor.role, "stock.editar")
        with self._uow() as uow:
            lot, product = self._lock_lot(uow, lot_id)
            result = cut_lot(lot, cut)
            out = result.used + result.waste
            mine = None
            if order_id is not None:
                mine = next((r for r in uow.rolls.reservations(product.id)
                             if r.sales_document_id == order_id and not r.on_invoice), None)
                if mine is None:
                    raise ConflictError(f"Ese pedido no tiene «{product.name}» reservada para trabajos. Elija otro o corte "
                                        "sin indicar pedido.")
            if not use_reserved:
                check_reserved(uow, product, out, order_id)
            text = (reason or "").strip() or (f"Corte para {mine.order_number}" if mine else "Corte")
            ref = dict(ref_type="venta", ref_id=order_id) if mine else dict(ref_type="corte", ref_id=lot.id)
            for quantity, why in ((result.used, text), (result.waste, f"Merma. {text}"[:200])):
                if quantity:
                    apply_movement(uow, actor.id, product.id, "salida", quantity, reason=why, lot_id=lot.id,
                                   allow_inactive=True, **ref)
            if result.remnant:
                result = replace(result, remnant=self._split(uow, uow.rolls.get(lot.id), result.remnant))
            if mine:
                uow.rolls.set_reserved(mine, mine.quantity - out)
            uow.audit.log(actor.id, "tela_corte", "stock_lots", lot.id,
                          f"{lot.code} gastado={result.used} merma={result.waste}"
                          + (f" retal={result.remnant.code}" if result.remnant else ""))
            return result

    @staticmethod
    def _split(uow, lot: Lot, part: Lot) -> Lot:
        """Pasa parte de un rollo a otro. No cambia las existencias de la tela."""
        uow.rolls.update(lot.after(-part.quantity))
        return replace(part, id=uow.rolls.insert(part))

    def split(self, actor: User, lot_id: int, length, location: str = "", supplier_lot: str | None = None) -> Lot:
        """Separa unos metros en otro rollo; por ejemplo, si una entrada venía en dos."""
        permissions.require(actor.role, "stock.editar")
        with self._uow() as uow:
            lot, _ = self._lock_lot(uow, lot_id)
            length = number(length, "Metros del rollo nuevo", "0.001", MAX_M)
            if length >= lot.length_m:
                raise ConflictError(f"{lot.code} tiene {metres(lot.length_m)}: el rollo nuevo debe llevar menos.")
            part = clean_lot(replace(lot, id=None, parent_id=lot.id, length_m=length, quantity=lot.counted(length),
                                     location=location or lot.location,
                                     supplier_lot=lot.supplier_lot if supplier_lot is None else supplier_lot))
            new = self._split(uow, lot, part)
            uow.audit.log(actor.id, "rollo_division", "stock_lots", lot.id, f"{lot.code} → {new.code} {new.quantity} m")
            return new

    def edit_lot(self, actor: User, lot_id: int, supplier_lot: str, location: str, width_cm, kind: str) -> None:
        permissions.require(actor.role, "stock.editar")
        with self._uow() as uow:
            lot, _ = self._lock_lot(uow, lot_id)
            new = clean_lot(replace(lot, supplier_lot=supplier_lot, location=location, width_cm=width_cm, kind=kind))
            changes = diff(lot, new, ("supplier_lot", "location", "width_cm", "kind"))
            if changes:
                uow.rolls.update(new)
                uow.audit.log(actor.id, "rollo_edicion", "stock_lots", lot.id, lot.code, changes=changes)

    def count_lot(self, actor: User, lot_id: int, length, reason: str) -> Decimal:
        """Recuento de un rollo o retal: fija su largo real."""
        permissions.require(actor.role, "stock.editar")
        with self._uow() as uow:
            lot, product = self._lock_lot(uow, lot_id)
            length = number(length, "Metros contados", "0.001", MAX_M, zero=True)
            if not lot.length_m and lot.kind == "retal":
                raise ConflictError(f"{lot.code} ya se gastó. Si tiene otro retal, regístrelo al cortar.")
            counted = lot.counted(length) if lot.length_m else length
            new = apply_movement(uow, actor.id, product.id, "ajuste", counted, reason=reason, ref_type="manual",
                                 lot_id=lot.id, allow_inactive=True)
            uow.audit.log(actor.id, "stock_ajuste", "stock_lots", lot.id, f"{lot.code} contado={length} motivo={reason}")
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
