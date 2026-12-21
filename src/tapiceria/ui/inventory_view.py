"""Inventario: existencias con alertas, entradas, salidas, ajustes e historial."""
from __future__ import annotations

from decimal import Decimal

from PySide6.QtCore import QDate
from PySide6.QtGui import QBrush, QColor, QKeySequence, QShortcut
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QDateEdit, QDialog,
                               QDialogButtonBox, QDoubleSpinBox, QFormLayout, QHBoxLayout,
                               QLabel, QLineEdit, QMessageBox, QPushButton, QTableWidget,
                               QTableWidgetItem, QTabWidget, QVBoxLayout, QWidget)

from ..core import permissions
from ..core.errors import AppError
from ..core.models import User
from ..domain.product import Product
from ..services.inventory import InventoryService

TITLES = {"entrada": "Entrada de mercancía", "salida": "Salida de mercancía",
          "ajuste": "Ajuste de inventario"}


def fmt_qty(d: Decimal) -> str:
    s = f"{d:.3f}".rstrip("0").rstrip(".")
    return (s or "0").replace(".", ",")


class MovementDialog(QDialog):
    def __init__(self, kind: str, product: Product, parent=None):
        super().__init__(parent)
        self.kind = kind
        self.setWindowTitle(f"{TITLES[kind]} — {product.reference}")
        self.setMinimumWidth(400)
        self.qty = QDoubleSpinBox()
        self.qty.setDecimals(3)
        self.qty.setRange(0, 999999999)
        self.qty.setSuffix(f" {product.unit}")
        self.reason = QLineEdit()
        self.cost = QDoubleSpinBox()
        self.cost.setDecimals(2)
        self.cost.setRange(0, 9999999.99)
        self.cost.setSuffix(" €")
        form = QFormLayout()
        form.addRow("Producto:", QLabel(f"{product.reference} — {product.name}"))
        form.addRow("Stock actual:", QLabel(f"{fmt_qty(product.stock)} {product.unit}"))
        if kind == "ajuste":
            self.qty.setValue(float(product.stock))
            form.addRow("Stock real &contado:", self.qty)
            self.reason.setPlaceholderText("Obligatorio (p. ej. recuento, merma, rotura)")
            form.addRow("&Motivo *:", self.reason)
        else:
            form.addRow("&Cantidad:", self.qty)
            if kind == "entrada":
                self.cost.setValue(float(product.cost_price))
                form.addRow("Coste &unitario:", self.cost)
            form.addRow("&Motivo:", self.reason)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save |
                                   QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        QShortcut(QKeySequence("Ctrl+S"), self, activated=self.accept)
        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(buttons)
        self.qty.setFocus()
        self.qty.selectAll()


