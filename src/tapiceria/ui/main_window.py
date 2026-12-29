"""Ventana principal: menú lateral filtrado por rol y área de trabajo."""
from __future__ import annotations

from decimal import Decimal
from typing import Callable

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QAction, QKeySequence
from PySide6.QtWidgets import (QLabel, QListWidget, QListWidgetItem, QMainWindow, QSplitter, QStackedWidget,
                               QVBoxLayout, QWidget)

from .. import __version__
from ..core import permissions
from ..core.branding import APP_NAME
from ..core.models import User
from ..services.accounting import AccountingService
from ..services.auth import AuthService
from ..services.backup import BackupService
from ..services.billing import BillingService
from ..services.catalog import CatalogService
from ..services.company import CompanyService
from ..services.estimates import EstimatesService
from ..services.expenses import ExpensesService
from ..services.furniture import FurnitureService
from ..services.home import HomeService
from ..services.inventory import InventoryService
from ..services.ledger import LedgerService
from ..services.parties import PartiesService
from ..services.purchases import PurchasesService
from ..services.reports import ReportsService
from ..services.sales import SalesService
from ..services.treasury import TreasuryService
from ..services.work_orders import WorkOrdersService
from . import theme
from .accounting_view import AccountingView
from .backup_view import BackupScheduler, BackupsView
from .company_view import CompanyView
from .expenses_view import ExpensesView
from .furniture_view import FurnitureView
from .inventory_view import InventoryView
from .header import Header
from .home_view import HomeView
from .ledger_view import LedgerView
from .login import ChangePasswordDialog
from .parties_view import PartiesView
from .products_view import ProductsView
from .purchases_view import PurchasesView
from .reports_view import ReportsView
from .sales_view import SalesView
from .treasury_view import TreasuryView
from .users_view import UsersView
from .work_view import WorkView


def _column(*widgets: QWidget) -> QWidget:
    w = QWidget()
    lay = QVBoxLayout(w)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(0)
    for x in widgets:
        lay.addWidget(x)
    return w


