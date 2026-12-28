"""Ventana principal: menú lateral filtrado por rol y área de trabajo."""
from __future__ import annotations

from typing import Callable

from PySide6.QtCore import Qt
from PySide6.QtGui import QAction, QKeySequence
from PySide6.QtWidgets import (
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QSplitter,
    QStackedWidget,
)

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
from ..services.inventory import InventoryService
from ..services.ledger import LedgerService
from ..services.parties import PartiesService
from ..services.purchases import PurchasesService
from ..services.reports import ReportsService
from ..services.sales import SalesService
from ..services.treasury import TreasuryService
from ..services.work_orders import WorkOrdersService
from .accounting_view import AccountingView
from .backup_view import BackupScheduler, BackupsView
from .company_view import CompanyView
from .expenses_view import ExpensesView
from .furniture_view import FurnitureView
from .inventory_view import InventoryView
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


class MainWindow(QMainWindow):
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
        self.menu.setMinimumWidth(170)
        self.menu.setMaximumWidth(220)
        self.stack = QStackedWidget()
        for title, permission, build in self._sections(auth, user, uow_factory, backup_service, backup_hours):
            if permissions.can(user.role, permission):
                self.menu.addItem(QListWidgetItem(title))
                self.stack.addWidget(build())
        self.menu.currentRowChanged.connect(self.stack.setCurrentIndex)
        self.menu.setCurrentRow(0)
        split = QSplitter()
        split.addWidget(self.menu)
        split.addWidget(self.stack)
        split.setStretchFactor(1, 1)
        split.setSizes([190, 910])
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

    def _sections(self, auth, user, factory, backups, backup_hours) -> list[tuple[str, str, Callable]]:
        """(título, permiso necesario, cómo se construye la pantalla)."""
        def parties(kind):
            return PartiesService(factory, kind)

        def people(kind, singular, plural):
            return lambda: PartiesView(parties(kind), user, singular, plural, plural)

        def backups_view():
            view = BackupsView(backups, user, backup_hours)
            view.restored.connect(self._on_restored)
            return view

        sections = [
            ("Clientes", "clientes.ver", people("customer", "cliente", "clientes")),
            ("Muebles", "trabajos.ver",
             lambda: FurnitureView(FurnitureService(factory), lambda: parties("customer").search(user), user)),
            ("Órdenes de trabajo", "trabajos.ver", lambda: WorkView(WorkOrdersService(factory), user)),
            ("Proveedores", "proveedores.ver", people("supplier", "proveedor", "proveedores")),
            ("Productos", "productos.ver", lambda: ProductsView(CatalogService(factory), user)),
            ("Inventario", "stock.ver", lambda: InventoryView(InventoryService(factory), user)),
            ("Ventas y facturación", "ventas.ver", lambda: SalesView(
                SalesService(factory), parties("customer"), CatalogService(factory), BillingService(factory),
                EstimatesService(factory), FurnitureService(factory), user)),
            ("Compras", "compras.ver", lambda: PurchasesView(
                PurchasesService(factory), parties("supplier"), CatalogService(factory), user)),
            ("Gastos", "gastos.ver", lambda: ExpensesView(ExpensesService(factory), parties("supplier"), user)),
            ("Contabilidad", "contabilidad.ver", lambda: AccountingView(AccountingService(factory), user)),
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
