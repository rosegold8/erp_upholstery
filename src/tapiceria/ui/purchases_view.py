"""Compras: pedidos a proveedores, recepción de mercancía y factura del proveedor."""
from __future__ import annotations

from decimal import Decimal

from PySide6.QtCore import QDate
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QDateEdit, QDialog,
                               QDialogButtonBox, QFormLayout, QHBoxLayout, QLabel, QLineEdit,
                               QMessageBox, QPlainTextEdit, QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout,
                               QWidget)

from ..core import permissions
from ..core.errors import AppError
from ..core.models import User
from ..domain.purchases import (STATUS_LABELS, PurchaseLine, PurchaseOrder, allowed_actions, clean_purchase_line,
                                next_step)
from ..domain.reports import money, qty
from ..domain.tax import compute_totals
from ..services.catalog import CatalogService
from ..services.parties import PartiesService
from ..services.purchases import PurchasesService
from .widgets import (EmptyTable, FormDialog, Group, NextStep, NumberEdit, SearchCombo, TotalBox, VatCombo, allow_actions, button, chip, guarded, layout_columns, more_button, party_labels, primary,
                      save_loop, select_row, spin)


class PurchaseLineDialog(QDialog):
    def __init__(self, products, line: PurchaseLine | None = None, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Línea del pedido")
        self.setMinimumWidth(440)
        ln = line or PurchaseLine()
        self._products = {p.id: p for p in products}
        self.product = SearchCombo("Escriba la referencia o el nombre")
        for p in products:
            self.product.addItem(f"{p.reference} — {p.name}", p.id)
        self.product.setCurrentIndex(self.product.findData(ln.product_id))
        self.qty = spin(ln.quantity, 3, 999999, "")
        self.cost = spin(ln.unit_cost)
        self.vat = VatCombo(ln.vat_rate)
        if line is None:
            self.product.currentIndexChanged.connect(self._defaults)
        form = QFormLayout()
        form.addRow("&Producto:", self.product)
        form.addRow("&Cantidad:", self.qty)
        form.addRow("Coste &unitario (sin IVA):", self.cost)
        form.addRow("&IVA:", self.vat)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok |
                              QDialogButtonBox.StandardButton.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay = QVBoxLayout(self)
        lay.addLayout(form)
        lay.addWidget(bb)

    @guarded("Línea del pedido")
    def accept(self) -> None:
        try:
            clean_purchase_line(self.value(), 1)
        except AppError as exc:
            raise AppError(str(exc).removeprefix("Línea 1: ").capitalize()) from exc
        super().accept()

    def _defaults(self) -> None:
        p = self._products.get(self.product.currentData())
        if p:
            self.cost.setValue(float(p.cost_price))
            self.vat.set_rate(p.vat_rate)

    def value(self) -> PurchaseLine:
        return PurchaseLine(
            product_id=self.product.currentData() or 0,
            quantity=Decimal(f"{self.qty.value():.3f}"),
            unit_cost=Decimal(f"{self.cost.value():.2f}"), vat_rate=self.vat.currentData())


class PurchaseDialog(FormDialog):
    COLS = ("Producto", "Cantidad", "Recibido", "Coste", "IVA", "Importe")

    def __init__(self, order: PurchaseOrder, suppliers, products, receipts=None,
                 readonly: bool = False, parent=None):
        super().__init__(parent)
        self._order, self._products = order, products
        self._names = {p.id: f"{p.reference} — {p.name}" for p in products}
        self.lines: list[PurchaseLine] = list(order.lines)
        self.setWindowTitle(f"Pedido de compra {order.display_number}")
        self.resize(820, 620)
        self.supplier = SearchCombo("Escriba el nombre del proveedor")
        for s, text in zip(suppliers, party_labels(suppliers)):
            self.supplier.addItem(text, s.id)
        idx = self.supplier.findData(order.supplier_id)
        if idx < 0 and order.supplier_id and order.supplier_name:
            self.supplier.addItem(order.supplier_name, order.supplier_id)
            idx = self.supplier.count() - 1
        self.supplier.setCurrentIndex(idx)             # en uno nuevo hay que elegirlo: ninguno sale puesto
        self.has_expected = QCheckBox("Se espera el")
        self.expected = QDateEdit(QDate.currentDate().addDays(7))
        self.expected.setCalendarPopup(True)
        self.expected.setDisplayFormat("dd/MM/yyyy")
        if order.expected_date:
            self.has_expected.setChecked(True)
            self.expected.setDate(QDate(order.expected_date))
        self.expected.setEnabled(self.has_expected.isChecked())
        self.has_expected.toggled.connect(self.expected.setEnabled)
        self.notes = QPlainTextEdit(order.notes or "")
        self.notes.setFixedHeight(54)
        self.notes.setTabChangesFocus(True)
        self.table = QTableWidget(0, len(self.COLS))
        self.table.setHorizontalHeaderLabels(self.COLS)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        layout_columns(self.table, 0, (1, 2, 3, 4, 5))
        self.empty = EmptyTable(self.table, "Todavía no hay líneas. Pulse Ins para añadir la primera.")
        self.totals = TotalBox()
        form = QFormLayout()
        form.addRow("&Proveedor:", self.supplier)
        row = QHBoxLayout()
        row.addWidget(self.has_expected)
        row.addWidget(self.expected)
        row.addStretch()
        form.addRow("Entrega:", row)
        form.addRow("&Notas:", self.notes)
        lay = QVBoxLayout(self)
        lay.setSpacing(10)
        lay.addWidget(Group("A quién se compra", form))
        if not readonly:
            btns = QHBoxLayout()
            for text, slot, key in (("Añadir línea (Ins)", self.add_line, "Ins"),
                                    ("Editar línea", self.edit_line, None),
                                    ("Quitar línea (Supr)", self.remove_line, "Del")):
                b = QPushButton(text)
                b.setAutoDefault(False)
                b.clicked.connect(slot)
                if key:
                    QShortcut(QKeySequence(key), self, activated=slot)
                btns.addWidget(b)
            btns.addStretch()
            lay.addLayout(btns)
            self.table.doubleClicked.connect(self.edit_line)
        lay.addWidget(self.table, 1)
        lay.addWidget(self.totals)
        if readonly and receipts is not None:
            hist = QPlainTextEdit()
            hist.setReadOnly(True)
            hist.setFixedHeight(110)
            text = []
            for r in receipts:
                items = "; ".join(f"{ref} × {qty(q)}" for ref, _n, q in r.lines)
                text.append(f"{r.received_at:%d/%m/%Y %H:%M} — {r.user_name}: {items}"
                            + (f"  [{r.notes}]" if r.notes else ""))
            hist.setPlainText("\n".join(text) or "Sin recepciones todavía.")
            lay.addWidget(QLabel("Recepciones:"))
            lay.addWidget(hist)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Close if readonly else
                              QDialogButtonBox.StandardButton.Save |
                              QDialogButtonBox.StandardButton.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        if readonly:
            for w in (self.supplier, self.has_expected, self.expected):
                w.setEnabled(False)
            self.notes.setReadOnly(True)
        else:
            bb.button(QDialogButtonBox.StandardButton.Save).setText("Guardar (Ctrl+S)")
            QShortcut(QKeySequence("Ctrl+S"), self, activated=self.accept)
        self._fill()

    def _fill(self) -> None:
        cleaned = []
        for i, ln in enumerate(self.lines, start=1):
            try:
                cleaned.append(clean_purchase_line(ln, i))
            except AppError:
                cleaned.append(ln)
        self.table.setRowCount(len(cleaned))
        for i, ln in enumerate(cleaned):
            name = ln.product_name and f"{ln.product_reference} — {ln.product_name}" \
                or self._names.get(ln.product_id, "")
            vals = (name, qty(ln.quantity), qty(ln.received_qty), money(ln.unit_cost),
                    f"{ln.vat_rate:.0f} %", money(ln.line_subtotal))
            for j, v in enumerate(vals):
                self.table.setItem(i, j, QTableWidgetItem(v))
        t = compute_totals(cleaned)
        self.totals.show_total([("Base", money(t.subtotal)), ("IVA", money(t.vat_total))], "TOTAL", money(t.total))
        self.empty.explain()

    def add_line(self) -> None:
        dlg = PurchaseLineDialog(self._products, parent=self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self.lines.append(dlg.value())
            self._fill()

    def edit_line(self) -> None:
        r = self.table.currentRow()
        if r >= 0:
            dlg = PurchaseLineDialog(self._products, self.lines[r], self)
            if dlg.exec() == QDialog.DialogCode.Accepted:
                self.lines[r] = dlg.value()
                self._fill()

    def remove_line(self) -> None:
        r = self.table.currentRow()
        if r >= 0:
            del self.lines[r]
            self._fill()

    def value(self) -> PurchaseOrder:
        o = self._order
        return PurchaseOrder(
            id=o.id, supplier_id=self.supplier.currentData() or 0, lines=self.lines,
            order_date=o.order_date,
            expected_date=self.expected.date().toPython() if self.has_expected.isChecked() else None,
            notes=self.notes.toPlainText())


class ReceiveDialog(QDialog):
    def __init__(self, order: PurchaseOrder, parent=None):
        super().__init__(parent)
        self.setWindowTitle(f"Recibir mercancía — {order.number}")
        self.resize(620, 380)
        pending = [ln for ln in order.lines if ln.pending > 0]
        self._lines = pending
        self.table = QTableWidget(len(pending), 5)
        self.table.setHorizontalHeaderLabels(("Producto", "Pedido", "Ya recibido", "Pendiente",
                                              "Recibir ahora"))
        self.spins: list[NumberEdit] = []
        for i, ln in enumerate(pending):
            for j, v in enumerate((f"{ln.product_reference} — {ln.product_name}",
                                   qty(ln.quantity), qty(ln.received_qty), qty(ln.pending))):
                self.table.setItem(i, j, QTableWidgetItem(v))
            sp = spin(ln.pending, 3, float(ln.pending), "")
            self.table.setCellWidget(i, 4, sp)
            self.spins.append(sp)
        layout_columns(self.table, 0, (1, 2, 3))
        self.notes = QLineEdit()
        self.notes.setPlaceholderText("Observaciones (p. ej. nº de albarán)")
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Save |
                              QDialogButtonBox.StandardButton.Cancel)
        bb.button(QDialogButtonBox.StandardButton.Save).setText("Registrar recepción")
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel("Indique la cantidad que ha llegado de cada línea (0 = nada):"))
        lay.addWidget(self.table)
        lay.addWidget(self.notes)
        lay.addWidget(bb)

    def quantities(self) -> dict[int, Decimal]:
        return {ln.id: Decimal(f"{sp.value():.3f}") for ln, sp in zip(self._lines, self.spins)}


