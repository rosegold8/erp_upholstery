"""Libros contables: diario, mayor, sumas y saldos, libros registro, asientos manuales, cierre y cuentas."""
from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

from PySide6.QtCore import QDate
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDateEdit, QDialog, QDialogButtonBox, QDoubleSpinBox,
                               QFormLayout, QHBoxLayout, QHeaderView, QInputDialog, QLabel, QLineEdit, QMessageBox,
                               QPushButton, QTableWidget, QTabWidget, QVBoxLayout, QWidget)

from ..core import permissions
from ..core.errors import AppError
from ..core.models import User
from ..domain.books import BOOKS
from ..domain.ledger import Account, JournalEntry, JournalLine
from ..domain.reports import Report
from ..reports.document_pdf import money
from ..services.ledger import LedgerService
from .accounting_view import fill, make_table
from .widgets import export_report, show_report

TITLE = "Libros contables"
VIEWS = {"trial": "Balance de sumas y saldos", "result": "Resultado: ingresos y gastos", "journal": "Libro diario",
         "ledger": "Mayor de una cuenta", **BOOKS}


def _date(value: date) -> QDateEdit:
    d = QDateEdit(QDate(value))
    d.setCalendarPopup(True)
    d.setDisplayFormat("dd/MM/yyyy")
    return d


def _button(text: str, slot, enabled: bool = True) -> QPushButton:
    b = QPushButton(text)
    b.setAutoDefault(False)
    b.clicked.connect(slot)
    b.setEnabled(enabled)
    return b


def _row(*widgets) -> QHBoxLayout:
    row = QHBoxLayout()
    for w in widgets:
        row.addWidget(w)
    row.addStretch()
    return row


def _note(text: str) -> QLabel:
    label = QLabel(text)
    label.setWordWrap(True)
    return label


class EntryDialog(QDialog):
    """Asiento manual: fecha, concepto y una línea por cuenta."""

    ROWS = 6

    def __init__(self, accounts: list[Account], parent=None):
        super().__init__(parent)
        self.setWindowTitle("Asiento manual")
        self.resize(720, 420)
        self.when, self.concept = _date(date.today()), QLineEdit()
        self.concept.setMaxLength(250)
        form = QFormLayout()
        form.addRow("&Fecha:", self.when)
        form.addRow("&Concepto:", self.concept)
        self.table = QTableWidget(self.ROWS, 3)
        self.table.setHorizontalHeaderLabels(("Cuenta", "Debe", "Haber"))
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for r in range(self.ROWS):
            combo = QComboBox()
            combo.addItem("", None)
            for a in accounts:
                if a.active:
                    combo.addItem(f"{a.code} {a.name}", a.code)
            self.table.setCellWidget(r, 0, combo)
            for c in (1, 2):
                spin = QDoubleSpinBox()
                spin.setDecimals(2)
                spin.setRange(0, 9999999.99)
                spin.setSpecialValueText(" ")
                spin.valueChanged.connect(self._totals)
                self.table.setCellWidget(r, c, spin)
        self.totals = QLabel()
        self.totals.setStyleSheet("font-weight:bold; padding:4px;")
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Save).setText("Guardar")
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("Cancelar")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        lay = QVBoxLayout(self)
        lay.addLayout(form)
        lay.addWidget(self.table, 1)
        lay.addWidget(self.totals)
        lay.addWidget(buttons)
        self._totals()

    def _amount(self, row: int, col: int) -> Decimal:
        return Decimal(f"{self.table.cellWidget(row, col).value():.2f}")

    def _totals(self) -> None:
        debit, credit = (sum((self._amount(r, c) for r in range(self.ROWS)), Decimal("0.00")) for c in (1, 2))
        self.totals.setText(f"Debe {money(debit)}   Haber {money(credit)}"
                            + ("" if debit == credit else f"   Falta por cuadrar {money(abs(debit - credit))}"))

    def set_line(self, row: int, account: str, debit=0, credit=0) -> None:
        combo = self.table.cellWidget(row, 0)
        combo.setCurrentIndex(combo.findData(account))
        self.table.cellWidget(row, 1).setValue(float(debit))
        self.table.cellWidget(row, 2).setValue(float(credit))

    def value(self) -> JournalEntry:
        lines = [JournalLine(self.table.cellWidget(r, 0).currentData() or "", self._amount(r, 1), self._amount(r, 2))
                 for r in range(self.ROWS)]
        return JournalEntry(self.when.date().toPython(), self.concept.text(),
                            [ln for ln in lines if ln.account or ln.debit or ln.credit])


