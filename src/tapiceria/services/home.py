"""Pantalla de Inicio. Las cifras las dan los mismos servicios que llenan cada pantalla, para que coincidan."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from typing import Callable

from ..core import permissions
from ..core.models import User
from ..domain.accounting import OpenItem
from ..domain.home import EVENTS, Event
from ..domain.product import Product
from ..domain.sales import SalesDocument
from ..domain.work import WorkOrder
from .accounting import AccountingService
from .base import Service
from .inventory import InventoryService
from .sales import SalesService
from .work_orders import WorkOrdersService


@dataclass(frozen=True)
class Overview:
    """None: la persona no tiene permiso para verlo."""
    now: datetime
    works: list[WorkOrder] | None              # en el taller, el más urgente primero
    receivable: list[OpenItem] | None
    low_stock: list[Product] | None
    quotes: list[SalesDocument] | None         # sin respuesta
    events: list[Event]                        # de hoy

    @property
    def today(self) -> date:
        return self.now.date()

    @property
    def due_soon(self) -> list[WorkOrder]:
        return [w for w in self.works or () if w.is_due_soon(self.today)]


class HomeService(Service):
    EVENTS_SHOWN = 5

    def __init__(self, uow_factory: Callable, now: Callable[[], datetime] = datetime.now):
        super().__init__(uow_factory)
        self._now = now
        today = lambda: now().date()
        self._work, self._stock = WorkOrdersService(uow_factory, now), InventoryService(uow_factory)
        self._accounts, self._sales = AccountingService(uow_factory, today), SalesService(uow_factory, today)

    def overview(self, actor: User) -> Overview:
        def allowed(permission: str, read: Callable):
            return read() if permissions.can(actor.role, permission) else None

        now = self._now()
        with self._tx(actor, "inicio.ver") as uow:
            events = uow.audit.events(now.date(), [a for a, p in EVENTS.items() if permissions.can(actor.role, p)],
                                      self.EVENTS_SHOWN)
        return Overview(
            now, allowed("trabajos.ver", lambda: self._work.search(actor, status="abierta")),
            allowed("contabilidad.ver", lambda: self._accounts.open_invoices(actor)),
            allowed("stock.ver", lambda: self._stock.low_stock_alerts(actor)),
            allowed("ventas.ver", lambda: self._sales.unanswered_quotes(actor)[1]), events)