class PricesDialog(QDialog):
    """Último precio de un material en cada proveedor."""

    def __init__(self, purchases: PurchasesService, actor: User, products, parent=None):
        super().__init__(parent)
        self._svc, self._actor = purchases, actor
        self.setWindowTitle("Comparar precios")
        self.resize(620, 360)
        self.product = SearchCombo("Escriba la referencia o el nombre")
        for p in products:
            self.product.addItem(f"{p.reference} — {p.name}", p.id)
        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(("Proveedor", "Precio sin IVA", "Fecha", "Pedido"))
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.empty = QLabel("Todavía no se ha pedido este material a ningún proveedor.")
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        bb.button(QDialogButtonBox.StandardButton.Close).setText("Cerrar")
        bb.rejected.connect(self.reject)
        lay = QVBoxLayout(self)
        lay.addWidget(self.product)
        lay.addWidget(QLabel("Último precio de cada proveedor, del más barato al más caro:"))
        lay.addWidget(self.table)
        lay.addWidget(self.empty)
        lay.addWidget(bb)
        self.product.currentIndexChanged.connect(self.refresh)
        self.refresh()

    @guarded("Compras")
    def refresh(self) -> None:
        prices = self._svc.compare_prices(self._actor, self.product.currentData() or 0)
        self.table.setRowCount(len(prices))
        for i, p in enumerate(prices):
            for j, v in enumerate((p.supplier_name, money(p.unit_cost), f"{p.order_date:%d/%m/%Y}", p.order_number)):
                self.table.setItem(i, j, QTableWidgetItem(v))
        self.table.resizeColumnsToContents()
        self.table.horizontalHeader().setStretchLastSection(True)
        self.empty.setVisible(not prices)


