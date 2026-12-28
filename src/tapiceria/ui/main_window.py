"""Ventana principal: menú lateral filtrado por rol y área de trabajo."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QAction, QKeySequence
from PySide6.QtWidgets import (
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QSplitter,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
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


def _placeholder(text: str) -> QWidget:
    w = QWidget()
    lay = QVBoxLayout(w)
    lay.addWidget(QLabel(f"Módulo «{text}»: pendiente de desarrollo."))
    lay.addStretch()
    return w


class MainWindow(QMainWindow):
    # (título, permiso necesario)
    SECTIONS = (
        ("Clientes", "clientes.ver"),
        ("Muebles", "trabajos.ver"),
        ("Órdenes de trabajo", "trabajos.ver"),
        ("Proveedores", "proveedores.ver"),
        ("Productos", "productos.ver"),
        ("Inventario", "stock.ver"),
        ("Ventas y facturación", "ventas.ver"),
        ("Compras", "compras.ver"),
        ("Gastos", "gastos.ver"),
        ("Contabilidad", "contabilidad.ver"),
        ("Tesorería", "contabilidad.ver"),
        ("Libros contables", "contabilidad.ver"),
        ("Informes", "informes.ver"),
        ("Datos de la empresa", "empresa.editar"),
        ("Usuarios", "usuarios.gestionar"),
        ("Copias de seguridad", "copias.gestionar"),
    )

    def __init__(self, auth: AuthService, user: User, uow_factory=None,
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
        for title, perm in self.SECTIONS:
            if not permissions.can(user.role, perm):
                continue
            item = QListWidgetItem(title)
            self.menu.addItem(item)
            if title == "Usuarios":
                self.stack.addWidget(UsersView(auth, user))
            elif title == "Clientes" and uow_factory:
                self.stack.addWidget(PartiesView(PartiesService(uow_factory, "customer"), user,
                                                 "cliente", "clientes", "clientes"))
            elif title == "Muebles" and uow_factory:
                self.stack.addWidget(FurnitureView(FurnitureService(uow_factory),
                                                   lambda: PartiesService(uow_factory, "customer").search(user), user))
            elif title == "Órdenes de trabajo" and uow_factory:
                self.stack.addWidget(WorkView(WorkOrdersService(uow_factory), user))
            elif title == "Proveedores" and uow_factory:
                self.stack.addWidget(PartiesView(PartiesService(uow_factory, "supplier"), user,
                                                 "proveedor", "proveedores", "proveedores"))
            elif title == "Productos" and uow_factory:
                self.stack.addWidget(ProductsView(CatalogService(uow_factory), user))
            elif title == "Ventas y facturación" and uow_factory:
                self.stack.addWidget(SalesView(SalesService(uow_factory),
                                               PartiesService(uow_factory, "customer"),
                                               CatalogService(uow_factory),
                                               BillingService(uow_factory), EstimatesService(uow_factory), FurnitureService(uow_factory), user))
            elif title == "Compras" and uow_factory:
                self.stack.addWidget(PurchasesView(PurchasesService(uow_factory),
                                                   PartiesService(uow_factory, "supplier"),
                                                   CatalogService(uow_factory), user))
            elif title == "Gastos" and uow_factory:
                self.stack.addWidget(ExpensesView(ExpensesService(uow_factory),
                                                  PartiesService(uow_factory, "supplier"), user))
            elif title == "Contabilidad" and uow_factory:
                self.stack.addWidget(AccountingView(AccountingService(uow_factory), user))
            elif title == "Tesorería" and uow_factory:
                self.stack.addWidget(TreasuryView(TreasuryService(uow_factory), user))
            elif title == "Libros contables" and uow_factory:
                self.stack.addWidget(LedgerView(LedgerService(uow_factory), user))
            elif title == "Informes" and uow_factory:
                self.stack.addWidget(ReportsView(ReportsService(uow_factory), user))
            elif title == "Datos de la empresa" and uow_factory:
                self.stack.addWidget(CompanyView(CompanyService(uow_factory), user))
            elif title == "Copias de seguridad" and backup_service:
                bv = BackupsView(backup_service, user, backup_hours)
                bv.restored.connect(self._on_restored)
                self.stack.addWidget(bv)
            elif title == "Inventario" and uow_factory:
                self.stack.addWidget(InventoryView(InventoryService(uow_factory), user))
            else:
                self.stack.addWidget(_placeholder(title))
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

    def change_password(self, forced: bool = False) -> bool:
        dlg = ChangePasswordDialog(self._auth, self.user, forced=forced, parent=self)
        return bool(dlg.exec())
