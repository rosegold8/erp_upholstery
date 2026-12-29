"""Catálogo de productos y gestión de categorías."""
from __future__ import annotations

from decimal import Decimal

from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QDialog,
                               QDialogButtonBox, QDoubleSpinBox, QFormLayout, QHBoxLayout,
                               QInputDialog, QLineEdit, QListWidget, QListWidgetItem,
                               QMessageBox, QPlainTextEdit, QPushButton, QTableWidget,
                               QTableWidgetItem, QVBoxLayout, QWidget)

from ..core import permissions
from ..core.errors import AppError
from ..core.models import User
from ..domain.product import UNITS, Product
from ..services.catalog import CatalogService
from . import theme
from .widgets import VatCombo, follow_state, layout_columns, primary


def _dec(spin: QDoubleSpinBox) -> Decimal:
    return Decimal(f"{spin.value():.3f}")


def _fmt_money(d: Decimal) -> str:
    return f"{d:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".") + " €"


def _fmt_qty(d: Decimal) -> str:
    s = f"{d:.3f}".rstrip("0").rstrip(".")
    return s.replace(".", ",") or "0"


class ProductDialog(QDialog):
    def __init__(self, categories, product: Product | None = None, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Nuevo producto" if product is None else "Editar producto")
        self.setMinimumWidth(460)
        p = product or Product()
        self.product_id = p.id
        self.reference = QLineEdit(p.reference)
        self.name = QLineEdit(p.name)
        self.kind = QComboBox()
        self.kind.addItem("Producto (con stock)", "producto")
        self.kind.addItem("Servicio (mano de obra)", "servicio")
        self.kind.setCurrentIndex(self.kind.findData(p.kind))
        self.category = QComboBox()
        self.category.addItem("(sin categoría)", None)
        for c in categories:
            self.category.addItem(c.name, c.id)
        self.category.setCurrentIndex(max(0, self.category.findData(p.category_id)))
        self.unit = QComboBox()
        self.unit.addItems(UNITS)
        self.unit.setCurrentText(p.unit)
        self.sale = self._money(p.sale_price)
        self.cost = self._money(p.cost_price)
        self.vat = VatCombo(p.vat_rate)
        self.min_stock = QDoubleSpinBox()
        self.min_stock.setDecimals(3)
        self.min_stock.setRange(0, 999999999)
        self.min_stock.setValue(float(p.min_stock))
        self.width_cm, self.repeat_cm = self._cm(p.usable_width_cm), self._cm(p.pattern_repeat_cm)
        self.by_roll = QCheckBox("Se guarda por &rollos (lote, ancho y ubicación)")
        self.by_roll.setChecked(p.by_roll)
        self.description = QPlainTextEdit(p.description or "")
        self.description.setFixedHeight(60)
        self.kind.currentIndexChanged.connect(self._toggle_stock)
        form = QFormLayout()
        form.addRow("&Referencia *:", self.reference)
        form.addRow("&Nombre *:", self.name)
        form.addRow("&Tipo:", self.kind)
        form.addRow("&Categoría:", self.category)
        form.addRow("&Unidad:", self.unit)
        form.addRow("Precio de &venta (sin IVA):", self.sale)
        form.addRow("Precio de c&oste:", self.cost)
        form.addRow("&IVA:", self.vat)
        form.addRow("Stock &mínimo:", self.min_stock)
        form.addRow("Tela, &ancho útil:", self.width_cm)
        form.addRow("Tela, repetición del di&bujo:", self.repeat_cm)
        form.addRow("", self.by_roll)
        form.addRow("&Descripción:", self.description)
        if product is not None:
            from PySide6.QtWidgets import QLabel
            form.addRow("Stock actual:", QLabel(_fmt_qty(p.stock) + " (se modifica en Inventario)"))
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save |
                                   QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        QShortcut(QKeySequence("Ctrl+S"), self, activated=self.accept)
        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(buttons)
        self._toggle_stock()

    @staticmethod
    def _money(value: Decimal) -> QDoubleSpinBox:
        s = QDoubleSpinBox()
        s.setDecimals(2)
        s.setRange(0, 9999999.99)
        s.setSuffix(" €")
        s.setValue(float(value))
        return s

    @staticmethod
    def _cm(value: Decimal | None) -> QDoubleSpinBox:
        s = QDoubleSpinBox()
        s.setDecimals(1)
        s.setRange(0, 9999.9)
        s.setSuffix(" cm")
        s.setSpecialValueText("(sin indicar)")
        s.setValue(float(value or 0))
        return s

    def _toggle_stock(self) -> None:
        self.min_stock.setEnabled(self.kind.currentData() == "producto")

    def value(self) -> Product:
        return Product(
            id=self.product_id, reference=self.reference.text(), name=self.name.text(),
            description=self.description.toPlainText(), category_id=self.category.currentData(),
            kind=self.kind.currentData(), unit=self.unit.currentText(),
            sale_price=Decimal(f"{self.sale.value():.2f}"),
            cost_price=Decimal(f"{self.cost.value():.2f}"),
            vat_rate=self.vat.currentData(), min_stock=_dec(self.min_stock),
            usable_width_cm=Decimal(f"{self.width_cm.value():.1f}"),
            pattern_repeat_cm=Decimal(f"{self.repeat_cm.value():.1f}"), by_roll=self.by_roll.isChecked(),
        )


class CategoriesDialog(QDialog):
    def __init__(self, svc: CatalogService, actor: User, parent=None):
        super().__init__(parent)
        self._svc, self._actor = svc, actor
        self.setWindowTitle("Categorías")
        self.setMinimumSize(360, 360)
        self.list = QListWidget()
        row = QHBoxLayout()
        for text, slot in (("Nueva", self.new), ("Renombrar", self.rename),
                           ("Dar de baja", self.toggle)):
            b = QPushButton(text)
            b.clicked.connect(slot)
            row.addWidget(b)
        follow_state(self.list, b, lambda: self.list.currentItem().data(256).active)
        close = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        close.rejected.connect(self.accept)
        layout = QVBoxLayout(self)
        layout.addLayout(row)
        layout.addWidget(self.list)
        layout.addWidget(close)
        self.refresh()

    def refresh(self) -> None:
        self.list.clear()
        for c in self._svc.list_categories(self._actor, include_inactive=True):
            item = QListWidgetItem(c.name + ("" if c.active else "  (baja)"))
            item.setData(256, c)
            self.list.addItem(item)

    def _run(self, action) -> None:
        try:
            action()
        except AppError as exc:
            QMessageBox.warning(self, "Categorías", str(exc))
        self.refresh()

    def _current(self):
        item = self.list.currentItem()
        if not item:
            QMessageBox.information(self, "Categorías", "Seleccione una categoría.")
            return None
        return item.data(256)

    def new(self) -> None:
        name, ok = QInputDialog.getText(self, "Nueva categoría", "Nombre:")
        if ok:
            self._run(lambda: self._svc.create_category(self._actor, name))

    def rename(self) -> None:
        c = self._current()
        if c:
            name, ok = QInputDialog.getText(self, "Renombrar categoría", "Nombre:", text=c.name)
            if ok:
                self._run(lambda: self._svc.rename_category(self._actor, c.id, name))

    def toggle(self) -> None:
        c = self._current()
        if c:
            self._run(lambda: self._svc.set_category_active(self._actor, c.id, not c.active))


class ProductsView(QWidget):
    COLUMNS = ("Referencia", "Nombre", "Categoría", "Tipo", "Precio venta", "IVA",
               "Stock", "Mínimo", "Estado")

    def __init__(self, service: CatalogService, actor: User, parent=None):
        super().__init__(parent)
        self._svc, self._actor = service, actor
        self._products: list[Product] = []
        can_edit = permissions.can(actor.role, "productos.editar")

        self.search = QLineEdit()
        self.search.setPlaceholderText("Buscar por referencia o nombre (Ctrl+F)…")
        self.search.setClearButtonEnabled(True)
        self.category = QComboBox()
        self.low_only = QCheckBox("Solo stock bajo")
        self.show_inactive = QCheckBox("Mostrar bajas")
        self._load_categories()
        self.search.textChanged.connect(self.refresh)
        self.category.currentIndexChanged.connect(self.refresh)
        self.low_only.toggled.connect(self.refresh)
        self.show_inactive.toggled.connect(self.refresh)

        self.table = QTableWidget(0, len(self.COLUMNS))
        self.table.setHorizontalHeaderLabels(self.COLUMNS)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        layout_columns(self.table, 1, (4, 5, 6, 7))
        if can_edit:
            self.table.doubleClicked.connect(self.edit)

        top = QHBoxLayout()
        top.addWidget(self.search, 1)
        top.addWidget(self.category)
        top.addWidget(self.low_only)
        top.addWidget(self.show_inactive)
        layout = QVBoxLayout(self)
        layout.addLayout(top)
        if can_edit:
            row = QHBoxLayout()
            for text, slot, key in (
                ("Nuevo producto (Ctrl+N)", self.new, "Ctrl+N"),
                ("Editar (Ctrl+E)", self.edit, "Ctrl+E"),
                ("Dar de baja (Supr)", self.toggle_active, "Del"),
                ("Categorías… (Ctrl+G)", self.manage_categories, "Ctrl+G"),
            ):
                b = QPushButton(text)
                b.clicked.connect(slot)
                if key == "Ctrl+N":
                    primary(b)
                elif key == "Del":
                    follow_state(self.table, b, lambda: self._products[self.table.currentRow()].active, "Supr")
                QShortcut(QKeySequence(key), self, activated=slot)
                row.addWidget(b)
            row.addStretch()
            layout.addLayout(row)
        layout.addWidget(self.table)
        QShortcut(QKeySequence("Ctrl+F"), self, activated=self.search.setFocus)
        QShortcut(QKeySequence("F5"), self, activated=self.refresh)
        self.refresh()

    def _load_categories(self) -> None:
        current = self.category.currentData()
        self.category.blockSignals(True)
        self.category.clear()
        self.category.addItem("Todas las categorías", None)
        try:
            for c in self._svc.list_categories(self._actor):
                self.category.addItem(c.name, c.id)
        except AppError:
            pass
        self.category.setCurrentIndex(max(0, self.category.findData(current)))
        self.category.blockSignals(False)

    def refresh(self) -> None:
        try:
            self._products = self._svc.search(
                self._actor, self.search.text(), self.category.currentData(),
                self.show_inactive.isChecked(), self.low_only.isChecked())
        except AppError as exc:
            QMessageBox.warning(self, "Productos", str(exc))
            return
        self.table.setRowCount(len(self._products))
        for i, p in enumerate(self._products):
            is_prod = p.kind == "producto"
            values = (p.reference, p.name, p.category_name or "", p.kind.capitalize(),
                      _fmt_money(p.sale_price), f"{p.vat_rate:.0f} %",
                      _fmt_qty(p.stock) if is_prod else "—",
                      _fmt_qty(p.min_stock) if is_prod else "—",
                      "Activo" if p.active else "Baja")
            for j, val in enumerate(values):
                item = QTableWidgetItem(val)
                if p.is_low_stock:
                    theme.mark(item, "alert")
                self.table.setItem(i, j, item)

    def _selected(self) -> Product | None:
        r = self.table.currentRow()
        if r < 0:
            QMessageBox.information(self, "Productos", "Seleccione un producto de la lista.")
            return None
        return self._products[r]

    def _categories(self):
        return self._svc.list_categories(self._actor)

    def _save_dialog(self, dlg: ProductDialog, action) -> None:
        while dlg.exec() == QDialog.DialogCode.Accepted:
            try:
                action(dlg.value())
            except AppError as exc:
                QMessageBox.warning(self, "Productos", str(exc))
                continue
            break
        self.refresh()

    def new(self) -> None:
        self._save_dialog(ProductDialog(self._categories(), parent=self),
                          lambda p: self._svc.create(self._actor, p))

    def edit(self) -> None:
        p = self._selected()
        if p:
            self._save_dialog(ProductDialog(self._categories(), p, self),
                              lambda d: self._svc.update(self._actor, d))

    def toggle_active(self) -> None:
        p = self._selected()
        if not p:
            return
        verb = "reactivar" if not p.active else "dar de baja"
        if QMessageBox.question(self, "Productos", f"¿Desea {verb} «{p.name}»?") \
                != QMessageBox.StandardButton.Yes:
            return
        try:
            self._svc.set_active(self._actor, p.id, not p.active)
        except AppError as exc:
            QMessageBox.warning(self, "Productos", str(exc))
        self.refresh()

    def manage_categories(self) -> None:
        CategoriesDialog(self._svc, self._actor, self).exec()
        self._load_categories()
        self.refresh()