class PurchasesView(QWidget):
    COLUMNS = ("Número", "Fecha", "Proveedor", "Total", "Recibido", "Estado", "Factura prov.",
               "Vencimiento")
    PENDING = ("enviado", "parcial")
    CHIPS = {"borrador": "draft", "enviado": "open", "parcial": "open", "recibido": "done", "cancelado": "void"}

    def __init__(self, purchases: PurchasesService, suppliers: PartiesService,
                 catalog: CatalogService, actor: User, parent=None):
        super().__init__(parent)
        self._svc, self._suppliers, self._catalog, self._actor = purchases, suppliers, catalog, actor
        self._orders: list[PurchaseOrder] = []
        self._can_edit = can_edit = permissions.can(actor.role, "compras.editar")

        self.search = QLineEdit()
        self.search.setPlaceholderText("Buscar por número, proveedor o factura (Ctrl+F)…")
        self.search.setClearButtonEnabled(True)
        self.status = QComboBox()
        self.status.addItem("Todos los pedidos", None)
        self.status.addItem("Pendientes de recibir", self.PENDING)
        for k, v in STATUS_LABELS.items():
            self.status.addItem(v, (k,))
        self.status.currentIndexChanged.connect(self.refresh)
        self.search.textChanged.connect(self.refresh)
        self.table = QTableWidget(0, len(self.COLUMNS))
        self.table.setHorizontalHeaderLabels(self.COLUMNS)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        layout_columns(self.table, 2, (3, 4), chips=5)
        self.table.itemSelectionChanged.connect(self._show_step)
        self.table.doubleClicked.connect(self.open)

        top = QHBoxLayout()
        top.addWidget(self.search, 1)
        top.addWidget(self.status)
        lay = QVBoxLayout(self)
        if permissions.can(actor.role, "productos.ver"):
            prices = QPushButton("Comparar precios…")
            prices.clicked.connect(self.compare_prices)
            top.addWidget(prices)
        lay.addLayout(top)
        self.open_button = button("Abrir (Ctrl+E)", self.open)
        QShortcut(QKeySequence("Ctrl+E"), self, activated=self.open)
        row = QHBoxLayout()
        if can_edit:
            row.addWidget(primary(button("Nuevo pedido (Ctrl+N)", self.new)))
            for slot, key in ((self.new, "Ctrl+N"), (self.send, "Ctrl+Return"), (self.receive, "Ctrl+R"),
                              (self.delete_draft, "Del")):
                QShortcut(QKeySequence(key), self, activated=slot)
        row.addWidget(self.open_button)
        row.addStretch()
        self.more = more_button([
            [("Nº de factura y vencimiento…", self.supplier_invoice, "factura")],
            [("Cerrar parcial", self.close_partial, "cerrar"), ("Cancelar pedido", self.cancel, "cancelar"),
             ("Eliminar borrador (Supr)", self.delete_draft, "eliminar")]])
        if can_edit:
            row.addWidget(self.more)
        lay.addLayout(row)
        self.next = NextStep("Elija un pedido de la lista para ver el paso siguiente.")
        lay.addWidget(self.next)
        lay.addWidget(self.table)
        self.none = EmptyTable(self.table, "Aquí saldrán sus pedidos a proveedores. Antes del primero, cree el "
                               "proveedor y los productos.",
                               *(("Nuevo pedido", self.new) if can_edit else ()))
        QShortcut(QKeySequence("Ctrl+F"), self, activated=self.search.setFocus)
        QShortcut(QKeySequence("F5"), self, activated=self.refresh)
        self.refresh()

    # ---------- utilidades ----------
    @guarded("Compras")
    def refresh(self) -> None:
        """Vuelve a leer la lista. Sigue elegido el mismo pedido."""
        chosen = self._current().id if self._current() else None
        self._orders = self._svc.search(self._actor, self.status.currentData(), None,
                                        self.search.text())
        self.table.blockSignals(True)
        self.table.setRowCount(len(self._orders))
        for i, o in enumerate(self._orders):
            vals = (o.display_number, f"{o.order_date:%d/%m/%Y}" if o.order_date else "",
                    o.supplier_name or "", money(o.total), money(o.received_total),
                    STATUS_LABELS[o.status], o.invoices or o.supplier_invoice_ref or "",
                    f"{o.due_date:%d/%m/%Y}" if o.due_date else "")
            for j, v in enumerate(vals):
                self.table.setItem(i, j, chip(v, self.CHIPS[o.status]) if j == 5 else QTableWidgetItem(v))
        self.none.explain(bool(self.search.text() or self.status.currentData()))
        select_row(self.table, next((i for i, o in enumerate(self._orders) if o.id == chosen), None))
        self.table.blockSignals(False)
        self._show_step()

    def _current(self) -> PurchaseOrder | None:
        r = self.table.currentRow()
        return self._orders[r] if 0 <= r < len(self._orders) else None

    def _show_step(self) -> None:
        """Ajusta la franja y las acciones al pedido elegido."""
        o = self._current()
        self.open_button.setEnabled(o is not None)
        allow_actions(self.more, allowed_actions(o) if o else ())
        if o is None:
            self.next.show_step()
            return
        step = next_step(o) if self._can_edit else None
        receive = ("Recibir mercancía (Ctrl+R)", self.receive)
        text = {
            "enviar": ("Borrador. Al enviarlo recibe su número y ya no se puede modificar.",
                       "Enviar (Ctrl+Enter)", self.send),
            "recibir": (("Enviado al proveedor. Cuando llegue la mercancía, anótela." if o.status == "enviado"
                         else "Falta mercancía por llegar. Si no va a venir, ciérrelo en «Más acciones»."), *receive),
            "factura": ("Recibido. Falta anotar la factura del proveedor.",
                        "Nº de factura y vencimiento…", self.supplier_invoice),
        }.get(step, (f"{STATUS_LABELS[o.status]}. No tiene más pasos pendientes para usted.",))
        self.next.show_step(f"{o.display_number}, {o.supplier_name or ''}", *text)

    def _selected(self) -> PurchaseOrder | None:
        r = self.table.currentRow()
        if r < 0:
            QMessageBox.information(self, "Compras", "Seleccione un pedido de la lista.")
            return None
        return self._orders[r]

    def _run(self, action, ok_message: str | None = None) -> bool:
        try:
            action()
        except AppError as exc:
            QMessageBox.warning(self, "Compras", str(exc))
            self.refresh()
            return False
        if ok_message:
            QMessageBox.information(self, "Compras", ok_message)
        self.refresh()
        return True

    def _products(self):
        return [p for p in self._catalog.search(self._actor) if p.kind == "producto"]

    @guarded("Compras")
    def compare_prices(self) -> None:
        products = self._products()
        PricesDialog(self._svc, self._actor, products, self).exec()

    # ---------- acciones ----------
    def _edit_loop(self, order: PurchaseOrder) -> None:
        dlg = PurchaseDialog(order, self._suppliers.search(self._actor), self._products(),
                             parent=self)
        save_loop(self, dlg, "Compras", lambda: self._svc.save_draft(self._actor, dlg.value()))
        self.refresh()

    def new(self) -> None:
        self._edit_loop(PurchaseOrder())

    def open(self) -> None:
        o = self._selected()
        if not o:
            return
        full = self._svc.get(self._actor, o.id)
        if full.status == "borrador" and permissions.can(self._actor.role, "compras.editar"):
            self._edit_loop(full)
        else:
            PurchaseDialog(full, [], [], self._svc.receipts(self._actor, o.id), readonly=True,
                           parent=self).exec()

    def send(self) -> None:
        o = self._selected()
        if o and QMessageBox.question(
                self, "Enviar pedido",
                "¿Enviar el pedido al proveedor? Se le asignará su número y no podrá modificarse."
        ) == QMessageBox.StandardButton.Yes:
            self._run(lambda: self._svc.send(self._actor, o.id))

    @guarded("Compras")
    def receive(self) -> None:
        o = self._selected()
        if not o:
            return
        full = self._svc.get(self._actor, o.id)
        if full.status not in ("enviado", "parcial"):
            QMessageBox.information(self, "Compras", "Solo se recibe mercancía de pedidos "
                                    "enviados o parcialmente recibidos.")
            return
        dlg = ReceiveDialog(full, self)
        save_loop(self, dlg, "Compras", lambda: self._svc.receive(self._actor, o.id, dlg.quantities(), dlg.notes.text()), "Recepción registrada y stock actualizado.")
        self.refresh()

    def close_partial(self) -> None:
        o = self._selected()
        if o and QMessageBox.question(
                self, "Cerrar pedido", "¿Dar el pedido por recibido? No se esperará el resto."
        ) == QMessageBox.StandardButton.Yes:
            self._run(lambda: self._svc.close_partial(self._actor, o.id))

    def cancel(self) -> None:
        o = self._selected()
        if o and QMessageBox.question(self, "Cancelar", f"¿Cancelar {o.display_number}?") == \
                QMessageBox.StandardButton.Yes:
            self._run(lambda: self._svc.cancel(self._actor, o.id))

    def delete_draft(self) -> None:
        o = self._selected()
        if o and QMessageBox.question(self, "Eliminar", "¿Eliminar este borrador?") == \
                QMessageBox.StandardButton.Yes:
            self._run(lambda: self._svc.delete_draft(self._actor, o.id))

    def supplier_invoice(self) -> None:
        o = self._selected()
        if not o:
            return
        dlg = QDialog(self)
        dlg.setWindowTitle(f"Factura del proveedor — {o.display_number}")
        ref = QLineEdit(o.supplier_invoice_ref or "")
        has_due = QCheckBox("Vencimiento:")
        due = QDateEdit(QDate(o.due_date) if o.due_date else QDate.currentDate().addDays(30))
        due.setCalendarPopup(True)
        due.setDisplayFormat("dd/MM/yyyy")
        has_due.setChecked(o.due_date is not None)
        form = QFormLayout()
        form.addRow("Nº de factura:", ref)
        form.addRow(has_due, due)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Save |
                              QDialogButtonBox.StandardButton.Cancel)
        bb.accepted.connect(dlg.accept)
        bb.rejected.connect(dlg.reject)
        lay = QVBoxLayout(dlg)
        lay.addLayout(form)
        lay.addWidget(bb)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self._run(lambda: self._svc.set_supplier_invoice(
                self._actor, o.id, ref.text(), due.date().toPython() if has_due.isChecked() else None))
