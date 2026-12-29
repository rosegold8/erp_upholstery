"""Inventario: existencias con alertas, entradas, salidas, ajustes e historial."""
from __future__ import annotations

from decimal import Decimal

from PySide6.QtCore import QDate
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDateEdit, QDialog, QDialogButtonBox, QDoubleSpinBox, QFormLayout,
                               QHBoxLayout, QLabel, QLineEdit, QMessageBox, QPushButton, QTableWidgetItem, QTabWidget,
                               QVBoxLayout, QWidget)

from ..core import permissions
from ..core.models import User
from ..domain.product import Product
from ..domain.reports import qty
from ..services.inventory import InventoryService
from . import theme
from .rolls_view import LotFields, ReservationsTab, RollsTab, run_confirming
from .widgets import EmptyTable, guarded, layout_columns, table

TITLES = {"entrada": "Entrada de mercancía", "salida": "Salida de mercancía",
          "ajuste": "Ajuste de inventario"}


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
        form.addRow("Stock actual:", QLabel(f"{qty(product.stock)} {product.unit}"))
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
        self.lot = LotFields.for_product(form, product) if kind == "entrada" and product.by_roll else None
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
    STOCK_COLS = ("Referencia", "Nombre", "Categoría", "Unidad", "Stock", "Reservado", "Disponible", "Mínimo", "Estado")
    MOV_COLS = ("Fecha", "Referencia", "Producto", "Tipo", "Cantidad", "Coste", "Motivo",
                "Rollo", "Usuario")

    def __init__(self, service: InventoryService, actor: User, parent=None):
        super().__init__(parent)
        self._svc, self._actor = service, actor
        self._products: list[Product] = []
        can_edit = permissions.can(actor.role, "stock.editar")

        # ----- pestaña existencias -----
        self.banner = QLabel()
        self.banner.setProperty("role", "notice")
        self.search = QLineEdit()
        self.search.setPlaceholderText("Buscar producto (Ctrl+F)…")
        self.search.setClearButtonEnabled(True)
        self.low_only = QCheckBox("Solo stock bajo")
        self.search.textChanged.connect(self.refresh)
        self.low_only.toggled.connect(self.refresh)
        self.stock_table = table(self.STOCK_COLS)
        layout_columns(self.stock_table, 1, (4, 5, 6, 7))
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
        self.stock_empty = EmptyTable(self.stock_table, "Aquí saldrán las existencias. Cree antes sus telas y "
                                      "materiales en «Productos».")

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
        self.mov_table = table(self.MOV_COLS)
        layout_columns(self.mov_table, 2, (4, 5))
        mov_tab = QWidget()
        ml = QVBoxLayout(mov_tab)
        f = QHBoxLayout()
        for w in (QLabel("Tipo:"), self.mov_type, QLabel("Desde:"), self.date_from,
                  QLabel("Hasta:"), self.date_to):
            f.addWidget(w)
        f.addStretch()
        ml.addLayout(f)
        ml.addWidget(self.mov_table)
        self.mov_empty = EmptyTable(self.mov_table, "No hay movimientos de almacén entre esas fechas.")

        self.tabs = QTabWidget()
        self.tabs.addTab(stock_tab, "Existencias")
        self.rolls, self.reservations = RollsTab(service, actor), ReservationsTab(service, actor)
        self.rolls.changed.connect(self.refresh_all)
        self.tabs.addTab(self.rolls, "Rollos y retales")
        self.tabs.addTab(self.reservations, "Material reservado")
        self.tabs.addTab(mov_tab, "Movimientos")
        outer = QVBoxLayout(self)
        outer.addWidget(self.tabs)
        QShortcut(QKeySequence("Ctrl+F"), self, activated=self.search.setFocus)
        QShortcut(QKeySequence("F5"), self, activated=self.refresh_all)
        self.refresh_all()

    def refresh_all(self) -> None:
        self.refresh()
        self.refresh_movements()
        self.rolls.refresh()
        self.reservations.refresh()

    def show_stock(self, low: bool = False) -> None:
        """Las existencias: todas o solo las que conviene reponer."""
        self.tabs.setCurrentIndex(0)
        self.search.clear()
        self.low_only.setChecked(low)
        self.refresh()

    @guarded("Inventario")
    def refresh(self) -> None:
        self._products = self._svc.stock_list(self._actor, self.search.text(), None,
                                              self.low_only.isChecked())
        alerts = self._svc.low_stock_alerts(self._actor)
        self.banner.setVisible(bool(alerts))
        if alerts:
            names = ", ".join(p.reference for p in alerts[:5])
            more = f" y {len(alerts) - 5} más" if len(alerts) > 5 else ""
            self.banner.setText(f"⚠ {len(alerts)} producto(s) con stock bajo o sin cubrir los pedidos: {names}{more}.")
        self.stock_table.setRowCount(len(self._products))
        for i, p in enumerate(self._products):
            vals = (p.reference, p.name, p.category_name or "", p.unit, qty(p.stock),
                    qty(p.reserved) if p.reserved else "", qty(p.available), qty(p.min_stock),
                    "FALTA COMPRAR" if p.available < 0 else "STOCK BAJO" if p.is_low_stock else "OK")
            for j, v in enumerate(vals):
                item = QTableWidgetItem(v)
                if p.is_low_stock:
                    theme.mark(item, "alert")
                self.stock_table.setItem(i, j, item)
        self.stock_empty.explain(bool(self.search.text()), "Ningún producto tiene el stock bajo."
                                 if self.low_only.isChecked() and not self.search.text() else "")

    @guarded("Inventario")
    def refresh_movements(self) -> None:
        moves = self._svc.movements(
            self._actor, None, self.mov_type.currentData(),
            self.date_from.date().toPython(), self.date_to.date().toPython())
        self.mov_table.setRowCount(len(moves))
        for i, m in enumerate(moves):
            cost = f"{m.unit_cost:.2f} €".replace(".", ",") if m.unit_cost is not None else ""
            sign = "+" if m.quantity > 0 else ""
            vals = (m.created_at.strftime("%d/%m/%Y %H:%M"), m.reference, m.product_name,
                    m.movement_type.capitalize(), sign + qty(m.quantity), cost,
                    m.reason or "", f"n.º {m.lot_id}" if m.lot_id else "", m.user_name)
            for j, v in enumerate(vals):
                self.mov_table.setItem(i, j, QTableWidgetItem(v))
        self.mov_empty.explain(self.mov_type.currentData() is not None)

    def move(self, kind: str) -> None:
        r = self.stock_table.currentRow()
        if r < 0:
            QMessageBox.information(self, "Inventario", "Seleccione un producto de la lista.")
            return
        product = self._products[r]
        if kind == "ajuste" and product.by_roll:
            QMessageBox.information(self, "Inventario", "Esta tela se guarda por rollos. Elija el rollo y pulse «Recontar…».")
            self.rolls.search.setText(product.reference)
            self.tabs.setCurrentWidget(self.rolls)
            return
        dlg = MovementDialog(kind, product, self)
        while dlg.exec() == QDialog.DialogCode.Accepted:
            q = Decimal(f"{dlg.qty.value():.3f}")

            def save(force: bool) -> None:
                if kind == "entrada":
                    self._svc.register_entry(self._actor, product.id, q, dlg.reason.text(),
                                             Decimal(f"{dlg.cost.value():.2f}"), dlg.lot.value() if dlg.lot else None)
                elif kind == "salida":
                    self._svc.register_exit(self._actor, product.id, q, dlg.reason.text(), force)
                else:
                    self._svc.adjust_to_count(self._actor, product.id, q, dlg.reason.text())
            if run_confirming(self, "Inventario", save):
                break
        self.refresh_all()
