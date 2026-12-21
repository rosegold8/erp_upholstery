"""Ventas y facturación: listado, editor de documentos, emisión, conversión y PDF."""
from __future__ import annotations

from decimal import Decimal

from PySide6.QtGui import QAction, QColor, QKeySequence, QShortcut
from PySide6.QtWidgets import (QAbstractItemView, QComboBox, QDialog, QDialogButtonBox,
                               QDoubleSpinBox, QFileDialog, QFormLayout, QHBoxLayout, QLabel,
                               QLineEdit, QMenu, QMessageBox, QPlainTextEdit, QPushButton,
                               QTableWidget, QTableWidgetItem, QToolButton, QVBoxLayout, QWidget,
                               QInputDialog)

from ..core import permissions
from ..core.errors import AppError
from ..core.models import User
from ..domain.product import VAT_RATES
from ..domain.sales import (DOC_TYPES, LABELS, STATUS_LABELS, DocLine, SalesDocument,
                            clean_line)
from ..domain.tax import compute_totals
from ..reports.document_pdf import build_document_pdf, money, qty
from ..services.catalog import CatalogService
from ..services.parties import PartiesService
from ..services.sales import SalesService


class LineDialog(QDialog):
    def __init__(self, products, line: DocLine | None = None, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Línea del documento")
        self.setMinimumWidth(460)
        ln = line or DocLine()
        self._products = {p.id: p for p in products}
        self.product = QComboBox()
        self.product.addItem("(línea libre, sin producto)", None)
        for p in products:
            self.product.addItem(f"{p.reference} — {p.name}", p.id)
        self.product.setCurrentIndex(max(0, self.product.findData(ln.product_id)))
        self.description = QLineEdit(ln.description)
        self.qty = QDoubleSpinBox()
        self.qty.setDecimals(3)
        self.qty.setRange(0, 999999)
        self.qty.setValue(float(ln.quantity))
        self.price = QDoubleSpinBox()
        self.price.setDecimals(2)
        self.price.setRange(0, 9999999.99)
        self.price.setSuffix(" €")
        self.price.setValue(float(ln.unit_price))
        self.discount = QDoubleSpinBox()
        self.discount.setDecimals(2)
        self.discount.setRange(0, 100)
        self.discount.setSuffix(" %")
        self.discount.setValue(float(ln.discount_pct))
        self.vat = QComboBox()
        for r in VAT_RATES:
            self.vat.addItem(f"{r:.0f} %", r)
        self.vat.setCurrentIndex(max(0, self.vat.findData(ln.vat_rate)))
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

    def _on_product(self) -> None:
        p = self._products.get(self.product.currentData())
        if p:
            self.description.setText(p.name)
            self.price.setValue(float(p.sale_price))
            self.vat.setCurrentIndex(max(0, self.vat.findData(p.vat_rate)))
            if self.qty.value() == 0:
                self.qty.setValue(1)

    def value(self) -> DocLine:
        return DocLine(
            description=self.description.text(), quantity=Decimal(f"{self.qty.value():.3f}"),
            unit_price=Decimal(f"{self.price.value():.2f}"),
            discount_pct=Decimal(f"{self.discount.value():.2f}"),
            vat_rate=self.vat.currentData(), product_id=self.product.currentData())


class DocumentDialog(QDialog):
    COLS = ("Descripción", "Cantidad", "Precio", "Dto.", "IVA", "Importe")

    def __init__(self, doc: SalesDocument, customers, products, readonly: bool = False,
                 parent=None):
        super().__init__(parent)
        self._doc, self._products = doc, products
        self.lines: list[DocLine] = list(doc.lines)
        self.setWindowTitle(f"{LABELS[doc.doc_type]} {doc.display_number}")
        self.resize(780, 560)
        self.customer = QComboBox()
        for c in customers:
            self.customer.addItem(f"{c.name}" + (f"  ({c.tax_id})" if c.tax_id else ""), c.id)
        idx = self.customer.findData(doc.customer_id)
        if idx < 0 and doc.customer_id and doc.customer_name:   # cliente dado de baja
            self.customer.addItem(doc.customer_name, doc.customer_id)
            idx = self.customer.count() - 1
        self.customer.setCurrentIndex(max(0, idx))
        self.customer.setEditable(True)
        self.customer.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.notes = QPlainTextEdit(doc.notes or "")
        self.notes.setFixedHeight(54)
        self.table = QTableWidget(0, len(self.COLS))
        self.table.setHorizontalHeaderLabels(self.COLS)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.totals = QLabel()
        self.totals.setStyleSheet("font-weight:bold; padding:4px;")
        form = QFormLayout()
        form.addRow("&Cliente:", self.customer)
        form.addRow("&Notas:", self.notes)
        lay = QVBoxLayout(self)
        lay.addLayout(form)
        if not readonly:
            row = QHBoxLayout()
            for text, slot, key in (("Añadir línea (Ins)", self.add_line, "Ins"),
                                    ("Editar línea", self.edit_line, None),
                                    ("Quitar línea (Supr)", self.remove_line, "Del")):
                b = QPushButton(text)
                b.clicked.connect(slot)
                if key:
                    QShortcut(QKeySequence(key), self, activated=slot)
                row.addWidget(b)
            row.addStretch()
            lay.addLayout(row)
            self.table.doubleClicked.connect(self.edit_line)
        lay.addWidget(self.table)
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
        else:
            QShortcut(QKeySequence("Ctrl+S"), self, activated=self.accept)
        self._fill()

    def _fill(self) -> None:
        cleaned, errors = [], False
        for i, ln in enumerate(self.lines, start=1):
            try:
                cleaned.append(clean_line(ln, i))
            except AppError:
                errors = True
                cleaned.append(ln)
        self.table.setRowCount(len(cleaned))
        for i, ln in enumerate(cleaned):
            vals = (ln.description, qty(ln.quantity), money(ln.unit_price),
                    f"{ln.discount_pct:.0f} %" if ln.discount_pct else "",
                    f"{ln.vat_rate:.0f} %", money(ln.line_subtotal))
            for j, v in enumerate(vals):
                self.table.setItem(i, j, QTableWidgetItem(v))
        t = compute_totals(cleaned)
        parts = [f"Base {money(b)} → IVA {rate:.0f} % {money(v)}" for rate, (b, v) in t.breakdown.items()]
        self.totals.setText(f"{'   |   '.join(parts)}\nSubtotal {money(t.subtotal)}   "
                            f"IVA {money(t.vat_total)}   TOTAL {money(t.total)}")

    def add_line(self) -> None:
        dlg = LineDialog(self._products, parent=self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self.lines.append(dlg.value())
            self._fill()

    def edit_line(self) -> None:
        r = self.table.currentRow()
        if r < 0:
            return
        dlg = LineDialog(self._products, self.lines[r], self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self.lines[r] = dlg.value()
            self._fill()

    def remove_line(self) -> None:
        r = self.table.currentRow()
        if r >= 0:
            del self.lines[r]
            self._fill()

    def value(self) -> SalesDocument:
        d = self._doc
        return SalesDocument(
            id=d.id, doc_type=d.doc_type, customer_id=self.customer.currentData() or 0,
            lines=self.lines, notes=self.notes.toPlainText(), parent_id=d.parent_id)


class SalesView(QWidget):
    COLUMNS = ("Número", "Tipo", "Fecha", "Cliente", "Base", "IVA", "Total", "Estado")
    DRAFT = QColor("#666666")
    VOID = QColor("#b00020")

    def __init__(self, sales: SalesService, customers: PartiesService, catalog: CatalogService,
                 actor: User, parent=None):
        super().__init__(parent)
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
        for w in (self.type, self.status):
            w.currentIndexChanged.connect(self.refresh)
        self.search.textChanged.connect(self.refresh)

        self.table = QTableWidget(0, len(self.COLUMNS))
        self.table.setHorizontalHeaderLabels(self.COLUMNS)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.horizontalHeader().setStretchLastSection(True)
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
                act = QAction(f"Nuevo {LABELS[t].lower()}", self)
                act.triggered.connect(lambda _=False, tt=t: self.new(tt))
                menu.addAction(act)
            new.setMenu(menu)
            new.clicked.connect(lambda: self.new("factura"))
            row.addWidget(new)
            QShortcut(QKeySequence("Ctrl+N"), self, activated=lambda: self.new("factura"))
            for text, slot, key in (
                ("Abrir / editar (Ctrl+E)", self.open, "Ctrl+E"),
                ("Emitir (Ctrl+Enter)", self.issue, "Ctrl+Return"),
                ("Aceptar presupuesto", self.accept_quote, None),
                ("Convertir → pedido/factura", self.convert, None),
                ("Eliminar borrador (Supr)", self.delete_draft, "Del"),
                ("Anular", self.cancel, None),
            ):
                b = QPushButton(text)
                b.clicked.connect(slot)
                if key:
                    QShortcut(QKeySequence(key), self, activated=slot)
                row.addWidget(b)
        if can_rect:
            b = QPushButton("Rectificar factura…")
            b.clicked.connect(self.rectify)
            row.addWidget(b)
        pdf = QPushButton("PDF (Ctrl+P)")
        pdf.clicked.connect(self.export_pdf)
        QShortcut(QKeySequence("Ctrl+P"), self, activated=self.export_pdf)
        row.addWidget(pdf)
        row.addStretch()
        lay.addLayout(row)
        lay.addWidget(self.table)
        QShortcut(QKeySequence("Ctrl+F"), self, activated=self.search.setFocus)
        QShortcut(QKeySequence("F5"), self, activated=self.refresh)
        self.refresh()

    # ---------- utilidades ----------
    def refresh(self) -> None:
        try:
            self._docs = self._sales.search(self._actor, self.type.currentData(),
                                            self.status.currentData(), None, self.search.text())
        except AppError as exc:
            QMessageBox.warning(self, "Ventas", str(exc))
            return
        self.table.setRowCount(len(self._docs))
        for i, d in enumerate(self._docs):
            when = d.issue_date or (d.created_at.date() if d.created_at else None)
            vals = (d.display_number, LABELS[d.doc_type], f"{when:%d/%m/%Y}" if when else "",
                    d.customer_name or "", money(d.subtotal), money(d.vat_total),
                    money(d.total), STATUS_LABELS[d.status])
            for j, v in enumerate(vals):
                item = QTableWidgetItem(v)
                if d.status == "borrador":
                    item.setForeground(self.DRAFT)
                elif d.status == "anulado":
                    item.setForeground(self.VOID)
                self.table.setItem(i, j, item)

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
        dlg = DocumentDialog(doc, customers, products, parent=self)
        while dlg.exec() == QDialog.DialogCode.Accepted:
            try:
                self._sales.save_draft(self._actor, dlg.value())
            except AppError as exc:
                QMessageBox.warning(self, "Ventas", str(exc))
                continue
            break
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
            DocumentDialog(full, [], [], readonly=True, parent=self).exec()

    def issue(self) -> None:
        d = self._selected()
        if not d:
            return
        if QMessageBox.question(
                self, "Emitir", f"¿Emitir este {LABELS[d.doc_type].lower()}?\n"
                "Se le asignará su número definitivo y no podrá modificarse."
        ) != QMessageBox.StandardButton.Yes:
            return
        self._run(lambda: self._sales.issue(self._actor, d.id))

    def accept_quote(self) -> None:
        d = self._selected()
        if d:
            self._run(lambda: self._sales.accept_quote(self._actor, d.id))

    def convert(self) -> None:
        d = self._selected()
        if d and self._run(lambda: self._sales.convert(self._actor, d.id),
                           "Se ha creado el borrador del documento siguiente."):
            pass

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

    def rectify(self) -> None:
        d = self._selected()
        if not d:
            return
        reason, ok = QInputDialog.getText(
            self, "Rectificar factura",
            f"Se anulará íntegramente {d.display_number} y se devolverá el stock.\nMotivo:")
        if ok:
            self._run(lambda: self._sales.rectify(self._actor, d.id, reason),
                      "Rectificativa emitida.")

    def export_pdf(self) -> None:
        d = self._selected()
        if not d:
            return
        try:
            full = self._sales.get(self._actor, d.id)
            company = self._sales.company_info(self._actor)
            default = f"{LABELS[d.doc_type]}_{d.full_number or 'borrador'}.pdf"
            path, _ = QFileDialog.getSaveFileName(self, "Guardar PDF", default, "PDF (*.pdf)")
            if path:
                build_document_pdf(full, company, path)
                QMessageBox.information(self, "PDF", f"Documento guardado en:\n{path}")
        except (AppError, OSError) as exc:
            QMessageBox.warning(self, "PDF", str(exc))