class LedgerView(QWidget):
    def __init__(self, svc: LedgerService, actor: User, parent=None):
        super().__init__(parent)
        self._svc, self._actor = svc, actor
        self._can_edit = permissions.can(actor.role, "asientos.editar")
        self._report: Report | None = None
        self._accounts: list[Account] = []
        self._manual: list[JournalEntry] = []
        self.tabs = QTabWidget()
        for page, title in ((self._query_tab(), "Consultar"), (self._manual_tab(), "Asientos manuales"),
                            (self._closing_tab(), "Cierre"), (self._accounts_tab(), "Plan de cuentas")):
            self.tabs.addTab(page, title)
        self.tabs.currentChanged.connect(self.refresh)
        lay = QVBoxLayout(self)
        lay.addWidget(self.tabs)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self.refresh()

    def _warn(self, exc: AppError) -> None:
        QMessageBox.warning(self, TITLE, str(exc))

    def refresh(self) -> None:
        try:
            self._accounts = self._svc.accounts(self._actor)
            self._load_accounts()
            (self.calculate, self._load_manual, self._load_closing, lambda: None)[self.tabs.currentIndex()]()
        except AppError as exc:
            self._warn(exc)

    def _do(self, action) -> bool:
        """Ejecuta una operación, muestra el error si lo hay y actualiza la pantalla."""
        try:
            action()
        except AppError as exc:
            self._warn(exc)
            return False
        self.refresh()
        return True

    # ---------- consultar ----------
    def _query_tab(self) -> QWidget:
        today = date.today()
        self.what = QComboBox()
        for key, text in VIEWS.items():
            self.what.addItem(text, key)
        self.date_from, self.date_to = _date(date(today.year, 1, 1)), _date(today)
        self.account = QComboBox()
        self.account.setMinimumWidth(260)
        self.title, self.subtitle, self.summary = QLabel(), QLabel(), _note("")
        self.title.setStyleSheet("font-size:14pt; font-weight:bold;")
        self.table = make_table(())
        self.table.setAlternatingRowColors(True)
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.addLayout(_row(QLabel("Ver:"), self.what, QLabel("Desde:"), self.date_from, QLabel("Hasta:"),
                           self.date_to))
        lay.addLayout(_row(self.account, _button("Actualizar", self.refresh),
                           _button("Exportar PDF", lambda: self.export("pdf")),
                           _button("Exportar Excel", lambda: self.export("xlsx"))))
        for w in (self.title, self.subtitle):
            lay.addWidget(w)
        lay.addWidget(self.table, 1)
        lay.addWidget(self.summary)
        for signal in (self.what.currentIndexChanged, self.account.currentIndexChanged):
            signal.connect(self.refresh)
        for d in (self.date_from, self.date_to):
            d.setKeyboardTracking(False)               # avisa al terminar de escribir, no en cada tecla
            d.dateChanged.connect(self.refresh)
        return page

    def _load_accounts(self) -> None:
        old = self.account.currentData()
        self.account.blockSignals(True)
        self.account.clear()
        for a in self._accounts:
            self.account.addItem(f"{a.code} {a.name}", a.code)
        self.account.setCurrentIndex(max(self.account.findData(old or "572"), 0))
        self.account.blockSignals(False)
        self.account.setVisible(self.what.currentData() == "ledger")
        fill(self.acc_table, [(a.code, a.name, "Sí" if a.active else "No") for a in self._accounts])
        self.acc_table.resizeColumnsToContents()

    def calculate(self) -> None:
        key = self.what.currentData()
        start, end = self.date_from.date().toPython(), self.date_to.date().toPython()
        self._report = None
        self.table.setRowCount(0)
        if key in BOOKS:
            rep = self._svc.book(self._actor, key, start, end)
        elif key == "ledger":
            rep = self._svc.ledger_report(self._actor, self.account.currentData(), start, end)
        else:
            rep = {"trial": self._svc.trial_report, "result": self._svc.result_report,
                   "journal": self._svc.journal_report}[key](self._actor, start, end)
        self._report = rep
        self.title.setText(rep.title)
        self.subtitle.setText(rep.subtitle)
        self.summary.setText("\n".join(a for a, _ in rep.summary))
        show_report(self.table, rep)

    def export(self, fmt: str) -> None:
        if self._report:
            export_report(self, self._report, lambda: self._svc.company_info(self._actor), fmt)

    # ---------- asientos manuales ----------
    def _manual_tab(self) -> QWidget:
        self.manual_table = make_table(("Fecha", "Concepto", "Importe", "Cuentas", "Estado"))
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.addWidget(_note("Las ventas, los gastos, los cobros, los pagos y la amortización se anotan solos. Aquí va lo "
                            "demás: dinero que aporta o retira, impuestos pagados y saldos iniciales."))
        lay.addLayout(_row(_button("Nuevo asiento…", self.new_entry, self._can_edit),
                           _button("Borrar asiento", self.delete_entry, self._can_edit)))
        lay.addWidget(self.manual_table, 1)
        return page

    def _load_manual(self) -> None:
        self._manual = self._svc.manual_entries(self._actor)
        fill(self.manual_table, [
            (f"{e.entry_date:%d/%m/%Y}", e.concept, money(e.total),
             ", ".join(f"{ln.account} al {'debe' if ln.debit else 'haber'}" for ln in e.lines),
             "Periodo cerrado" if e.period_id else "") for e in self._manual])
        self.manual_table.resizeColumnsToContents()

    def new_entry(self) -> None:
        dlg = EntryDialog(self._accounts, self)
        while dlg.exec() == QDialog.DialogCode.Accepted:
            if self._do(lambda: self._svc.add_manual(self._actor, dlg.value())):
                break

    def delete_entry(self) -> None:
        r = self.manual_table.currentRow()
        if not 0 <= r < len(self._manual):
            QMessageBox.information(self, TITLE, "Seleccione un asiento de la lista.")
            return
        e = self._manual[r]
        if QMessageBox.question(self, TITLE, f"¿Borrar el asiento «{e.concept}» de {money(e.total)}?"
                                ) == QMessageBox.StandardButton.Yes:
            self._do(lambda: self._svc.delete_manual(self._actor, e.id))

    # ---------- cierre ----------
    def _closing_tab(self) -> QWidget:
        self.closed = QLabel()
        self.closed.setStyleSheet("font-size:12pt; font-weight:bold; padding:4px;")
        first = date.today().replace(day=1)
        self.close_date = _date(first - timedelta(days=1))
        self.close_btn = _button("Cerrar el periodo", self.close_period, self._can_edit)
        self.reopen_btn = _button("Reabrir el último cierre…", self.reopen)
        self.reopen_btn.setVisible(permissions.can(self._actor.role, "contabilidad.reabrir"))
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.addWidget(self.closed)
        lay.addWidget(_note("Cierre un periodo cuando ya lo haya revisado con su gestoría. A partir de entonces no se podrá "
                            "registrar, corregir ni anular nada con fecha de ese periodo. El cierre de diciembre pasa los "
                            "ingresos y los gastos del año a resultados."))
        lay.addLayout(_row(QLabel("Cerrar hasta el:"), self.close_date, self.close_btn))
        lay.addLayout(_row(self.reopen_btn))
        lay.addStretch()
        return page

    def _load_closing(self) -> None:
        closed = self._svc.closed_until(self._actor)
        self.closed.setText(f"Contabilidad cerrada hasta el {closed:%d/%m/%Y}." if closed
                            else "No hay ningún periodo cerrado.")
        self.reopen_btn.setEnabled(closed is not None)

    def close_period(self) -> None:
        until = self.close_date.date().toPython()
        if QMessageBox.question(self, TITLE, f"¿Cerrar la contabilidad hasta el {until:%d/%m/%Y}?\nNo se podrá cambiar "
                                "nada con fecha igual o anterior.") == QMessageBox.StandardButton.Yes:
            self._do(lambda: self._svc.close(self._actor, until))

    def reopen(self) -> None:
        reason, ok = QInputDialog.getText(self, TITLE, "¿Por qué se reabre el último periodo cerrado?")
        if ok:
            self._do(lambda: self._svc.reopen(self._actor, reason))

    # ---------- plan de cuentas ----------
    def _accounts_tab(self) -> QWidget:
        self.acc_table = make_table(("Cuenta", "Nombre", "En uso"))
        self.acc_table.currentCellChanged.connect(self._select_account)
        self.acc_code, self.acc_name, self.acc_active = QLineEdit(), QLineEdit(), QCheckBox("En uso")
        self.acc_active.setChecked(True)
        form = QFormLayout()
        form.addRow("&Cuenta:", self.acc_code)
        form.addRow("&Nombre:", self.acc_name)
        form.addRow(self.acc_active)
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.addWidget(self.acc_table, 1)
        lay.addLayout(form)
        lay.addWidget(_note("Si escribe una cuenta que ya existe, se cambia su nombre. Si no existe, se crea."))
        lay.addLayout(_row(_button("Guardar cuenta", self.save_account, self._can_edit)))
        return page

    def _select_account(self, row: int, *_) -> None:
        if 0 <= row < len(self._accounts):
            a = self._accounts[row]
            self.acc_code.setText(a.code)
            self.acc_name.setText(a.name)
            self.acc_active.setChecked(a.active)

    def save_account(self) -> None:
        self._do(lambda: self._svc.save_account(self._actor, Account(
            self.acc_code.text(), self.acc_name.text(), self.acc_active.isChecked())))
