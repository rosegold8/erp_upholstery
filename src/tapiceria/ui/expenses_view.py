"""Gastos y facturas recibidas: lista, ficha con adjuntos y categorías."""
from __future__ import annotations

import tempfile
from dataclasses import replace
from decimal import Decimal
from pathlib import Path

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices, QKeySequence, QShortcut
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QFileDialog, QFormLayout, QHBoxLayout, QInputDialog,
                               QLabel, QLineEdit, QListWidget, QListWidgetItem, QMessageBox, QPushButton, QVBoxLayout,
                               QWidget)

from ..core import permissions
from ..core.errors import AppError
from ..core.models import User
from ..domain.accounting import METHOD_LABELS, METHODS
from ..domain.expenses import KIND_LABELS, ExpenseCategory, ExpenseLine, SupplierInvoice, clean_expense_line
from ..domain.reports import money
from ..domain.tax import compute_totals, percent
from ..services.expenses import ExpensesService
from ..services.parties import PartiesService
from . import theme
from .widgets import (EmptyTable, FormDialog, Group, SearchCombo, TotalBox, VatCombo, attempt, date_edit, dec, dialog_buttons, fill, guarded, layout_columns, party_labels, primary, save_loop,
                      spin, table)

TITLE = "Gastos"


class ExpenseLineDialog(QDialog):
    def __init__(self, categories: list[ExpenseCategory], line: ExpenseLine | None = None, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Línea de gasto")
        self.setMinimumWidth(470)
        self._categories = {c.id: c for c in categories}
        self._line = line
        self.category = QComboBox()
        for c in categories:
            self.category.addItem(c.name, c.id)
        if line and line.category_id not in self._categories:      # categoría retirada
            self.category.addItem(line.category_name, line.category_id)
        self.description = QLineEdit(line.description if line else "")
        self.description.setPlaceholderText("Opcional: si se deja vacío, el nombre de la categoría")
        self.base = spin(line.base if line else 0, maximum=9999999.99, minimum=-9999999.99)
        self.rate = VatCombo(line.vat_rate if line else Decimal("21"))
        self.vat = spin(line.line_vat if line else 0, maximum=9999999.99, minimum=-9999999.99)
        self.vat_pct = spin(line.vat_pct if line else 100, maximum=100, suffix=" %")
        self.expense_pct = spin(line.expense_pct if line else 100, maximum=100, suffix=" %")
        self.asset = QCheckBox("Es un bien de inversión (máquina, furgoneta, mobiliario…)")
        self.asset_start = date_edit(line.asset_start if line else None)
        self.asset_pct = spin((line.asset_pct or 0) if line else 0, maximum=100, suffix=" % al año")
        self.asset.setChecked(bool(line and line.is_asset))
        self.asset.toggled.connect(self._toggle_asset)
        form = QFormLayout()
        form.addRow("&Categoría:", self.category)
        form.addRow("C&oncepto:", self.description)
        form.addRow("&Base imponible:", self.base)
        form.addRow("Tipo de &IVA:", self.rate)
        form.addRow("C&uota de IVA:", self.vat)
        form.addRow("IVA que se deduce:", self.vat_pct)
        form.addRow("Gasto que se deduce:", self.expense_pct)
        form.addRow(self.asset)
        form.addRow("En uso desde:", self.asset_start)
        form.addRow("Amortización:", self.asset_pct)
        hint = QLabel("Los porcentajes se toman de la categoría. Consúltelos con su gestoría.")
        hint.setWordWrap(True)
        lay = QVBoxLayout(self)
        lay.addLayout(form)
        lay.addWidget(hint)
        lay.addWidget(dialog_buttons(self))
        if line:
            self.category.setCurrentIndex(self.category.findData(line.category_id))
        else:
            self._category_defaults()
        self.category.currentIndexChanged.connect(self._category_defaults)
        self.base.valueChanged.connect(self._suggest_vat)
        self.rate.currentIndexChanged.connect(self._suggest_vat)
        self._toggle_asset()

    def _toggle_asset(self) -> None:
        for w in (self.asset_start, self.asset_pct):
            w.setEnabled(self.asset.isChecked())

    def _category_defaults(self) -> None:
        c = self._categories.get(self.category.currentData())
        if c:
            self.vat_pct.setValue(float(c.vat_pct))
            self.expense_pct.setValue(float(c.expense_pct))

    def _suggest_vat(self) -> None:
        self.vat.setValue(float(percent(dec(self.base), self.rate.currentData())))

    def value(self) -> ExpenseLine:
        asset = self.asset.isChecked()
        return ExpenseLine(
            self.category.currentData() or 0, dec(self.base), self.rate.currentData(), dec(self.vat),
            self.description.text(), dec(self.vat_pct), dec(self.expense_pct),
            self.asset_start.date().toPython() if asset else None, dec(self.asset_pct) if asset else None,
            self.category.currentText())

    def accept(self) -> None:
        try:
            clean_expense_line(self.value(), 1)
        except AppError as exc:
            QMessageBox.warning(self, TITLE, str(exc).removeprefix("Línea 1: "))
            return
        super().accept()


class ExpenseDialog(FormDialog):
    """Ficha de una factura recibida. Los documentos nuevos se guardan junto con la ficha."""
    COLS = ("Categoría", "Concepto", "Base", "IVA", "Cuota", "Se deduce (IVA / gasto)", "Inversión")

    def __init__(self, svc: ExpensesService, actor: User, inv: SupplierInvoice, suppliers, documents=(),
                 parent=None):
        super().__init__(parent)
        self._svc, self._actor, self._inv = svc, actor, inv
        self._readonly = inv.voided or not permissions.can(actor.role, "gastos.editar")
        self._categories = svc.categories(actor)
        self.lines = list(inv.lines)
        self.new_documents: list[tuple[str, bytes]] = []
        self.setWindowTitle("Nuevo gasto" if inv.id is None else f"Gasto {inv.display_number}"
                            + (" (anulado)" if inv.voided else ""))
        self.resize(900, 700)

        self.supplier = SearchCombo("Escriba el nombre del proveedor")
        for s, text in zip(suppliers, party_labels(suppliers)):
            self.supplier.addItem(text, s.id)
        if inv.supplier_id and self.supplier.findData(inv.supplier_id) < 0:
            self.supplier.addItem(inv.supplier_name or "", inv.supplier_id)
        self.supplier.setCurrentIndex(self.supplier.findData(inv.supplier_id))
        self.kind = QComboBox()
        for k, label in KIND_LABELS.items():
            self.kind.addItem(label, k)
        self.kind.setCurrentIndex(self.kind.findData(inv.kind))
        self.kind.setToolTip("Sin factura no se puede deducir el IVA")
        self.number = QLineEdit(inv.number or "")
        self.invoice_date, self.posted_on = date_edit(inv.invoice_date), date_edit(inv.posted_on)
        self.posted_on.setToolTip("Decide en qué trimestre se deduce")
        self.has_due = QCheckBox("Vence el:")
        self.has_due.setChecked(inv.due_date is not None)
        self.due = date_edit(inv.due_date)
        self.due.setEnabled(self.has_due.isChecked())
        self.has_due.toggled.connect(self.due.setEnabled)
        self.withholding = spin(inv.withholding_pct, maximum=100, suffix=" %")
        self.withholding.setToolTip("Solo si la factura la lleva, por ejemplo en alquileres")
        self.withholding.valueChanged.connect(self._refresh_lines)
        self.notes = QLineEdit(inv.notes or "")
        self.paid_with = QComboBox()
        self.paid_with.addItem("Pendiente de pago", None)
        for m in METHODS:
            self.paid_with.addItem("Pagada: " + METHOD_LABELS[m].lower(), m)
        self.table = table(self.COLS)
        layout_columns(self.table, 1, (2, 3, 4, 5))
        self.empty = EmptyTable(self.table, "Todavía no hay líneas. Pulse Ins para añadir la primera.")
        self.totals = TotalBox()
        self.orders, self.documents = QListWidget(), QListWidget()
        for d in documents:
            item = QListWidgetItem(d.filename)
            item.setData(Qt.ItemDataRole.UserRole, d.id)
            self.documents.addItem(item)
        self.documents.itemDoubleClicked.connect(self.open_document)

        left, right = QFormLayout(), QFormLayout()
        left.addRow("&Proveedor:", self.supplier)
        left.addRow("&Tipo:", self.kind)
        left.addRow("&Número:", self.number)
        left.addRow("N&otas:", self.notes)
        right.addRow("&Fecha de la factura:", self.invoice_date)
        right.addRow("Fecha de &registro:", self.posted_on)
        right.addRow(self.has_due, self.due)
        right.addRow("Retención de IRPF:", self.withholding)
        if inv.id is None and permissions.can(actor.role, "contabilidad.editar"):
            right.addRow("Pago:", self.paid_with)
        head = QHBoxLayout()
        head.addWidget(Group("Quién factura", left), 3)
        head.addWidget(Group("Fechas y pago", right), 2)
        lay = QVBoxLayout(self)
        lay.setSpacing(8)
        lay.addLayout(head)
        if not self._readonly:
            lay.addLayout(self._row(("Añadir línea (Ins)", self.add_line, "Ins"), ("Editar línea", self.edit_line, None),
                                    ("Quitar línea", self.remove_line, None)))
            self.table.doubleClicked.connect(self.edit_line)
        lay.addWidget(self.table, 3)
        lay.addWidget(self.totals)
        orders_box, docs_box = QVBoxLayout(), QVBoxLayout()
        orders_box.addWidget(QLabel("Pedidos incluidos en esta factura:"))
        orders_box.addWidget(self.orders)
        docs_box.addWidget(QLabel("PDF o fotos (doble clic para abrir):"))
        docs_box.addWidget(self.documents)
        if not self._readonly:
            orders_box.addLayout(self._row(("Traer importes del pedido", self.use_order, None)))
            docs_box.addLayout(self._row(("Adjuntar…", self.attach, None), ("Quitar", self.detach, None)))
        low = QHBoxLayout()
        low.addLayout(orders_box)
        low.addLayout(docs_box)
        lay.addLayout(low, 2)
        if inv.voided:
            lay.addWidget(QLabel(f"Motivo de la anulación: {inv.void_reason}"))
        lay.addWidget(dialog_buttons(self, not self._readonly))
        if self._readonly:
            for w in (self.supplier, self.kind, self.number, self.invoice_date, self.posted_on, self.has_due,
                      self.due, self.withholding, self.notes, self.orders):
                w.setEnabled(False)
        if inv.id is not None:
            self.supplier.setEnabled(False)
        self.supplier.currentIndexChanged.connect(self._load_orders)
        self._load_orders()
        self._refresh_lines()

    def _row(self, *specs) -> QHBoxLayout:
        row = QHBoxLayout()
        for text, slot, key in specs:
            b = QPushButton(text)
            b.setAutoDefault(False)
            b.clicked.connect(slot)
            if key:
                QShortcut(QKeySequence(key), self, activated=slot)
            row.addWidget(b)
        row.addStretch()
        return row

    def _warn(self, exc) -> None:
        QMessageBox.warning(self, TITLE, str(exc))

    # ---------- líneas ----------
    def _refresh_lines(self) -> None:
        fill(self.table, [
            (ln.category_name, ln.description, money(ln.base), f"{ln.vat_rate:.0f} %", money(ln.line_vat),
             f"{ln.vat_pct:.0f} % / {ln.expense_pct:.0f} %",
             f"{ln.asset_pct:.2f} % al año".replace(".", ",") if ln.is_asset else "") for ln in self.lines])
        t = compute_totals(self.lines)
        held = percent(t.subtotal, dec(self.withholding))
        parts = [("Base", money(t.subtotal)), ("IVA", money(t.vat_total))]
        if held:
            parts += [("Total", money(t.total)), ("Retención", money(-held))]
        self.totals.show_total(parts, "A PAGAR" if held else "TOTAL", money(t.total - held))
        self.empty.explain()

    def add_line(self) -> None:
        dlg = ExpenseLineDialog(self._categories, parent=self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self.lines.append(dlg.value())
            self._refresh_lines()

    def edit_line(self) -> None:
        r = self.table.currentRow()
        if r >= 0:
            dlg = ExpenseLineDialog(self._categories, self.lines[r], self)
            if dlg.exec() == QDialog.DialogCode.Accepted:
                self.lines[r] = dlg.value()
                self._refresh_lines()

    def remove_line(self) -> None:
        r = self.table.currentRow()
        if r >= 0:
            del self.lines[r]
            self._refresh_lines()

    # ---------- pedidos ----------
    def _load_orders(self) -> None:
        self.orders.clear()
        supplier_id = self.supplier.currentData()
        if not supplier_id:
            return
        try:
            orders = self._svc.linkable_orders(self._actor, supplier_id)
        except AppError as exc:
            return self._warn(exc)
        for o in orders:
            mine = o.id in self._inv.order_ids
            if o.invoices and not mine and self._readonly:
                continue
            item = QListWidgetItem(f"{o.number} · recibido {money(o.received_total)}"
                                   + (f" · ya en {o.invoices}" if o.invoices and not mine else ""))
            item.setData(Qt.ItemDataRole.UserRole, o.id)
            item.setCheckState(Qt.CheckState.Checked if mine else Qt.CheckState.Unchecked)
            self.orders.addItem(item)

    def order_ids(self) -> tuple[int, ...]:
        items = (self.orders.item(i) for i in range(self.orders.count()))
        return tuple(i.data(Qt.ItemDataRole.UserRole) for i in items if i.checkState() == Qt.CheckState.Checked)

    def use_order(self) -> None:
        """Añade como líneas lo recibido en el pedido seleccionado y lo marca."""
        item = self.orders.currentItem()
        if item is None:
            return self._warn("Seleccione un pedido de la lista.")
        try:
            draft = self._svc.from_order(self._actor, item.data(Qt.ItemDataRole.UserRole))
        except AppError as exc:
            return self._warn(exc)
        item.setCheckState(Qt.CheckState.Checked)
        self.lines += draft.lines
        if draft.number and not self.number.text().strip():
            self.number.setText(draft.number)
        self._refresh_lines()

    # ---------- documentos ----------
    def attach(self) -> None:
        paths, _ = QFileDialog.getOpenFileNames(self, "Adjuntar documento", "", "PDF e imágenes (*.pdf *.jpg *.jpeg *.png)")
        for p in paths:
            try:
                data = Path(p).read_bytes()
            except OSError as exc:
                self._warn(f"No se pudo leer el fichero:\n{exc}")
                continue
            doc = (Path(p).name, data)
            self.new_documents.append(doc)
            item = QListWidgetItem(f"{doc[0]} (sin guardar)")
            item.setData(Qt.ItemDataRole.UserRole, doc)
            self.documents.addItem(item)

    def detach(self) -> None:
        item = self.documents.currentItem()
        if item is None:
            return self._warn("Seleccione un documento de la lista.")
        ref = item.data(Qt.ItemDataRole.UserRole)
        if isinstance(ref, int):
            if QMessageBox.question(self, TITLE, f"¿Eliminar «{item.text()}»? No se podrá recuperar.") != \
                    QMessageBox.StandardButton.Yes:
                return
            try:
                self._svc.delete_document(self._actor, ref)
            except AppError as exc:
                return self._warn(exc)
        else:
            self.new_documents = [d for d in self.new_documents if d != tuple(ref)]
        self.documents.takeItem(self.documents.row(item))

    def open_document(self, item: QListWidgetItem) -> None:
        ref = item.data(Qt.ItemDataRole.UserRole)
        if not isinstance(ref, int):
            return self._warn("Guarde primero la ficha para abrir este documento.")
        try:
            doc = self._svc.document(self._actor, ref)
            path = Path(tempfile.mkdtemp(prefix="tapiceria_")) / doc.filename
            path.write_bytes(doc.data)
        except (AppError, OSError) as exc:
            return self._warn(exc)
        if not QDesktopServices.openUrl(QUrl.fromLocalFile(str(path))):
            self._warn(f"No hay ningún programa para abrirlo. Se ha guardado en:\n{path}")

    def value(self) -> SupplierInvoice:
        self.supplier.settle()                    # sus pedidos, y no los del que estaba antes
        return replace(
            self._inv, supplier_id=self.supplier.currentData() or 0, lines=self.lines,
            kind=self.kind.currentData(), number=self.number.text(),
            invoice_date=self.invoice_date.date().toPython(), posted_on=self.posted_on.date().toPython(),
            due_date=self.due.date().toPython() if self.has_due.isChecked() else None,
            withholding_pct=dec(self.withholding), notes=self.notes.text(), order_ids=self.order_ids())


class CategoriesDialog(QDialog):
    """Categorías de gasto con sus porcentajes deducibles habituales."""

    def __init__(self, svc: ExpensesService, actor: User, parent=None):
        super().__init__(parent)
        self._svc, self._actor = svc, actor
        self.setWindowTitle("Categorías de gasto")
        self.resize(680, 460)
        self.table = table(("Categoría", "IVA que se deduce", "Gasto que se deduce", "Cuenta", "En uso"))
        self.table.currentCellChanged.connect(self._load)
        self.name = QLineEdit()
        self.vat_pct, self.expense_pct = spin(100, maximum=100, suffix=" %"), spin(100, maximum=100, suffix=" %")
        self.account = QComboBox()
        for a in svc.expense_accounts(actor):
            self.account.addItem(f"{a.code} {a.name}", a.code)
        self.active = QCheckBox("En uso")
        form = QFormLayout()
        form.addRow("&Nombre:", self.name)
        form.addRow("&IVA que se deduce:", self.vat_pct)
        form.addRow("&Gasto que se deduce:", self.expense_pct)
        form.addRow("&Cuenta contable:", self.account)
        form.addRow(self.active)
        row = QHBoxLayout()
        for text, slot in (("Nueva", self.new), ("Guardar categoría", self.save)):
            b = QPushButton(text)
            b.setAutoDefault(False)
            b.clicked.connect(slot)
            row.addWidget(b)
        row.addStretch()
        lay = QVBoxLayout(self)
        lay.addWidget(self.table)
        lay.addLayout(form)
        lay.addWidget(QLabel("Los porcentajes se aplican a los gastos nuevos, no a los ya registrados. La cuenta "
                             "contable cambia en todos los periodos sin cerrar."))
        lay.addLayout(row)
        lay.addWidget(dialog_buttons(self, False))
        self._id = None
        self.refresh()
        self.new()

    def refresh(self) -> None:
        self._rows = self._svc.categories(self._actor, include_inactive=True)
        fill(self.table, [(c.name, f"{c.vat_pct:.0f} %", f"{c.expense_pct:.0f} %", c.account,
                            "Sí" if c.active else "No")
                           for c in self._rows], numeric=(1, 2))

    def _load(self, row: int, *_) -> None:
        if 0 <= row < len(self._rows):
            c = self._rows[row]
            self._id = c.id
            self.name.setText(c.name)
            self.vat_pct.setValue(float(c.vat_pct))
            self.expense_pct.setValue(float(c.expense_pct))
            self.account.setCurrentIndex(self.account.findData(c.account))
            self.active.setChecked(c.active)

    def new(self) -> None:
        self.table.setCurrentCell(-1, -1)
        self._id = None
        self.name.clear()
        self.vat_pct.setValue(100)
        self.expense_pct.setValue(100)
        self.account.setCurrentIndex(self.account.findData("629"))
        self.active.setChecked(True)

    @guarded(TITLE)
    def save(self) -> None:
        self._svc.save_category(self._actor, ExpenseCategory(
            self.name.text(), dec(self.vat_pct), dec(self.expense_pct), self.active.isChecked(), self._id,
            self.account.currentData()))
        self.refresh()
        self.new()


class ExpensesView(QWidget):
    COLUMNS = ("Registro", "Fecha", "Proveedor", "Número", "Concepto", "Total", "Pendiente", "Vence", "Adjuntos",
               "Estado")

    def __init__(self, svc: ExpensesService, suppliers: PartiesService, actor: User, parent=None):
        super().__init__(parent)
        self._svc, self._suppliers, self._actor = svc, suppliers, actor
        self._rows: list[SupplierInvoice] = []
        self.search = QLineEdit()
        self.search.setPlaceholderText("Buscar por proveedor, número o concepto (Ctrl+F)…")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self.refresh)
        self.category = QComboBox()
        self._load_categories()
        self.category.currentIndexChanged.connect(self.refresh)
        self.show_void = QCheckBox("Mostrar anulados")
        self.show_void.toggled.connect(self.refresh)
        self.table = table(self.COLUMNS)
        layout_columns(self.table, 4, (5, 6, 8))
        self.table.doubleClicked.connect(self.open)
        top = QHBoxLayout()
        top.addWidget(self.search, 1)
        top.addWidget(self.category)
        top.addWidget(self.show_void)
        row = QHBoxLayout()
        specs = [("Abrir (Ctrl+E)", self.open, "Ctrl+E")]
        if permissions.can(actor.role, "gastos.editar"):
            specs = [("Nuevo gasto (Ctrl+N)", self.new, "Ctrl+N"), *specs, ("Anular…", self.void, None),
                     ("Categorías… (Ctrl+G)", self.edit_categories, "Ctrl+G")]
        for text, slot, key in specs:
            b = QPushButton(text)
            b.clicked.connect(slot)
            if key == "Ctrl+N":
                primary(b)
            if key:
                QShortcut(QKeySequence(key), self, activated=slot)
            row.addWidget(b)
        row.addStretch()
        lay = QVBoxLayout(self)
        lay.addLayout(top)
        lay.addLayout(row)
        lay.addWidget(self.table)
        self.empty = EmptyTable(self.table, "Aquí saldrán las facturas de sus proveedores y los demás gastos.",
                                *(("Nuevo gasto", self.new) if permissions.can(actor.role, "gastos.editar") else ()))
        QShortcut(QKeySequence("Ctrl+F"), self, activated=self.search.setFocus)
        QShortcut(QKeySequence("F5"), self, activated=self.refresh)
        self.refresh()

    def _load_categories(self) -> None:
        current = self.category.currentData()
        self.category.blockSignals(True)
        self.category.clear()
        self.category.addItem("Todas las categorías", None)
        for c in self._svc.categories(self._actor, include_inactive=True):
            self.category.addItem(c.name, c.id)
        self.category.setCurrentIndex(max(0, self.category.findData(current)))
        self.category.blockSignals(False)

    @guarded(TITLE)
    def refresh(self) -> None:
        self._rows = self._svc.search(self._actor, self.search.text(), self.category.currentData(),
                                      include_voided=self.show_void.isChecked())
        fill(self.table, [
            (f"{i.posted_on:%d/%m/%Y}", f"{i.invoice_date:%d/%m/%Y}", i.supplier_name, i.display_number,
             i.concept, money(i.total), "" if i.voided else money(i.pending),
             f"{i.due_date:%d/%m/%Y}" if i.due_date else "", i.attachments or "",
             "Anulado" if i.voided else "Pagado" if i.pending <= 0 else "Pendiente") for i in self._rows],
             colors=[theme.color("muted") if i.voided else None for i in self._rows])
        self.empty.explain(bool(self.search.text() or self.category.currentData()))

    def _selected(self) -> SupplierInvoice | None:
        r = self.table.currentRow()
        if r < 0:
            QMessageBox.information(self, TITLE, "Seleccione un gasto de la lista.")
            return None
        return self._rows[r]

    @guarded(TITLE)
    def _edit(self, inv: SupplierInvoice, documents=()) -> None:
        dlg = ExpenseDialog(self._svc, self._actor, inv, self._suppliers.search(self._actor), documents, self)
        save_loop(self, dlg, TITLE, lambda: self._svc.save(self._actor, dlg.value(), dlg.paid_with.currentData(), dlg.new_documents))
        self.refresh()

    def new(self) -> None:
        self._edit(SupplierInvoice())

    def open(self) -> None:
        sel = self._selected()
        if sel:
            try:
                inv, docs = self._svc.get(self._actor, sel.id), self._svc.documents(self._actor, sel.id)
            except AppError as exc:
                QMessageBox.warning(self, TITLE, str(exc))
                return
            self._edit(inv, docs)

    def void(self) -> None:
        sel = self._selected()
        if not sel:
            return
        reason, ok = QInputDialog.getText(self, "Anular gasto", f"Se anulará {sel.display_number} de "
                                          f"{sel.supplier_name}. Seguirá en la lista de anulados.\nMotivo:")
        if ok:
            attempt(self, TITLE, lambda: self._svc.void(self._actor, sel.id, reason))
            self.refresh()

    def edit_categories(self) -> None:
        CategoriesDialog(self._svc, self._actor, self).exec()
        self._load_categories()
        self.refresh()
