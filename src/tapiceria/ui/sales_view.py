"""Ventas y facturación: listado, editor de documentos, emisión, conversión y PDF."""
from __future__ import annotations

from dataclasses import replace
from decimal import Decimal
from typing import Callable

from PySide6.QtCore import QDate, Signal
from PySide6.QtGui import QAction, QKeySequence, QShortcut
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QDateEdit, QDialog, QDialogButtonBox,
                               QFileDialog, QFormLayout, QHBoxLayout, QInputDialog, QLabel, QLineEdit,
                               QMenu, QMessageBox, QPlainTextEdit, QPushButton, QTableWidget, QTableWidgetItem,
                               QToolButton, QVBoxLayout, QWidget)

from ..core import permissions
from ..core.errors import AppError
from ..core.models import User
from ..domain.accounting import METHOD_LABELS
from ..domain.reports import money, qty
from ..domain.sales import DOC_TYPES, LABELS, STATUS_LABELS, DocLine, SalesDocument, advance_lines, clean_line
from ..domain.tax import compute_totals
from ..reports.document_pdf import build_document_pdf
from ..services.billing import BillingService
from ..services.catalog import CatalogService
from ..services.estimates import EstimatesService
from ..services.furniture import FurnitureService
from ..services.parties import PartiesService
from ..services.sales import SalesService
from .estimate_dialog import EstimateDialog, PieceTypesDialog
from .furniture_view import create_furniture
from .widgets import (EmptyTable, FormDialog, Group, NextStep, NumberEdit, SearchCombo, TotalBox, VatCombo, allow_actions, button, chip, guarded, layout_columns, more_button, party_labels, primary,
                      save_loop, select_row, spin)