class MainWindow(QMainWindow):
    # primera sección de cada grupo del menú
    GROUPS = {"Inicio": "", "Clientes": "Encargos", "Productos": "Almacén y compras", "Gastos": "Dinero",
              "Datos de la empresa": "Ajustes"}

    def __init__(self, auth: AuthService, user: User, uow_factory,
                 backup_service: BackupService | None = None, backup_hours: int = 0):
        super().__init__()
        self._auth, self.user = auth, user
        self._skip_exit_backup = False
        self._scheduler = (BackupScheduler(backup_service, backup_hours, self)
                           if backup_service and backup_hours > 0 else None)
        self.setWindowTitle(f"{APP_NAME} {__version__}")
        self.resize(1100, 700)
        self.menu = QListWidget()
        self.menu.setObjectName("navigation")
        self.stack = QStackedWidget()
        group = shown = None
        for title, permission, build in self._sections(auth, user, uow_factory, backup_service, backup_hours):
            group = self.GROUPS.get(title, group)
            if not permissions.can(user.role, permission):
                continue
            if group and group != shown:
                head = QListWidgetItem(group)
                head.setFlags(Qt.ItemFlag.NoItemFlags)
                head.setSizeHint(QSize(0, 31))
                self.menu.addItem(head)
                shown = group
            item = QListWidgetItem(title)
            item.setData(Qt.ItemDataRole.UserRole, self.stack.count())
            item.setSizeHint(QSize(0, 28))
            self.menu.addItem(item)
            view = build()
            if isinstance(view, SalesView):
                view.summary_changed.connect(lambda text, v=view: self.stack.currentWidget() is v
                                             and self.header.set_summary(text))
            self.stack.addWidget(view)
        self.header = Header()
        self.title = self.header.title
        self.menu.currentItemChanged.connect(self._show_section)
        self.menu.setCurrentRow(0)
        brand = QLabel(APP_NAME)
        brand.setFont(theme.title_font())
        brand.setStyleSheet("font-size: 13pt;")
        brand.setContentsMargins(22, 16, 10, 8)
        side = _column(brand, self.menu)
        side.setObjectName("sidebar")
        side.setMinimumWidth(190)
        side.setMaximumWidth(240)
        split = QSplitter()
        split.addWidget(side)
        split.addWidget(_column(self.header, self.stack))
        split.setStretchFactor(1, 1)
        split.setSizes([210, 890])
        self.setCentralWidget(split)
        self.statusBar().showMessage(
            f"Usuario: {user.full_name} — Rol: {permissions.ROLE_LABELS[user.role]}")

        m = self.menuBar().addMenu("&Archivo")
        act_pwd = QAction("Cambiar &contraseña…", self, triggered=self.change_password)
        act_quit = QAction("&Salir", self, triggered=self.close)
        act_quit.setShortcut(QKeySequence("Ctrl+Q"))
        m.addAction(act_pwd)
        m.addSeparator()
        m.addAction(act_quit)

    def _show_section(self, item: QListWidgetItem | None) -> None:
        index = item.data(Qt.ItemDataRole.UserRole) if item else None
        if index is not None:
            self.stack.setCurrentIndex(index)
            view = self.stack.currentWidget()
            sunset = isinstance(view, SalesView)
            self.header.setHidden(isinstance(view, HomeView))        # Inicio lleva su propio atardecer
            self.header.show_section(item.text(), view.summary if sunset else "", sunset)
            # la cabecera alta no se suma al alto mínimo de la pantalla más alta: la ventana cabe en 768 píxeles
            self.stack.setMinimumHeight(view.minimumSizeHint().height() if sunset else 0)

    def open_section(self, title: str) -> None:
        """Abre una sección por su nombre."""
        self.menu.setCurrentItem(self.menu.findItems(title, Qt.MatchFlag.MatchExactly)[0])

    def go(self, place: str, order_id: int | None = None) -> None:
        """Abre lo que se elige en Inicio: la lista de la que sale una cifra, un acceso o un trabajo."""
        title, prepare = {
            "presupuestos": ("Ventas y facturación", lambda v: v.show_quotes()),
            "sin_respuesta": ("Ventas y facturación", lambda v: v.show_quotes(unanswered=True)),
            "nuevo_presupuesto": ("Ventas y facturación", lambda v: v.new("presupuesto")),
            "taller": ("Órdenes de trabajo", lambda v: v.show_board()),
            "entregas": ("Órdenes de trabajo", lambda v: v.show_board(soon=True)),
            "trabajo": ("Órdenes de trabajo", lambda v: v.show_order(order_id)),
            "inventario": ("Inventario", lambda v: v.show_stock()),
            "stock_bajo": ("Inventario", lambda v: v.show_stock(low=True)),
            "compras": ("Compras", lambda v: v.refresh()),
            "cobros": ("Cobros y pagos", lambda v: v.show_receivable()),
            "informes": ("Informes", lambda v: None),
            "copias": ("Copias de seguridad", lambda v: v.refresh()),
        }[place]
        self.open_section(title)
        prepare(self.stack.currentWidget())

    def _sections(self, auth, user, factory, backups, backup_hours) -> list[tuple[str, str, Callable]]:
        """(título, permiso necesario, cómo se construye la pantalla)."""
        def parties(kind):
            return PartiesService(factory, kind)

        def people(kind, singular, plural):
            return lambda: PartiesView(parties(kind), user, singular, plural, plural)

        def pending():
            return sum((i.pending for i in AccountingService(factory).open_invoices(user)), Decimal("0"))

        def backups_view():
            view = BackupsView(backups, user, backup_hours)
            view.restored.connect(self._on_restored)
            return view

        def home():
            care = ((lambda: backups.pending_care(backup_hours))
                    if backups and permissions.can(user.role, "copias.gestionar") else None)
            return HomeView(HomeService(factory), user, self.go, care)

        sections = [
            ("Inicio", "inicio.ver", home),
            ("Clientes", "clientes.ver", people("customer", "cliente", "clientes")),
            ("Muebles", "trabajos.ver",
             lambda: FurnitureView(FurnitureService(factory), lambda: parties("customer").search(user), user)),
            ("Ventas y facturación", "ventas.ver", lambda: SalesView(
                SalesService(factory), parties("customer"), CatalogService(factory), BillingService(factory),
                EstimatesService(factory), FurnitureService(factory), user,
                pending if permissions.can(user.role, "contabilidad.ver") else None)),
            ("Órdenes de trabajo", "trabajos.ver", lambda: WorkView(WorkOrdersService(factory), user)),
            ("Productos", "productos.ver", lambda: ProductsView(CatalogService(factory), user)),
            ("Inventario", "stock.ver", lambda: InventoryView(InventoryService(factory), user)),
            ("Proveedores", "proveedores.ver", people("supplier", "proveedor", "proveedores")),
            ("Compras", "compras.ver", lambda: PurchasesView(
                PurchasesService(factory), parties("supplier"), CatalogService(factory), user)),
            ("Gastos", "gastos.ver", lambda: ExpensesView(ExpensesService(factory), parties("supplier"), user)),
            ("Cobros y pagos", "contabilidad.ver", lambda: AccountingView(AccountingService(factory), user)),
            ("Tesorería", "contabilidad.ver", lambda: TreasuryView(TreasuryService(factory), user)),
            ("Libros contables", "contabilidad.ver", lambda: LedgerView(LedgerService(factory), user)),
            ("Informes", "informes.ver", lambda: ReportsView(ReportsService(factory), user)),
            ("Datos de la empresa", "empresa.editar", lambda: CompanyView(CompanyService(factory), user)),
            ("Usuarios", "usuarios.gestionar", lambda: UsersView(auth, user)),
        ]
        if backups:
            sections.append(("Copias de seguridad", "copias.gestionar", backups_view))
        return sections

    def _on_restored(self) -> None:
        """Tras restaurar, los datos de sesión pueden no existir: cerrar y volver a entrar."""
        self._skip_exit_backup = True
        self.close()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        if self._scheduler and not getattr(self, "_scheduler_started", False):
            self._scheduler_started = True
            self._scheduler.message.connect(lambda m: self.statusBar().showMessage(m, 30000))
            self._scheduler.start()

    def closeEvent(self, event) -> None:
        if self._scheduler and not self._skip_exit_backup:
            from PySide6.QtGui import QCursor
            from PySide6.QtWidgets import QApplication
            QApplication.setOverrideCursor(QCursor(Qt.CursorShape.WaitCursor))
            try:
                self._scheduler.on_exit()
            finally:
                QApplication.restoreOverrideCursor()
        super().closeEvent(event)

    def change_password(self) -> None:
        ChangePasswordDialog(self._auth, self.user, parent=self).exec()
