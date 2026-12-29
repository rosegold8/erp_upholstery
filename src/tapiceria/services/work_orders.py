"""Órdenes de trabajo: una por cada trabajo de un pedido emitido.

Se crean solas al emitir el pedido, para las líneas con cálculo de tapicería o con mueble. El material que se
gasta sale de las existencias en ese momento y no vuelve a salir al facturar. Los tiempos sirven para conocer
el coste real; el precio no depende de ellos.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import date, datetime
from decimal import Decimal
from typing import Callable

from ..core import permissions
from ..core.errors import ConflictError, NotFoundError, PermissionDenied, ValidationError
from ..core.models import User
from ..domain.changes import diff
from ..domain.estimates import Component
from ..domain.product import Product
from ..domain.rolls import Cut, Lot, Reservation
from ..domain.stock import parse_quantity
from ..domain.work import (ORDER, STAGES, Material, StageMark, TimeEntry, WorkOrder, clean_minutes, clean_reason,
                           elapsed_minutes, hours, require_open, split_taken)
from .base import Service
from .inventory import apply_movement, check_reserved, cut_from_lot


# ---------- las llama Ventas dentro de su transacción ----------
def open_work_orders(uow, order) -> None:
    """Al emitir un pedido: una orden por cada línea de trabajo."""
    for ln in order.lines:
        if ln.estimate_id or ln.furniture_id:
            uow.work.insert(order.id, ln.id)


def cancel_work_orders(uow, order_id: int, now: datetime) -> None:
    for w in uow.work.of_document(order_id):
        uow.work.lock(w.id)                  # quien esté terminando una fase acaba antes
        if uow.work.get(w.id).status == "abierta":
            _stop_all(uow, w.id, now)
            uow.work.set_status(w.id, "anulada")


def _stop(uow, t: TimeEntry, now: datetime) -> TimeEntry:
    minutes = elapsed_minutes(t.started_at, now)
    uow.work.set_minutes(t.id, minutes)
    return replace(t, minutes=minutes)


def _stop_all(uow, order_id: int, now: datetime) -> None:
    for t in uow.work.times(order_id):
        if t.minutes is None:
            _stop(uow, t, now)


@dataclass(frozen=True)
class WorkDetail:
    order: WorkOrder
    times: list[TimeEntry]
    materials: list[Material]
    planned: tuple[Component, ...]            # lo presupuestado


class WorkOrdersService(Service):
    def __init__(self, uow_factory: Callable, now: Callable[[], datetime] = datetime.now):
        super().__init__(uow_factory)
        self._clock = now

    def _now(self) -> datetime:
        return self._clock().replace(microsecond=0)

    # ---------- consultas ----------
    def today(self) -> date:
        return self._clock().date()

    def search(self, actor: User, text: str = "", status: str | None = None) -> list[WorkOrder]:
        """Primero las de fecha prometida más próxima."""
        with self._tx(actor, "trabajos.ver") as uow:
            return uow.work.search(text, status)

    def board(self, actor: User, text: str = "", late_only: bool = False,
              soon_only: bool = False) -> dict[str, list[WorkOrder]]:
        """Órdenes abiertas, por la fase en la que están."""
        out: dict[str, list[WorkOrder]] = {s: [] for s in ORDER}
        for w in self.search(actor, text, "abierta"):
            if (not late_only or w.is_late(self.today())) and (not soon_only or w.is_due_soon(self.today())):
                out[w.stage].append(w)
        return out

    def detail(self, actor: User, order_id: int) -> WorkDetail:
        with self._tx(actor, "trabajos.ver") as uow:
            w = self._get(uow, order_id)
            e = uow.estimates.get(w.estimate_id) if w.estimate_id else None
            return WorkDetail(w, uow.work.times(w.id), uow.work.materials(w.id), e.components if e else ())

    def running(self, actor: User) -> tuple[TimeEntry, WorkOrder] | None:
        """Contador en marcha de esta persona."""
        with self._tx(actor, "trabajos.ver") as uow:
            t = uow.work.running(actor.id)
            return (t, self._get(uow, t.work_order_id)) if t else None

    # ---------- ficha y fases ----------
    def update(self, actor: User, order_id: int, promised_on: date | None, notes: str) -> None:
        notes = (notes or "").strip()
        if len(notes) > 5000:
            raise ValidationError("Las notas no pueden superar los 5000 caracteres.")
        with self._editing(actor) as uow:
            w = self._lock(uow, order_id)
            changes = diff(w, replace(w, promised_on=promised_on, notes=notes), ("promised_on", "notes"))
            if changes:
                uow.work.update(w.id, promised_on, notes)
                uow.audit.log(actor.id, "orden_edicion", "work_orders", w.id, w.code, changes=changes)

    def finish_stage(self, actor: User, order_id: int, stage: str, skip_reason: str | None = None) -> WorkOrder:
        """Termina la fase actual o, con motivo, la omite. Al terminar la entrega, la orden queda entregada."""
        skipped = skip_reason is not None
        reason = clean_reason(skip_reason, "Indique por qué se omite la fase") if skipped else ""
        with self._editing(actor) as uow:
            w = self._lock(uow, order_id)
            require_open(w)
            if stage != w.stage:
                raise ConflictError(f"{w.code} está en la fase «{STAGES[w.stage]}». Vuelva a abrir la orden.")
            if skipped and stage == "entrega":
                raise ConflictError("La entrega no se puede omitir. Si el trabajo no se va a hacer, anule el pedido.")
            now = self._now()
            for t in uow.work.times(w.id):
                if t.minutes is None and (t.stage == stage or stage == "entrega"):
                    _stop(uow, t, now)
            uow.work.close_stage(w.id, StageMark(stage, skipped, reason, now), actor.id)
            if stage == "entrega":
                uow.work.set_status(w.id, "entregada", now.date())
            uow.audit.log(actor.id, "orden_fase_omitida" if skipped else "orden_fase", "work_orders", w.id,
                          f"{w.code} {STAGES[stage]}" + (f": {reason}" if reason else ""))
            return self._get(uow, w.id)

    def reopen_stage(self, actor: User, order_id: int) -> WorkOrder:
        """Vuelve a la fase anterior. También reabre una orden entregada."""
        with self._editing(actor) as uow:
            w = self._lock(uow, order_id)
            if w.status == "anulada":
                require_open(w)
            done = [s for s in ORDER if s in w.marks]
            if not done:
                raise ConflictError("La orden está en su primera fase.")
            uow.work.reopen_stage(w.id, done[-1])
            if w.status == "entregada":
                uow.work.set_status(w.id, "abierta")
            uow.audit.log(actor.id, "orden_fase_reabierta", "work_orders", w.id, f"{w.code} {STAGES[done[-1]]}")
            return self._get(uow, w.id)

    # ---------- tiempos ----------
    def start_timer(self, actor: User, order_id: int, stage: str) -> TimeEntry | None:
        """Pone en marcha el contador. Si esta persona tenía otro, lo detiene y lo devuelve."""
        with self._editing(actor) as uow:
            uow.users.get_by_id(actor.id, for_update=True)         # un solo contador por persona
            w = self._lock(uow, order_id)
            require_open(w)
            self._check_stage(w, stage)
            now, previous = self._now(), uow.work.running(actor.id)
            if previous and (previous.work_order_id, previous.stage) == (w.id, stage):
                raise ConflictError("El contador de esta fase ya está en marcha.")
            stopped = _stop(uow, previous, now) if previous else None
            uow.work.insert_time(TimeEntry(w.id, stage, actor.id, now))
            return stopped

    def stop_timer(self, actor: User) -> TimeEntry:
        with self._editing(actor) as uow:
            uow.users.get_by_id(actor.id, for_update=True)
            t = uow.work.running(actor.id)
            if t is None:
                raise ConflictError("No tiene ningún contador en marcha.")
            return _stop(uow, t, self._now())

    def add_time(self, actor: User, order_id: int, stage: str, day: date, minutes: int, reason: str) -> None:
        """Tiempo que no se midió con el contador."""
        reason, minutes = clean_reason(reason, "Indique por qué lo anota a mano"), clean_minutes(minutes)
        if day > self.today():
            raise ValidationError("La fecha no puede ser futura.")
        with self._editing(actor) as uow:
            w = self._lock(uow, order_id)
            if w.status == "anulada":
                require_open(w)
            self._check_stage(w, stage)
            uow.work.insert_time(TimeEntry(w.id, stage, actor.id, datetime.combine(day, datetime.min.time()), minutes, reason))
            uow.audit.log(actor.id, "orden_tiempo_manual", "work_orders", w.id,
                          f"{w.code} {STAGES[stage]} {hours(minutes)}: {reason}")

    def correct_time(self, actor: User, entry_id: int, minutes: int, reason: str) -> None:
        reason, minutes = clean_reason(reason, "Indique el motivo de la corrección"), clean_minutes(minutes)
        with self._editing(actor) as uow:
            t = uow.work.time(entry_id)
            if t is None:
                raise NotFoundError("Ese tiempo ya no existe. Vuelva a abrir la orden.")
            self._lock(uow, t.work_order_id)
            t = uow.work.time(entry_id)
            if t.user_id != actor.id and actor.role != permissions.ADMIN:
                raise PermissionDenied("Solo puede corregir sus tiempos. Los de otra persona los corrige un administrador.")
            if t.minutes is None:
                raise ConflictError("El contador está en marcha. Deténgalo antes de corregirlo.")
            uow.work.set_minutes(t.id, minutes, reason)
            uow.audit.log(actor.id, "orden_tiempo_correccion", "work_orders", t.work_order_id, reason,
                          changes={"minutes": [t.minutes, minutes]})

    # ---------- material ----------
    def stock_options(self, actor: User) -> tuple[list[Product], list[Lot]]:
        """Productos con existencias, y rollos y retales, para elegir qué se gasta."""
        with self._tx(actor, "stock.ver") as uow:
            return [p for p in uow.products.search() if p.kind == "producto"], uow.rolls.search()

    def use_material(self, actor: User, order_id: int, product_id: int, quantity=None, lot_id: int | None = None,
                     cut: Cut | None = None, use_reserved: bool = False) -> Material:
        """Gasta material en la orden. La tela por rollos necesita `lot_id` y `cut`; lo demás, `quantity`."""
        with self._tx(actor, "stock.editar", "trabajos.editar") as uow:
            order, w = self._lock_with_order(uow, order_id)
            if w.status == "anulada":
                require_open(w)
            product = uow.products.get(product_id, for_update=True)
            if product is None:
                raise NotFoundError("El producto no existe.")
            in_shop = self._used_in_shop(uow, order, product_id)
            if order.status == "facturado" and not in_shop and any(ln.product_id == product_id for ln in order.lines):
                raise ConflictError(f"«{product.name}» ya salió del almacén al facturar {order.full_number}. Si se ha gastado "
                                    "más, regístrelo como salida en Inventario.")
            reason = f"{w.code}, {w.order_number}"
            waste = Decimal(0)
            if product.by_roll:
                if lot_id is None or cut is None:
                    raise ValidationError(f"«{product.name}» se guarda por rollos. Elija de cuál la corta.")
                lot = uow.rolls.get(lot_id)
                if lot is None or lot.product_id != product_id:
                    raise ValidationError("El rollo elegido es de otra tela.")
                result = cut_from_lot(uow, actor, lot_id, cut, reason, use_reserved, order.id, "orden", w.id)
                quantity, waste = result.used + result.waste, result.waste
                if not quantity:
                    raise ValidationError("Todo lo cortado se guarda como retal: no se gasta nada. Para eso, use «Dividir…» "
                                          "en Inventario.")
            else:
                quantity = parse_quantity(quantity)
                if not use_reserved:
                    check_reserved(uow, product, quantity, w.sales_document_id)
                apply_movement(uow, actor.id, product_id, "salida", quantity, reason=reason, ref_type="orden",
                               ref_id=w.id, allow_inactive=True)
            shop, line = self._take_reserved(uow, order.id, product_id, quantity, in_shop)
            m = Material(w.id, product_id, quantity, product.cost_price, waste, lot_id if product.by_roll else None, shop, line)
            m = replace(m, id=uow.work.insert_material(m, actor.id))
            uow.audit.log(actor.id, "orden_material", "work_orders", w.id, f"{w.code} {product.name}: {quantity}")
            return m

    def return_material(self, actor: User, material_id: int) -> None:
        """Deshace un gasto: el material vuelve al almacén y, si el pedido sigue abierto, a su reserva."""
        with self._tx(actor, "stock.editar", "trabajos.editar") as uow:
            m = uow.work.material(material_id)
            if m is None:
                raise NotFoundError("Ese material ya no existe. Vuelva a abrir la orden.")
            order, w = self._lock_with_order(uow, m.work_order_id)
            m = uow.work.material(material_id)
            if m.returned:
                raise ConflictError("Este material ya se devolvió.")
            if m.from_line and order.status == "facturado":
                raise ConflictError(f"Este material ya está facturado en {order.full_number}. Para devolverlo, rectifique la "
                                    "factura.")
            apply_movement(uow, actor.id, m.product_id, "entrada", m.quantity, reason=f"Devolución de {w.code}",
                           ref_type="orden", ref_id=w.id, allow_inactive=True, lot_id=m.lot_id)
            uow.work.set_returned(m.id)
            if order.status == "emitido":
                held = {r.on_invoice: r for r in uow.rolls.reservations(m.product_id) if r.sales_document_id == order.id}
                for on_invoice, quantity in ((False, m.from_shop), (True, m.from_line)):
                    if quantity and on_invoice in held:
                        uow.rolls.set_reserved(held[on_invoice], held[on_invoice].quantity + quantity)
                    elif quantity:
                        uow.rolls.reserve(Reservation(order.id, m.product_id, on_invoice, quantity))
            uow.audit.log(actor.id, "orden_material_devuelto", "work_orders", w.id, f"{w.code} {m.product_name}: {m.quantity}")

    @staticmethod
    def _used_in_shop(uow, order, product_id: int) -> bool:
        """Si el pedido presupuestó ese material dentro de un trabajo. Entonces lo que se gasta es del trabajo,
        aunque el mismo producto se venda también en otra línea."""
        estimates = (uow.estimates.get(ln.estimate_id) for ln in order.lines if ln.estimate_id)
        return any(c.product_id == product_id for e in estimates for c in e.components)

    @staticmethod
    def _take_reserved(uow, document_id: int, product_id: int, quantity: Decimal,
                       in_shop: bool) -> tuple[Decimal, Decimal]:
        """Descuenta de las reservas del pedido lo gastado: (de los trabajos, de las líneas de venta)."""
        held = {r.on_invoice: r for r in uow.rolls.reservations(product_id) if r.sales_document_id == document_id}
        amount = lambda k: held[k].quantity if k in held else Decimal(0)  # noqa: E731
        taken = split_taken(quantity, amount(False), Decimal(0) if in_shop else amount(True))
        for on_invoice, q in zip((False, True), taken):
            if q:
                uow.rolls.set_reserved(held[on_invoice], held[on_invoice].quantity - q)
        return taken

    # ---------- utilidades ----------
    def _editing(self, actor: User):
        return self._tx(actor, "trabajos.editar")

    @staticmethod
    def _get(uow, order_id: int) -> WorkOrder:
        w = uow.work.get(order_id)
        if w is None:
            raise NotFoundError("La orden de trabajo no existe. Actualice el tablero.")
        return w

    def _lock(self, uow, order_id: int) -> WorkOrder:
        uow.work.lock(order_id)
        return self._get(uow, order_id)

    def _lock_with_order(self, uow, order_id: int):
        """(pedido, orden). El pedido se bloquea antes que la orden, igual que al anularlo o facturarlo."""
        order = uow.sales.get(self._get(uow, order_id).sales_document_id, for_update=True)
        return order, self._lock(uow, order_id)

    @staticmethod
    def _check_stage(w: WorkOrder, stage: str) -> None:
        if stage not in STAGES:
            raise ValidationError("Elija una fase de la lista.")
        if stage in w.marks and w.marks[stage].skipped:
            raise ConflictError(f"La fase «{STAGES[stage]}» se omitió en esta orden. Elija otra.")