class LineDialog(QDialog):
    def __init__(self, products, line: DocLine | None = None, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Línea del documento")
        self.setMinimumWidth(460)
        ln = line or DocLine()
        self._products = {p.id: p for p in products}
        self.product = SearchCombo("Escriba la referencia o el nombre")
        self.product.addItem("(línea libre, sin producto)", None)
        for p in products:
            self.product.addItem(f"{p.reference} — {p.name}", p.id)
        self.product.setCurrentIndex(max(0, self.product.findData(ln.product_id)))
        self.description = QLineEdit(ln.description)
        self.qty = spin(ln.quantity, 3, 999999, "")
        self.price = spin(ln.unit_price)
        self.discount = spin(ln.discount_pct, maximum=100, suffix=" %")
        self.vat = VatCombo(ln.vat_rate)
        self.product.currentIndexChanged.connect(self._on_product)
        form = QFormLayout()
        form.addRow("&Producto:", self.product)
        form.addRow("&Descripción *:", self.description)
        form.addRow("&Cantidad:", self.qty)
        form.addRow("&Precio unitario (sin IVA):", self.price)
        form.addRow("De&scuento:", self.discount)
        form.addRow("&IVA:", self.vat)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok |
                              QDialogButtonBox.StandardButton.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay = QVBoxLayout(self)
        lay.addLayout(form)
        lay.addWidget(bb)

    @guarded("Línea del documento")
    def accept(self) -> None:
        try:
            clean_line(self.value(), 1)
        except AppError as exc:
            raise AppError(str(exc).removeprefix("Línea 1: ").capitalize()) from exc
        super().accept()

    def _on_product(self) -> None:
        p = self._products.get(self.product.currentData())
        if p:
            self.description.setText(p.name)
            self.price.setValue(float(p.sale_price))
            self.vat.set_rate(p.vat_rate)
            if self.qty.value() == 0:
                self.qty.setValue(1)

    def value(self) -> DocLine:
        return DocLine(
            description=self.description.text(), quantity=Decimal(f"{self.qty.value():.3f}"),
            unit_price=Decimal(f"{self.price.value():.2f}"),
            discount_pct=Decimal(f"{self.discount.value():.2f}"),
            vat_rate=self.vat.currentData(), product_id=self.product.currentData())


class DocumentDialog(FormDialog):
    COLS = ("Descripción", "Mueble", "Cantidad", "Precio", "Dto.", "IVA", "Importe")
    NEW_FURNITURE = "Crear un mueble nuevo…"

    def __init__(self, doc: SalesDocument, customers, products, readonly: bool = False,
                 parent=None, estimates: EstimatesService | None = None, actor: User | None = None,
                 furniture: FurnitureService | None = None):
        super().__init__(parent)
        self._estimates, self._actor, self._furniture = estimates, actor, furniture
        self._customers = customers
        self._doc, self._products, self._readonly = doc, products, readonly
        self.lines: list[DocLine] = list(doc.lines)
        self.setWindowTitle(f"{doc.label} {doc.display_number}")
        self.resize(900, 640)
        self.customer = SearchCombo("Escriba el nombre o el NIF del cliente")
        for c, text in zip(customers, party_labels(customers)):
            self.customer.addItem(text, c.id)
        idx = self.customer.findData(doc.customer_id)
        if idx < 0 and doc.customer_id and doc.customer_name:   # cliente dado de baja
            self.customer.addItem(doc.customer_name, doc.customer_id)
            idx = self.customer.count() - 1
        self.customer.setCurrentIndex(idx)             # en uno nuevo hay que elegirlo: ninguno sale puesto
        self.notes = QPlainTextEdit(doc.notes or "")
        self.notes.setFixedHeight(54)
        self.notes.setTabChangesFocus(True)
        self.table = QTableWidget(0, len(self.COLS))
        self.table.setHorizontalHeaderLabels(self.COLS)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        layout_columns(self.table, 0, (2, 3, 4, 5, 6))
        self.empty = EmptyTable(self.table, "Todavía no hay líneas. Pulse Ctrl+T para un trabajo de tapicería o Ins para "
                                "una línea suelta.")
        self.totals = TotalBox()
        form = QFormLayout()
        form.addRow("&Cliente:", self.customer)
        form.addRow("&Notas:", self.notes)
        self.delivered = QCheckBox("Entregado el")
        self.delivery = QDateEdit(QDate(doc.operation_date) if doc.operation_date else QDate.currentDate())
        self.delivery.setCalendarPopup(True)
        self.delivery.setDisplayFormat("dd/MM/yyyy")
        self.delivery.setEnabled(False)
        self.delivered.toggled.connect(self.delivery.setEnabled)
        self.delivered.setChecked(doc.operation_date is not None)
        if doc.doc_type == "factura":
            row = QHBoxLayout()
            row.addWidget(self.delivered)
            row.addWidget(self.delivery)
            row.addWidget(QLabel("(márquelo si no es el día de la factura)"))
            row.addStretch()
            form.addRow("Entrega:", row)
        lay = QVBoxLayout(self)
        lay.setSpacing(10)
        lay.addWidget(Group("Para quién", form))
        if not readonly:
            row = QHBoxLayout()
            for text, slot, key in (("Añadir trabajo de tapicería (Ctrl+T)", self.add_work, "Ctrl+T"),
                                    ("Añadir línea (Ins)", self.add_line, "Ins"),
                                    ("Editar línea", self.edit_line, None),
                                    ("Mueble de la línea…", self.pick_furniture, None),
                                    ("Quitar línea (Supr)", self.remove_line, "Del")):
                b = QPushButton(text)
                b.setAutoDefault(False)
                b.clicked.connect(slot)
                if key:
                    QShortcut(QKeySequence(key), self, activated=slot)
                row.addWidget(b)
            row.addStretch()
            lay.addLayout(row)
            self.table.doubleClicked.connect(self.edit_line)
        elif any(ln.estimate_id for ln in doc.lines) and estimates and \
                permissions.can(actor.role, "presupuestos.ver_margen"):
            row = QHBoxLayout()
            b = QPushButton("Ver coste y margen de la línea…")
            b.clicked.connect(self.show_work)
            row.addWidget(b)
            row.addStretch()
            lay.addLayout(row)
        lay.addWidget(self.table, 1)
        lay.addWidget(self.totals)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Close if readonly else
                              QDialogButtonBox.StandardButton.Save |
                              QDialogButtonBox.StandardButton.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        if readonly:
            self.customer.setEnabled(False)
            self.notes.setReadOnly(True)
            self.delivered.setEnabled(False)
            self.delivery.setEnabled(False)
        else:
            bb.button(QDialogButtonBox.StandardButton.Save).setText("Guardar (Ctrl+S)")
            QShortcut(QKeySequence("Ctrl+S"), self, activated=self.accept)
        self._fill()

    def _fill(self) -> None:
        cleaned = []
        for i, ln in enumerate(self.lines, start=1):
            if self._readonly or ln.advance_id:         # importes ya fijados: no se recalculan
                cleaned.append(ln)
                continue
            try:
                cleaned.append(clean_line(ln, i))
            except AppError:
                cleaned.append(ln)
        self.table.setRowCount(len(cleaned))
        for i, ln in enumerate(cleaned):
            vals = (ln.description, ln.furniture_name, qty(ln.quantity), money(ln.unit_price),
                    f"{ln.discount_pct:.0f} %" if ln.discount_pct else "",
                    f"{ln.vat_rate:.0f} %", money(ln.line_subtotal))
            for j, v in enumerate(vals):
                self.table.setItem(i, j, QTableWidgetItem(v))
        t = compute_totals(cleaned)
        several = len(t.breakdown) > 1
        parts = [part for rate, (b, v) in t.breakdown.items()
                 for part in ((f"Base al {rate:.0f} %" if several else "Base", money(b)), (f"IVA {rate:.0f} %", money(v)))]
        self.totals.show_total(parts, "TOTAL", money(t.total))
        self.empty.explain()

    def add_line(self) -> None:
        dlg = LineDialog(self._products, parent=self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self.lines.append(dlg.value())
            self._fill()

    def _replace(self, r: int, new: DocLine) -> None:
        """Cambia una línea sin perder su mueble."""
        old = self.lines[r]
        self.lines[r] = replace(new, furniture_id=old.furniture_id, furniture_name=old.furniture_name)

    def edit_line(self) -> None:
        r = self.table.currentRow()
        if r < 0 or self._is_advance(r):
            return
        if self.lines[r].estimate_id or self.lines[r].estimate:
            self._work(r)
            return
        dlg = LineDialog(self._products, self.lines[r], self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self._replace(r, dlg.value())
            self._fill()

    def add_work(self) -> None:
        self._work(None)

    def show_work(self) -> None:
        r = self.table.currentRow()
        if r < 0 or not self.lines[r].estimate_id:
            QMessageBox.information(self, "Coste y margen", "Seleccione una línea de un trabajo de tapicería. Las "
                                    "demás no guardan su cálculo.")
            return
        self._work(r)

    @guarded("Trabajo de tapicería")
    def _work(self, r: int | None) -> None:
        """Abre el cálculo de tapicería de una línea, o uno nuevo."""
        ln = self.lines[r] if r is not None else DocLine()
        e = ln.estimate or (self._estimates.get(self._actor, ln.estimate_id) if ln.estimate_id else None)
        dlg = EstimateDialog(self._estimates, self._actor, self._products, e, ln.vat_rate, self._readonly, self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            if r is None:
                self.lines.append(dlg.value())
            else:
                self._replace(r, dlg.value())
            self._fill()

    @guarded("Mueble")
    def pick_furniture(self) -> None:
        """Elige o crea el mueble de la línea, entre los del cliente del documento."""
        r = self.table.currentRow()
        customer = self.customer.currentData()
        if r < 0 or not customer:
            QMessageBox.information(self, "Mueble", "Elija el cliente y seleccione una línea.")
            return
        if self._is_advance(r):
            return
        items = self._furniture.search(self._actor, customer_id=customer)
        names = ["(ninguno)", *(f"{f.code}. {f.name}" for f in items), self.NEW_FURNITURE]
        current = next((i for i, f in enumerate(items, start=1) if f.id == self.lines[r].furniture_id),
                       0 if items else len(names) - 1)
        choice, ok = QInputDialog.getItem(self, "Mueble de la línea", "Mueble del cliente:", names, current, False)
        if not ok:
            return
        item_id, name = None, ""
        if choice == self.NEW_FURNITURE:
            item_id = create_furniture(self, self._furniture, self._actor, self._customers, customer)
            if item_id is None:
                return
            name = self._furniture.get(self._actor, item_id)[0].name
        elif choice != names[0]:
            f = items[names.index(choice) - 1]
            item_id, name = f.id, f.name
        self.lines[r] = replace(self.lines[r], furniture_id=item_id, furniture_name=name)
        self._fill()

    def remove_line(self) -> None:
        r = self.table.currentRow()
        if r >= 0 and not self._is_advance(r):
            del self.lines[r]
            self._fill()

    def _is_advance(self, r: int) -> bool:
        if not self.lines[r].advance_id:
            return False
        QMessageBox.information(self, "Adelanto", "Esta línea descuenta un adelanto ya facturado y no "
                                "se puede cambiar. Si el adelanto estaba mal, rectifique su factura.")
        return True

    def value(self) -> SalesDocument:
        d = self._doc
        return SalesDocument(
            id=d.id, doc_type=d.doc_type, customer_id=self.customer.currentData() or 0,
            lines=self.lines, notes=self.notes.toPlainText(), parent_id=d.parent_id,
            operation_date=self.delivery.date().toPython() if self.delivered.isChecked() else None)


class AdvanceDialog(QDialog):
    """Porcentaje del adelanto y forma de cobro, con el importe a la vista."""

    def __init__(self, order: SalesDocument, pct: Decimal, done: Decimal, can_collect: bool,
                 can_set_default: bool, parent=None):
        super().__init__(parent)
        self._order = order
        self.setWindowTitle(f"Adelanto del pedido {order.full_number}")
        text = f"{order.customer_name}\nTotal del pedido: {money(order.total)}"
        if done:
            text += f"\nYa facturado en adelantos: {money(done)}"
        self.pct = NumberEdit()
        self.pct.setDecimals(2)
        self.pct.setRange(0.01, 100)
        self.pct.setSuffix(" %")
        self.pct.setValue(float(pct))
        self.pct.valueChanged.connect(self._show)
        self.amount = QLabel()
        self.amount.setStyleSheet("font-weight:bold;")
        self.method = QComboBox()
        if can_collect:
            for k, v in METHOD_LABELS.items():
                self.method.addItem(v, k)
        self.method.addItem("Todavía no lo he cobrado", None)
        self.default = QCheckBox("&Proponer este porcentaje en los próximos encargos")
        self.default.setVisible(can_set_default)
        form = QFormLayout()
        form.addRow(QLabel(text))
        form.addRow("&Adelanto sobre el total:", self.pct)
        form.addRow("Importe con IVA:", self.amount)
        form.addRow("&Cobrado con:", self.method)
        form.addRow(self.default)
        note = QLabel("Se emitirá ahora la factura del adelanto, con fecha de hoy. La factura final "
                      "lo descontará.")
        note.setWordWrap(True)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        bb.addButton("Emitir factura", QDialogButtonBox.ButtonRole.AcceptRole)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay = QVBoxLayout(self)
        lay.addLayout(form)
        lay.addWidget(note)
        lay.addWidget(bb)
        self._show()

    def value(self) -> Decimal:
        return Decimal(f"{self.pct.value():.2f}")

    def _show(self) -> None:
        self.amount.setText(money(compute_totals(advance_lines(self._order, self.value())).total))


class RectifyDialog(QDialog):
    """Qué cantidad de cada línea se rectifica, si vuelve el material y por qué."""

    def __init__(self, invoice: SalesDocument, pending: dict[int, Decimal], parent=None):
        super().__init__(parent)
        self.setWindowTitle(f"Rectificar {invoice.full_number}")
        self.resize(680, 420)
        self.inputs: dict[int, NumberEdit] = {}
        lines = [ln for ln in invoice.lines if pending[ln.id] > 0]
        table = QTableWidget(len(lines), 4)
        table.setHorizontalHeaderLabels(("Descripción", "Precio", "Pendiente", "Rectificar"))
        table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        for i, ln in enumerate(lines):
            for j, v in enumerate((ln.description, money(ln.unit_price), qty(pending[ln.id]))):
                table.setItem(i, j, QTableWidgetItem(v))
            field = spin(pending[ln.id], 3, float(pending[ln.id]), "")
            self.inputs[ln.id] = field
            table.setCellWidget(i, 3, field)
        layout_columns(table, 0, (1, 2))
        self.restock = QCheckBox("El &material vuelve al almacén")
        self.restock.setChecked(True)
        self.reason = QLineEdit()
        form = QFormLayout()
        form.addRow("M&otivo *:", self.reason)
        help_ = QLabel("Propone rectificar todo. Para una devolución parcial, cambie la columna "
                       "«Rectificar» y ponga 0 en lo que no cambia.")
        help_.setWordWrap(True)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        bb.addButton("Emitir rectificativa", QDialogButtonBox.ButtonRole.AcceptRole)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay = QVBoxLayout(self)
        lay.addWidget(help_)
        lay.addWidget(table)
        lay.addWidget(self.restock)
        lay.addLayout(form)
        lay.addWidget(bb)

    def quantities(self) -> dict[int, Decimal]:
        return {k: Decimal(f"{w.value():.3f}") for k, w in self.inputs.items()}


class SalesView(QWidget):
    COLUMNS = ("Número", "Tipo", "Fecha", "Cliente", "Base", "IVA", "Total", "Estado")
    UNANSWERED = "sin_respuesta"
    CHIPS = {"borrador": "draft", "emitido": "open", "aceptado": "done", "facturado": "done", "anulado": "void"}
    summary_changed = Signal(str)

    def __init__(self, sales: SalesService, customers: PartiesService, catalog: CatalogService,
                 billing: BillingService, estimates: EstimatesService, furniture: FurnitureService,
                 actor: User, pending: Callable[[], Decimal] | None = None, parent=None):
        """`pending`: lo que falta por cobrar, para quien pueda verlo."""
        super().__init__(parent)
        self._pending, self.summary = pending, ""
        self._allowed: frozenset[str] = frozenset()
        self._estimates, self._furniture = estimates, furniture
        self._billing = billing
        self._sales, self._customers, self._catalog, self._actor = sales, customers, catalog, actor
        self._docs: list[SalesDocument] = []
        can_edit = permissions.can(actor.role, "ventas.editar")
        can_rect = permissions.can(actor.role, "ventas.rectificar")

        self.search = QLineEdit()
        self.search.setPlaceholderText("Buscar por número o cliente (Ctrl+F)…")
        self.search.setClearButtonEnabled(True)
        self.type = QComboBox()
        self.type.addItem("Todos los documentos", None)
        for t in DOC_TYPES:
            self.type.addItem(LABELS[t] + "s" if t != "rectificativa" else "Rectificativas", t)
        self.status = QComboBox()
        self.status.addItem("Cualquier estado", None)
        for k, v in STATUS_LABELS.items():
            self.status.addItem(v, k)
        self.status.addItem("Presupuestos sin respuesta", self.UNANSWERED)
        for w in (self.type, self.status):
            w.currentIndexChanged.connect(self.refresh)
        self.search.textChanged.connect(self.refresh)

        self.table = QTableWidget(0, len(self.COLUMNS))
        self.table.setHorizontalHeaderLabels(self.COLUMNS)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        layout_columns(self.table, 3, (4, 5, 6), chips=7)
        self.table.itemSelectionChanged.connect(self._show_step)
        self.table.doubleClicked.connect(self.open)

        top = QHBoxLayout()
        top.addWidget(self.search, 1)
        top.addWidget(self.type)
        top.addWidget(self.status)
        lay = QVBoxLayout(self)
        lay.addLayout(top)
        row = QHBoxLayout()
        if can_edit:
            new = QToolButton()
            new.setText("Nuevo (Ctrl+N)")
            new.setPopupMode(QToolButton.ToolButtonPopupMode.MenuButtonPopup)
            menu = QMenu(new)
            for t in ("factura", "presupuesto", "pedido"):
                act = QAction(f"Nuevo {LABELS[t].lower()}" + (" (Ctrl+Mayús+N)" if t == "presupuesto" else ""), self)
                act.triggered.connect(lambda _=False, tt=t: self.new(tt))
                menu.addAction(act)
            new.setMenu(menu)
            new.clicked.connect(lambda: self.new("factura"))
            row.addWidget(primary(new))
            QShortcut(QKeySequence("Ctrl+N"), self, activated=lambda: self.new("factura"))
            QShortcut(QKeySequence("Ctrl+Shift+N"), self, activated=lambda: self.new("presupuesto"))
            QShortcut(QKeySequence("Ctrl+Return"), self, activated=self.issue)
        QShortcut(QKeySequence("Ctrl+E"), self, activated=self.open)
        QShortcut(QKeySequence("Ctrl+P"), self, activated=self.export_pdf)
        self.on_document = [button("Abrir (Ctrl+E)", self.open), button("Guardar PDF (Ctrl+P)", self.export_pdf)]
        for b in self.on_document:
            row.addWidget(b)
        row.addStretch()
        self.more = self._more_button(can_edit, can_rect)
        row.addWidget(self.more)
        lay.addLayout(row)
        self.next = NextStep("Elija un documento de la lista para ver el paso siguiente.")
        lay.addWidget(self.next)
        self.info = QLabel()
        lay.addWidget(self.info)
        lay.addWidget(self.table)
        self.empty = EmptyTable(self.table, "Aquí saldrán sus presupuestos, pedidos y facturas. Antes del primero, cree "
                                "su cliente en «Clientes».",
                                *(("Nuevo presupuesto", lambda: self.new("presupuesto")) if can_edit else ()))
        QShortcut(QKeySequence("Ctrl+F"), self, activated=self.search.setFocus)
        QShortcut(QKeySequence("F5"), self, activated=self.refresh)
        self.refresh()

    def _more_button(self, can_edit: bool, can_rect: bool) -> QToolButton:
        """Acciones menos frecuentes, agrupadas por el documento al que se aplican."""
        groups = []
        if can_edit:
            groups += [[("Aceptar presupuesto", self.accept_quote, "aceptar"),
                        ("Convertir en pedido o factura", self.convert, "convertir"),
                        ("Facturar adelanto…", self.advance, "adelanto")]]
        if can_rect:
            groups.append([("Rectificar factura…", self.rectify, "rectificar")])
        if can_edit:
            QShortcut(QKeySequence("Del"), self, activated=self.delete_draft)
            groups.append([("Anular…", self.cancel, "anular"),
                           ("Eliminar borrador… (Supr)", self.delete_draft, "eliminar")])
        tools = [("Comprobar registro de facturas", self.check_records)]
        if permissions.can(self._actor.role, "presupuestos.ver_margen"):
            tools.append(("Tipos de pieza y mano de obra…",
                          lambda: PieceTypesDialog(self._estimates, self._actor, self).exec()))
        groups.append(tools)
        return more_button(groups)

    # ---------- utilidades ----------
    def show_quotes(self, unanswered: bool = False) -> None:
        """Solo los presupuestos: todos o los que nadie ha contestado."""
        self.search.clear()
        self.type.setCurrentIndex(self.type.findData("presupuesto"))
        self.status.setCurrentIndex(self.status.findData(self.UNANSWERED) if unanswered else 0)
        self.refresh()

    @guarded("Ventas")
    def refresh(self) -> None:
        """Vuelve a leer la lista. Sigue elegido el mismo documento."""
        chosen = self._current_id()
        waiting = self.status.currentData() == self.UNANSWERED
        self.type.setEnabled(not waiting)
        self.search.setEnabled(not waiting)
        self.info.setVisible(waiting)
        if waiting:
            days, self._docs = self._sales.unanswered_quotes(self._actor)
            self.info.setText(f"Presupuestos emitidos hace más de {days} días que nadie ha aceptado ni anulado. "
                              "El más antiguo sale primero.")
        else:
            self._docs = self._sales.search(self._actor, self.type.currentData(),
                                            self.status.currentData(), None, self.search.text())
        self.table.blockSignals(True)
        self.table.setRowCount(len(self._docs))
        for i, d in enumerate(self._docs):
            sign = -1 if d.doc_type == "rectificativa" else 1
            when = d.issue_date or (d.created_at.date() if d.created_at else None)
            vals = (d.display_number, "Factura de adelanto" if d.is_advance else d.label, f"{when:%d/%m/%Y}" if when else "",
                    d.customer_name or "", money(sign * d.subtotal), money(sign * d.vat_total),
                    money(sign * d.total))
            for j, v in enumerate(vals):
                self.table.setItem(i, j, QTableWidgetItem(v))
            self.table.setItem(i, len(vals), chip(STATUS_LABELS[d.status], self.CHIPS[d.status]))
        self.empty.explain(bool(self.search.text() or self.type.currentData() or self.status.currentData()),
                           "Ningún presupuesto espera respuesta." if waiting else "")
        self._select(chosen)
        self.table.blockSignals(False)
        self._show_step()
        self._summarize()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        if not event.spontaneous():
            self._summarize()                 # puede haberse cobrado algo en otra pantalla

    @guarded("Ventas")
    def _summarize(self) -> None:
        n = len(self._docs)
        self.summary = "1 documento" if n == 1 else f"{n} documentos"
        if self._pending:
            self.summary += f", {money(self._pending())} pendientes de cobro"
        self.summary_changed.emit(self.summary)

    def _select(self, doc_id: int | None) -> None:
        select_row(self.table, next((i for i, d in enumerate(self._docs) if d.id == doc_id), None))

    def _current_id(self) -> int | None:
        r = self.table.currentRow()
        return self._docs[r].id if 0 <= r < len(self._docs) else None

    @guarded("Ventas")
    def _show_step(self) -> None:
        """Ajusta la franja y las acciones al documento elegido."""
        doc_id = self._current_id()
        self._allowed, step = self._sales.options(self._actor, doc_id) if doc_id else (frozenset(), None)
        for b in self.on_document:
            b.setEnabled(doc_id is not None)
        allow_actions(self.more, self._allowed)
        if doc_id is None:
            self.next.show_step()
            return
        d = self._docs[self.table.currentRow()]
        self.next.show_step(f"{d.display_number}, {d.customer_name or ''}", *self._step_text(d, step))

    def _step_text(self, d: SalesDocument, step: str | None) -> tuple:
        if step == "convertir":
            step = f"convertir {d.doc_type}"
        steps = {
            "emitir": ("Borrador. Al emitirlo recibe su número y ya no se puede modificar.",
                       "Emitir (Ctrl+Enter)", self.issue),
            "aceptar": ("Presupuesto enviado. Si el cliente dice que sí, acéptelo.",
                        "Aceptar presupuesto", self.accept_quote),
            "convertir presupuesto": ("Presupuesto aceptado. La orden de trabajo se crea al emitir el pedido.",
                                      "Convertir en pedido", self.convert),
            "adelanto": ("Pedido emitido, sin adelanto facturado.", "Facturar adelanto…", self.advance),
            "convertir pedido": ("Pedido con adelanto facturado. Al entregar el trabajo, haga la factura final.",
                                 "Convertir en factura", self.convert),
            "pdf": ("Emitida. Guarde el PDF para enviárselo al cliente.", "Guardar PDF (Ctrl+P)", self.export_pdf),
        }
        if step:
            return steps[step]
        if permissions.can(self._actor.role, "ventas.editar"):
            if d.status == "aceptado":
                return ("Presupuesto aceptado y convertido en pedido. Siga desde el pedido.",)
            if d.doc_type == "pedido" and d.status == "emitido":
                return ("Ya tiene un borrador de factura. Elíjalo en la lista para emitirlo.",)
        return (f"{STATUS_LABELS[d.status]}. No tiene más pasos pendientes para usted.",)

    def _selected(self) -> SalesDocument | None:
        r = self.table.currentRow()
        if r < 0:
            QMessageBox.information(self, "Ventas", "Seleccione un documento de la lista.")
            return None
        return self._docs[r]

    def _run(self, action, ok_message: str | None = None) -> bool:
        try:
            action()
        except AppError as exc:
            QMessageBox.warning(self, "Ventas", str(exc))
            self.refresh()
            return False
        if ok_message:
            QMessageBox.information(self, "Ventas", ok_message)
        self.refresh()
        return True

    # ---------- acciones ----------
    def _edit_loop(self, doc: SalesDocument) -> None:
        customers = self._customers.search(self._actor)
        products = [p for p in self._catalog.search(self._actor)]
        dlg = DocumentDialog(doc, customers, products, False, self, self._estimates, self._actor,
                             self._furniture)
        save_loop(self, dlg, "Ventas", lambda: self._sales.save_draft(self._actor, dlg.value()))
        self.refresh()

    def new(self, doc_type: str) -> None:
        self._edit_loop(SalesDocument(doc_type=doc_type))

    def open(self) -> None:
        d = self._selected()
        if not d:
            return
        full = self._sales.get(self._actor, d.id)
        if full.status == "borrador" and permissions.can(self._actor.role, "ventas.editar"):
            self._edit_loop(full)
        else:
            DocumentDialog(full, [], [], True, self, self._estimates, self._actor).exec()

    @guarded("Emitir")
    def issue(self) -> None:
        d = self._selected()
        if not d:
            return
        notice = self._sales.simplified_notice(self._actor, d.id)
        if QMessageBox.question(
                self, "Emitir", f"{LABELS[d.doc_type]} de {d.customer_name}: {money(d.total)}. ¿Emitir?\n"
                "Se le asignará su número definitivo y no podrá modificarse."
                + ("\n\nNo lleva fecha de entrega: se entiende que el trabajo se entrega hoy."
                   if d.doc_type == "factura" and not d.operation_date else "")
                + (f"\n\n{notice}" if notice else "")
        ) != QMessageBox.StandardButton.Yes:
            return
        self._run(lambda: self._sales.issue(self._actor, d.id))

    def accept_quote(self) -> None:
        d = self._selected()
        if d:
            self._run(lambda: self._sales.accept_quote(self._actor, d.id))

    def convert(self) -> None:
        d, new = self._selected(), []
        if d and self._run(lambda: new.append(self._sales.convert(self._actor, d.id)),
                           "Se ha creado el borrador del documento siguiente."):
            self._select(new[0])

    def delete_draft(self) -> None:
        d = self._selected()
        if d and QMessageBox.question(self, "Eliminar", "¿Eliminar este borrador?") == \
                QMessageBox.StandardButton.Yes:
            self._run(lambda: self._sales.delete_draft(self._actor, d.id))

    def cancel(self) -> None:
        d = self._selected()
        if d and QMessageBox.question(self, "Anular", f"¿Anular {d.display_number}?") == \
                QMessageBox.StandardButton.Yes:
            self._run(lambda: self._sales.cancel(self._actor, d.id))

    @guarded("Rectificar factura")
    def rectify(self) -> None:
        d = self._selected()
        if not d:
            return
        dlg = RectifyDialog(*self._sales.rectifiable(self._actor, d.id), parent=self)
        while dlg.exec() == QDialog.DialogCode.Accepted:
            if self._run(lambda: self._sales.rectify(self._actor, d.id, dlg.reason.text(),
                                                     dlg.quantities(), dlg.restock.isChecked()),
                         "Rectificativa emitida."):
                break

    @guarded("Facturar adelanto")
    def advance(self) -> None:
        d = self._selected()
        if not d:
            return
        role = self._actor.role
        order, pct, done = self._sales.advance_info(self._actor, d.id)
        order.customer_name = d.customer_name
        dlg = AdvanceDialog(order, pct, done, permissions.can(role, "contabilidad.editar"),
                            permissions.can(role, "empresa.editar"), self)

        def issue() -> None:
            self._sales.issue_advance(self._actor, order.id, dlg.value(), dlg.method.currentData(),
                                      remember=dlg.default.isChecked())
        while dlg.exec() == QDialog.DialogCode.Accepted:
            if self._run(issue, "Factura del adelanto emitida."):
                break

    @guarded("Registro de facturas")
    def check_records(self) -> None:
        count, problems = self._billing.verify(self._actor)
        if problems:
            QMessageBox.critical(self, "Registro de facturas",
                                 "Hay facturas o registros alterados fuera del programa. Haga una copia "
                                 "de seguridad y consulte con quien mantiene el sistema.\n\n"
                                 + "\n".join(problems[:15]))
        else:
            QMessageBox.information(self, "Registro de facturas",
                                    f"{count} registros comprobados. Ninguno se ha alterado.")

    def export_pdf(self) -> None:
        d = self._selected()
        if not d:
            return
        try:
            full, company = self._sales.for_pdf(self._actor, d.id)
            default = f"{full.label}_{d.full_number or 'borrador'}.pdf"
            path, _ = QFileDialog.getSaveFileName(self, "Guardar PDF", default, "PDF (*.pdf)")
            if path:
                build_document_pdf(full, company, path)
                QMessageBox.information(self, "PDF", f"Documento guardado en:\n{path}")
        except (AppError, OSError) as exc:
            QMessageBox.warning(self, "PDF", str(exc))
