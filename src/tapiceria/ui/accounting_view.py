"""Contabilidad básica: saldos, partidas pendientes, cobros, pagos y movimientos."""
from __future__ import annotations

from datetime import date
from decimal import Decimal

from PySide6.QtCore import QDate
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QDateEdit, QDialog,
                               QDialogButtonBox, QDoubleSpinBox, QFormLayout, QHBoxLayout,
                               QInputDialog, QLabel, QLineEdit, QMessageBox, QPushButton,
                               QTableWidget, QTableWidgetItem, QTabWidget, QVBoxLayout, QWidget)

from ..core import permissions
from ..core.errors import AppError
from ..core.models import User
from ..domain.accounting import METHOD_LABELS, METHODS
from ..reports.document_pdf import money
from ..services.accounting import AccountingService
from . import theme
from .widgets import layout_columns, primary


def make_table(columns) -> QTableWidget:
    t = QTableWidget(0, len(columns))
    t.setHorizontalHeaderLabels(columns)
    t.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    t.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    t.horizontalHeader().setStretchLastSection(True)
    return t


def fill(table: QTableWidget, rows: list[tuple], colors: list | None = None) -> None:
    table.setRowCount(len(rows))
    for i, vals in enumerate(rows):
        for j, v in enumerate(vals):
            item = QTableWidgetItem(str(v))
            if colors and colors[i]:
                item.setForeground(colors[i])
            table.setItem(i, j, item)


class PaymentDialog(QDialog):
    """Cobro (cliente) o pago (proveedor). `items`: partidas abiertas de ese tercero."""

    def __init__(self, direction: str, party_name: str, items, preselect=None,
                 parent=None):
        super().__init__(parent)
        cobro = direction == "cobro"
        self.setWindowTitle(("Registrar cobro — " if cobro else "Registrar pago — ") + party_name)
        self.setMinimumWidth(460)
        self._items = {(i.kind, i.doc_id): i for i in items}
        self.target = QComboBox()
        self.target.addItem("(a cuenta, sin imputar)", None)
        for i in items:
            label = i.number if cobro else f"{i.kind.capitalize()} {i.number}"
            self.target.addItem(f"{label} — pendiente {money(i.pending)}", (i.kind, i.doc_id))
        self.amount = QDoubleSpinBox()
        self.amount.setDecimals(2)
        self.amount.setRange(0, 9999999.99)
        self.amount.setSuffix(" €")
        self.method = QComboBox()
        for m in METHODS:
            self.method.addItem(METHOD_LABELS[m], m)
        self.when = QDateEdit(QDate.currentDate())
        self.when.setCalendarPopup(True)
        self.when.setDisplayFormat("dd/MM/yyyy")
        self.notes = QLineEdit()
        self.target.currentIndexChanged.connect(self._suggest)
        if preselect is not None:
            self.target.setCurrentIndex(1 + list(self._items).index(preselect))
        self._suggest()
        form = QFormLayout()
        form.addRow("Imputar a (" + ("factura" if cobro else "factura o pedido") + "):", self.target)
        form.addRow("&Importe:", self.amount)
        form.addRow("&Forma de " + ("cobro" if cobro else "pago") + ":", self.method)
        form.addRow("&Fecha:", self.when)
        form.addRow("&Observaciones:", self.notes)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Save |
                              QDialogButtonBox.StandardButton.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        QShortcut(QKeySequence("Ctrl+S"), self, activated=self.accept)
        lay = QVBoxLayout(self)
        lay.addLayout(form)
        lay.addWidget(bb)

    def _suggest(self) -> None:
        item = self._items.get(self.target.currentData())
        if item:
            self.amount.setValue(float(item.pending))

    def values(self) -> dict:
        kind, target = self.target.currentData() or (None, None)
        return dict(amount=Decimal(f"{self.amount.value():.2f}"), method=self.method.currentData(),
                    paid_on=self.when.date().toPython(), target_id=target, target_kind=kind,
                    notes=self.notes.text())


class StatementDialog(QDialog):
    def __init__(self, title: str, lines, parent=None):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.resize(640, 420)
        table = make_table(("Fecha", "Concepto", "Cargo", "Abono", "Saldo"))
        fill(table, [(f"{s.when:%d/%m/%Y}", s.concept, money(s.debit) if s.debit else "",
                      money(s.credit) if s.credit else "", money(s.balance)) for s in lines])
        total = lines[-1].balance if lines else Decimal("0")
        lay = QVBoxLayout(self)
        lay.addWidget(table)
        lay.addWidget(QLabel(f"<b>Saldo actual: {money(total)}</b>"))
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        bb.rejected.connect(self.reject)
        bb.button(QDialogButtonBox.StandardButton.Close).clicked.connect(self.accept)
        lay.addWidget(bb)