class InventoryView(QWidget):
    STOCK_COLS = ("Referencia", "Nombre", "Categoría", "Unidad", "Stock", "Mínimo", "Estado")
    MOV_COLS = ("Fecha", "Referencia", "Producto", "Tipo", "Cantidad", "Coste", "Motivo",
                "Usuario")
    LOW = QBrush(QColor("#ffe0e0"))

    def __init__(self, service: InventoryService, actor: User, parent=None):
        super().__init__(parent)
        self._svc, self._actor = service, actor
        self._products: list[Product] = []
        can_edit = permissions.can(actor.role, "stock.editar")

        # ----- pestaña existencias -----
        self.banner = QLabel()
        self.banner.setStyleSheet("background:#fff3cd; padding:6px; border:1px solid #e0c36a;")
        self.search = QLineEdit()
        self.search.setPlaceholderText("Buscar producto (Ctrl+F)…")
        self.search.setClearButtonEnabled(True)
        self.low_only = QCheckBox("Solo stock bajo")
        self.search.textChanged.connect(self.refresh)
        self.low_only.toggled.connect(self.refresh)
        self.stock_table = self._table(self.STOCK_COLS)
        top = QHBoxLayout()
        top.addWidget(self.search, 1)
        top.addWidget(self.low_only)
        stock_tab = QWidget()
        lay = QVBoxLayout(stock_tab)
        lay.addWidget(self.banner)
        lay.addLayout(top)
        if can_edit:
            row = QHBoxLayout()
            for kind, text, key in (("entrada", "Entrada (F2)", "F2"),
                                    ("salida", "Salida (F3)", "F3"),
                                    ("ajuste", "Ajuste (F4)", "F4")):
                b = QPushButton(text)
                b.clicked.connect(lambda _=False, k=kind: self.move(k))
                QShortcut(QKeySequence(key), self, activated=lambda k=kind: self.move(k))
                row.addWidget(b)
            row.addStretch()
            lay.addLayout(row)
        lay.addWidget(self.stock_table)

        # ----- pestaña movimientos -----
        self.mov_type = QComboBox()
        self.mov_type.addItem("Todos los tipos", None)
        for t in ("entrada", "salida", "ajuste"):
            self.mov_type.addItem(t.capitalize(), t)
        self.date_from = QDateEdit(QDate.currentDate().addMonths(-1))
        self.date_to = QDateEdit(QDate.currentDate())
        for d in (self.date_from, self.date_to):
            d.setCalendarPopup(True)
            d.setDisplayFormat("dd/MM/yyyy")
        self.mov_type.currentIndexChanged.connect(self.refresh_movements)
        self.date_from.dateChanged.connect(self.refresh_movements)
        self.date_to.dateChanged.connect(self.refresh_movements)
        self.mov_table = self._table(self.MOV_COLS)
        mov_tab = QWidget()
        ml = QVBoxLayout(mov_tab)
        f = QHBoxLayout()
        for w in (QLabel("Tipo:"), self.mov_type, QLabel("Desde:"), self.date_from,
                  QLabel("Hasta:"), self.date_to):
            f.addWidget(w)
        f.addStretch()
        ml.addLayout(f)
        ml.addWidget(self.mov_table)

        self.tabs = QTabWidget()
        self.tabs.addTab(stock_tab, "Existencias")
        self.tabs.addTab(mov_tab, "Movimientos")
        outer = QVBoxLayout(self)
        outer.addWidget(self.tabs)
        QShortcut(QKeySequence("Ctrl+F"), self, activated=self.search.setFocus)
        QShortcut(QKeySequence("F5"), self, activated=self.refresh_all)
        self.refresh_all()

    @staticmethod
    def _table(cols) -> QTableWidget:
        t = QTableWidget(0, len(cols))
        t.setHorizontalHeaderLabels(cols)
        t.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        t.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        t.horizontalHeader().setStretchLastSection(True)
        return t

    def refresh_all(self) -> None:
        self.refresh()
        self.refresh_movements()

    def refresh(self) -> None:
        try:
            self._products = self._svc.stock_list(self._actor, self.search.text(), None,
                                                  self.low_only.isChecked())
            alerts = self._svc.low_stock_alerts(self._actor)
        except AppError as exc:
            QMessageBox.warning(self, "Inventario", str(exc))
            return
        self.banner.setVisible(bool(alerts))
        if alerts:
            names = ", ".join(p.reference for p in alerts[:5])
            more = f" y {len(alerts) - 5} más" if len(alerts) > 5 else ""
            self.banner.setText(f"⚠ {len(alerts)} producto(s) con stock bajo: {names}{more}.")
        self.stock_table.setRowCount(len(self._products))
        for i, p in enumerate(self._products):
            vals = (p.reference, p.name, p.category_name or "", p.unit, fmt_qty(p.stock),
                    fmt_qty(p.min_stock), "STOCK BAJO" if p.is_low_stock else "OK")
            for j, v in enumerate(vals):
                item = QTableWidgetItem(v)
                if p.is_low_stock:
                    item.setBackground(self.LOW)
                self.stock_table.setItem(i, j, item)

    def refresh_movements(self) -> None:
        try:
            moves = self._svc.movements(
                self._actor, None, self.mov_type.currentData(),
                self.date_from.date().toPython(), self.date_to.date().toPython())
        except AppError as exc:
            QMessageBox.warning(self, "Inventario", str(exc))
            return
        self.mov_table.setRowCount(len(moves))
        for i, m in enumerate(moves):
            cost = f"{m.unit_cost:.2f} €".replace(".", ",") if m.unit_cost is not None else ""
            sign = "+" if m.quantity > 0 else ""
            vals = (m.created_at.strftime("%d/%m/%Y %H:%M"), m.reference, m.product_name,
                    m.movement_type.capitalize(), sign + fmt_qty(m.quantity), cost,
                    m.reason or "", m.user_name)
            for j, v in enumerate(vals):
                self.mov_table.setItem(i, j, QTableWidgetItem(v))

    def move(self, kind: str) -> None:
        r = self.stock_table.currentRow()
        if r < 0:
            QMessageBox.information(self, "Inventario", "Seleccione un producto de la lista.")
            return
        product = self._products[r]
        dlg = MovementDialog(kind, product, self)
        while dlg.exec() == QDialog.DialogCode.Accepted:
            q = Decimal(f"{dlg.qty.value():.3f}")
            try:
                if kind == "entrada":
                    self._svc.register_entry(self._actor, product.id, q, dlg.reason.text(),
                                             Decimal(f"{dlg.cost.value():.2f}"))
                elif kind == "salida":
                    self._svc.register_exit(self._actor, product.id, q, dlg.reason.text())
                else:
                    self._svc.adjust_to_count(self._actor, product.id, q, dlg.reason.text())
            except AppError as exc:
                QMessageBox.warning(self, "Inventario", str(exc))
                continue
            break
        self.refresh_all()