class PartyTab(QWidget):
    """Saldos de clientes o proveedores + partidas pendientes de cobro/pago."""

    def __init__(self, svc: AccountingService, actor: User, kind: str, can_edit: bool, parent=None):
        super().__init__(parent)
        self._svc, self._actor, self._kind = svc, actor, kind
        cust = kind == "cliente"
        self._cust = cust
        self._balances, self._items = [], []
        self.search = QLineEdit()
        self.search.setPlaceholderText(f"Filtrar por {kind}…")
        self.search.setClearButtonEnabled(True)
        self.show_zero = QCheckBox("Mostrar saldos a cero")
        self.only_overdue = QCheckBox("Solo vencidos")
        for w in (self.show_zero, self.only_overdue):
            w.toggled.connect(self.refresh)
        self.search.textChanged.connect(self.refresh)
        self.bal_table = make_table((kind.capitalize(), "Facturado" if cust else "Facturado o recibido",
                                     "Cobrado" if cust else "Pagado", "Saldo"))
        self.item_table = make_table(("Documento", kind.capitalize(), "Fecha", "Vence", "Importe",
                                      "Pendiente", "Días de retraso"))
        layout_columns(self.bal_table, 0, (1, 2, 3))
        layout_columns(self.item_table, 1, (4, 5, 6))
        self.summary = QLabel()
        self.summary.setStyleSheet("font-weight:bold; padding:4px;")
        top = QHBoxLayout()
        top.addWidget(self.search, 1)
        top.addWidget(self.show_zero)
        top.addWidget(self.only_overdue)
        lay = QVBoxLayout(self)
        lay.addLayout(top)
        row = QHBoxLayout()
        if can_edit:
            b = primary(QPushButton("Registrar cobro (F2)" if cust else "Registrar pago (F2)"))
            b.clicked.connect(self.register)
            QShortcut(QKeySequence("F2"), self, activated=self.register)
            row.addWidget(b)
        b2 = QPushButton("Extracto del " + kind)
        b2.clicked.connect(self.statement)
        row.addWidget(b2)
        row.addStretch()
        lay.addLayout(row)
        lay.addWidget(QLabel("Saldos:"))
        lay.addWidget(self.bal_table, 1)
        lay.addWidget(QLabel("Pendiente de " + ("cobro" if cust else "pago") + " (doble clic para "
                             + ("cobrar" if cust else "pagar") + "):"))
        lay.addWidget(self.item_table, 1)
        lay.addWidget(self.summary)
        self.item_table.doubleClicked.connect(lambda: self.register(from_item=True))
        self.refresh()

    def refresh(self) -> None:
        text = self.search.text().strip().lower()
        try:
            if self._cust:
                bals = self._svc.customer_balances(self._actor, self.show_zero.isChecked())
                items = self._svc.open_invoices(self._actor, None, self.only_overdue.isChecked())
            else:
                bals = self._svc.supplier_balances(self._actor, self.show_zero.isChecked())
                items = self._svc.open_purchases(self._actor, None, self.only_overdue.isChecked())
        except AppError as exc:
            QMessageBox.warning(self, "Cobros y pagos", str(exc))
            return
        self._balances = [b for b in bals if text in b.name.lower()]
        self._items = [i for i in items if text in i.party_name.lower()]
        fill(self.bal_table, [(b.name, money(b.billed), money(b.paid), money(b.balance))
                              for b in self._balances],
             [theme.color("danger") if b.balance < 0 else None for b in self._balances])
        today = date.today()
        fill(self.item_table, [(i.number if self._cust else f"{i.kind.capitalize()} {i.number}", i.party_name, f"{i.doc_date:%d/%m/%Y}" if i.doc_date else "",
                                f"{i.due_date:%d/%m/%Y}" if i.due_date else "", money(i.amount),
                                money(i.pending), i.days_overdue(today) or "") for i in self._items],
             [theme.color("danger") if i.days_overdue(today) else None for i in self._items])
        total = sum((i.pending for i in self._items), Decimal("0"))
        self.summary.setText(("Total pendiente de cobro: " if self._cust else "Total pendiente de pago: ")
                             + money(total))

    def _selected_party(self):
        r = self.bal_table.currentRow()
        return self._balances[r] if r >= 0 else None

    def register(self, from_item: bool = False) -> None:
        item, party = None, None
        if from_item is True and self.item_table.currentRow() >= 0:
            item = self._items[self.item_table.currentRow()]
        if item is not None:
            party_id, party_name = item.party_id, item.party_name
        else:
            party = self._selected_party()
            if party is None:
                QMessageBox.information(self, "Cobros y pagos", f"Seleccione un {self._kind} en la tabla de saldos.")
                return
            party_id, party_name = party.party_id, party.name
        try:
            open_items = (self._svc.open_invoices(self._actor, party_id) if self._cust
                          else self._svc.open_purchases(self._actor, party_id))
        except AppError as exc:
            QMessageBox.warning(self, "Cobros y pagos", str(exc))
            return
        dlg = PaymentDialog("cobro" if self._cust else "pago", party_name, open_items,
                            (item.kind, item.doc_id) if item else None, self)
        while dlg.exec() == QDialog.DialogCode.Accepted:
            v = dlg.values()
            try:
                if self._cust:
                    self._svc.register_collection(self._actor, party_id, v["amount"], v["method"],
                                                  v["paid_on"], v["target_id"], v["notes"])
                else:
                    target = {"factura": "supplier_invoice_id", "pedido": "purchase_order_id"}
                    self._svc.register_payment(
                        self._actor, party_id, v["amount"], v["method"], v["paid_on"], notes=v["notes"],
                        **({target[v["target_kind"]]: v["target_id"]} if v["target_id"] else {}))
            except AppError as exc:
                QMessageBox.warning(self, "Cobros y pagos", str(exc))
                continue
            break
        self.refresh()
        parent = self.parent()
        while parent is not None and not isinstance(parent, AccountingView):
            parent = parent.parent()
        if parent:
            parent.movements.refresh()

    def statement(self) -> None:
        p = self._selected_party()
        if p is None:
            QMessageBox.information(self, "Cobros y pagos", f"Seleccione un {self._kind}.")
            return
        try:
            lines = (self._svc.customer_statement(self._actor, p.party_id) if self._cust
                     else self._svc.supplier_statement(self._actor, p.party_id))
        except AppError as exc:
            QMessageBox.warning(self, "Cobros y pagos", str(exc))
            return
        StatementDialog(f"Extracto — {p.name}", lines, self).exec()


class MovementsTab(QWidget):
    COLS = ("Fecha", "Tipo", "Tercero", "Documento", "Forma", "Importe", "Observaciones",
            "Usuario", "Estado")

    def __init__(self, svc: AccountingService, actor: User, can_edit: bool, parent=None):
        super().__init__(parent)
        self._svc, self._actor = svc, actor
        self._rows = []
        self.type = QComboBox()
        self.type.addItem("Cobros y pagos", None)
        self.type.addItem("Solo cobros", "cobro")
        self.type.addItem("Solo pagos", "pago")
        self.show_void = QCheckBox("Mostrar anulados")
        self.type.currentIndexChanged.connect(self.refresh)
        self.show_void.toggled.connect(self.refresh)
        self.table = make_table(self.COLS)
        layout_columns(self.table, 2, (5,))
        top = QHBoxLayout()
        top.addWidget(self.type)
        top.addWidget(self.show_void)
        if can_edit:
            b = QPushButton("Anular movimiento…")
            b.clicked.connect(self.void)
            top.addWidget(b)
        top.addStretch()
        lay = QVBoxLayout(self)
        lay.addLayout(top)
        lay.addWidget(self.table)
        self.refresh()

    def refresh(self) -> None:
        try:
            self._rows = self._svc.payments(self._actor, self.type.currentData(), None, None, None,
                                            self.show_void.isChecked())
        except AppError as exc:
            QMessageBox.warning(self, "Cobros y pagos", str(exc))
            return
        fill(self.table, [(f"{p.paid_on:%d/%m/%Y}", "Cobro" if p.direction == "cobro" else "Pago",
                           p.party_name or "", p.document_number or "(a cuenta)",
                           METHOD_LABELS[p.method], money(p.amount), p.notes or "", p.user_name or "",
                           "ANULADO: " + (p.void_reason or "") if p.voided else "") for p in self._rows],
             [theme.color("muted") if p.voided else None for p in self._rows])

    def void(self) -> None:
        r = self.table.currentRow()
        if r < 0:
            QMessageBox.information(self, "Cobros y pagos", "Seleccione un movimiento.")
            return
        p = self._rows[r]
        reason, ok = QInputDialog.getText(
            self, "Anular movimiento", f"Se anulará el {p.direction} de {money(p.amount)}.\nMotivo:")
        if ok:
            try:
                self._svc.void_payment(self._actor, p.id, reason)
            except AppError as exc:
                QMessageBox.warning(self, "Cobros y pagos", str(exc))
            self.refresh()
            for tab in self.parent().parent().findChildren(PartyTab):
                tab.refresh()


class AccountingView(QWidget):
    def __init__(self, svc: AccountingService, actor: User, parent=None):
        super().__init__(parent)
        can_edit = permissions.can(actor.role, "contabilidad.editar")
        self.tabs = QTabWidget()
        self.customers = PartyTab(svc, actor, "cliente", can_edit)
        self.suppliers = PartyTab(svc, actor, "proveedor", can_edit)
        self.movements = MovementsTab(svc, actor, can_edit)
        self.tabs.addTab(self.customers, "Clientes (cobros)")
        self.tabs.addTab(self.suppliers, "Proveedores (pagos)")
        self.tabs.addTab(self.movements, "Movimientos")
        lay = QVBoxLayout(self)
        lay.addWidget(self.tabs)
        QShortcut(QKeySequence("F5"), self, activated=self.refresh_all)

    def refresh_all(self) -> None:
        self.customers.refresh()
        self.suppliers.refresh()
        self.movements.refresh()
