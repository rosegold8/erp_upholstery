"""Tesorería: extractos del banco, conciliación y previsión de cobros y pagos."""
from __future__ import annotations

from decimal import Decimal
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QDialog, QDialogButtonBox,
                               QFileDialog, QFormLayout, QInputDialog, QLabel, QLineEdit, QMessageBox, QSplitter,
                               QTabWidget, QVBoxLayout, QWidget)

from ..core import permissions
from ..core.errors import AppError
from ..core.models import User
from ..domain.accounting import METHOD_LABELS, METHODS
from ..domain.bank import PENDING, STATUS_LABELS, BankAccount, BankTransaction, Candidate
from ..domain.reports import Report, money
from ..services.treasury import TreasuryService
from . import theme
from .widgets import NumberEdit, EmptyTable, button, export_report, fill, layout_columns, note, primary, row_of, show_report, table

TITLE = "Tesorería"

class PostDialog(QDialog):
    """Cuenta y concepto para un movimiento que no es de un cliente ni de un proveedor."""

    def __init__(self, t: BankTransaction, accounts, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Anotar en una cuenta")
        self.setMinimumWidth(480)
        self.account, self.concept = QComboBox(), QLineEdit(t.concept)
        self.concept.setMaxLength(250)
        for a in accounts:
            self.account.addItem(f"{a.code} {a.name}", a.code)
        self.account.setCurrentIndex(max(self.account.findData("550" if t.amount > 0 else "626"), 0))
        form = QFormLayout(self)
        form.addRow(QLabel(f"<b>{t.booked_on:%d/%m/%Y}   {money(t.amount)}</b>"))
        form.addRow("&Cuenta:", self.account)
        form.addRow("C&oncepto:", self.concept)
        form.addRow(note("Habituales: 626 comisiones del banco, 550 dinero que aporta o retira, 475 IVA pagado, 473 pago "
                         "fraccionado del IRPF, 4751 retenciones pagadas, 570 efectivo ingresado o sacado."))
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Save).setText("Anotar")
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("Cancelar")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)


class TreasuryView(QWidget):
    def __init__(self, svc: TreasuryService, actor: User, parent=None):
        super().__init__(parent)
        self._svc, self._actor = svc, actor
        self._can_edit = permissions.can(actor.role, "tesoreria.editar")
        self._accounts: list[BankAccount] = []
        self._rows: list[BankTransaction] = []
        self._candidates: list[Candidate] = []
        self._report: Report | None = None
        self.tabs = QTabWidget()
        for page, title in ((self._bank_tab(), "Conciliar con el banco"), (self._forecast_tab(), "Previsión"),
                            (self._missing_tab(), "Sin conciliar"), (self._accounts_tab(), "Cuentas bancarias")):
            self.tabs.addTab(page, title)
        self.tabs.currentChanged.connect(self.refresh)
        lay = QVBoxLayout(self)
        lay.addWidget(self.tabs)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self.refresh()

    def refresh(self) -> None:
        try:
            self._load_accounts()
            (self._load_transactions, self._load_forecast, self._load_missing,
             lambda: None)[self.tabs.currentIndex()]()
        except AppError as exc:
            QMessageBox.warning(self, TITLE, str(exc))

    def _do(self, action) -> bool:
        """Ejecuta una operación, muestra el error si lo hay y actualiza la pantalla."""
        ok = True
        try:
            action()
        except AppError as exc:
            QMessageBox.warning(self, TITLE, str(exc))
            ok = False
        self.refresh()
        return ok

    # ---------- conciliar ----------
    def _bank_tab(self) -> QWidget:
        self.account = QComboBox()
        self.account.setMinimumWidth(220)
        self.pending_only = QCheckBox("Solo pendientes")
        self.pending_only.setChecked(True)
        self.table = table(("Fecha", "Concepto", "Importe", "Saldo", "Estado"))
        layout_columns(self.table, 1, (2, 3))
        self.no_account = EmptyTable(self.table, "Para comparar con el banco, cree primero su cuenta.",
                                     *(("Crear cuenta", lambda: self.tabs.setCurrentIndex(3)) if self._can_edit else ()))
        self.options = table(("", "Puede ser", "Importe"))
        layout_columns(self.options, 1, (2,))
        self.options.setSelectionMode(QAbstractItemView.SelectionMode.MultiSelection)
        self.method = QComboBox()
        for m in METHODS:
            if m != "efectivo":
                self.method.addItem(METHOD_LABELS[m], m)
        self.info = note("")
        edit = self._can_edit
        self.confirm_btn = button("Confirmar lo elegido", self.confirm)
        self.post_btn = button("Anotar en una cuenta…", self.post)
        self.discard_btn = button("Descartar…", self.discard)
        self.undo_btn = button("Deshacer", self.undo)
        top, bottom = QWidget(), QWidget()
        lay = QVBoxLayout(top)
        lay.addLayout(row_of(QLabel("Cuenta:"), self.account, primary(button("Importar extracto…", self.import_file, edit)),
                             self.pending_only))
        lay.addWidget(self.table, 1)
        lay = QVBoxLayout(bottom)
        lay.addWidget(self.info)
        lay.addWidget(self.options, 1)
        lay.addLayout(row_of(self.confirm_btn, QLabel("Forma de pago:"), self.method, self.post_btn, self.discard_btn,
                             self.undo_btn))
        split = QSplitter(Qt.Orientation.Vertical)
        split.addWidget(top)
        split.addWidget(bottom)
        self.account.currentIndexChanged.connect(self.refresh)
        self.pending_only.toggled.connect(self.refresh)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)   # las propuestas son de uno solo
        self.table.itemSelectionChanged.connect(self._load_options)
        return split

    def _load_accounts(self) -> None:
        self._accounts = self._svc.accounts(self._actor)
        old = self.account.currentData()
        self.account.blockSignals(True)
        self.account.clear()
        for a in self._accounts:
            if a.active:
                self.account.addItem(a.name + (f" (…{a.last4})" if a.last4 else ""), a.id)
        self.account.setCurrentIndex(max(self.account.findData(old), 0))
        self.account.blockSignals(False)
        fill(self.acc_table, [(a.name, a.last4, "Sí" if a.active else "No") for a in self._accounts], resize=False)
        self.acc_empty.explain()

    def _load_transactions(self) -> None:
        current, position = self._selected(), self.table.currentRow()
        account_id = self.account.currentData()
        self._rows = self._svc.transactions(self._actor, account_id, self.pending_only.isChecked()) if account_id else []
        self.table.blockSignals(True)
        fill(self.table, [(f"{t.booked_on:%d/%m/%Y}", t.concept, money(t.amount),
                           "" if t.balance is None else money(t.balance), STATUS_LABELS[t.status]) for t in self._rows],
             colors=[None if t.status == PENDING else theme.color("muted") for t in self._rows], resize=False)
        self.no_account.explain(text="" if not self._accounts else
                                "No queda nada por conciliar. Descargue del banco el extracto (Norma 43, Excel o CSV) e "
                                "impórtelo." if self.pending_only.isChecked() else
                                "No hay movimientos. Descargue del banco el extracto (Norma 43, Excel o CSV) e impórtelo.")
        self.table.clearSelection()
        if self._rows:
            # el mismo movimiento o, si ya no está en la lista, el que ocupa su lugar
            same = next((i for i, t in enumerate(self._rows) if current and t.id == current.id), None)
            self.table.selectRow(same if same is not None else min(max(position, 0), len(self._rows) - 1))
        self.table.blockSignals(False)                  # así las propuestas se buscan una sola vez
        self._load_options()

    def _selected(self) -> BankTransaction | None:
        r = self.table.currentRow()
        return self._rows[r] if 0 <= r < len(self._rows) else None

    def _load_options(self) -> None:
        t = self._selected()
        pending = t is not None and t.status == PENDING
        try:
            self._candidates = self._svc.proposals(self._actor, t.id) if pending else []
            detail = self._svc.detail(self._actor, t.id) if t and not pending else ""
        except AppError as exc:
            self._candidates, detail = [], str(exc)
        fill(self.options, [("Coincide" if c.suggested else "", c.text, money(c.amount)) for c in self._candidates],
             colors=[theme.color("success") if c.suggested else None for c in self._candidates], resize=False)
        self.options.resizeColumnsToContents()
        self.options.setColumnWidth(1, 520)
        self.options.clearSelection()
        # si solo hay una coincidencia se marca, pero siempre la confirma una persona
        if sum(c.suggested for c in self._candidates) == 1:
            self.options.selectRow(0)
        if not self._accounts:
            self.info.setText("Empiece por crear su cuenta en la pestaña «Cuentas bancarias».")
        elif t is None:
            self.info.setText("Aquí saldrá a qué puede corresponder el movimiento que elija.")
        elif not pending:
            self.info.setText(f"{STATUS_LABELS[t.status]}: {detail}")
        elif self._candidates:
            self.info.setText("Elija a qué corresponde. Puede marcar varias líneas si entre todas suman el movimiento.")
        else:
            self.info.setText("Nada pendiente encaja. Si es una comisión, un impuesto o dinero suyo, anótelo en una cuenta.")
        for b in (self.confirm_btn, self.post_btn, self.discard_btn):
            b.setEnabled(self._can_edit and pending)
        self.confirm_btn.setEnabled(self.confirm_btn.isEnabled() and bool(self._candidates))
        self.undo_btn.setEnabled(self._can_edit and t is not None and not pending)

    def import_file(self) -> None:
        account_id = self.account.currentData()
        if account_id is None:
            QMessageBox.information(self, TITLE, "Cree antes su cuenta en la pestaña «Cuentas bancarias».")
            return
        path, _ = QFileDialog.getOpenFileName(
            self, "Importar extracto", "", "Extractos (*.n43 *.q43 *.c43 *.aeb *.txt *.csv *.xlsx);;Todos los ficheros (*)")
        if not path:
            return
        try:
            new, known = self._svc.import_statement(self._actor, account_id, Path(path).read_bytes())
        except (AppError, OSError) as exc:
            QMessageBox.warning(self, TITLE, f"No se ha importado nada.\n{exc}")
            return
        self.refresh()
        QMessageBox.information(self, TITLE, f"Movimientos nuevos: {new}."
                                + (f"\nYa estaban importados: {known}." if known else ""))

    def confirm(self) -> None:
        t = self._selected()
        chosen = [self._candidates[i.row()] for i in self.options.selectionModel().selectedRows()]
        if t is None:
            return
        self._do(lambda: self._svc.confirm(self._actor, t.id, [(c.kind, c.ref_id) for c in chosen],
                                           self.method.currentData()))

    def post(self) -> None:
        t = self._selected()
        if t is None:
            return
        dlg = PostDialog(t, self._svc.posting_accounts(self._actor), self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self._do(lambda: self._svc.post_to_account(self._actor, t.id, dlg.account.currentData(), dlg.concept.text()))

    def discard(self) -> None:
        t = self._selected()
        if t is None:
            return
        reason, ok = QInputDialog.getText(self, TITLE, "No tendrá ningún efecto en la contabilidad.\n¿Por qué se descarta?")
        if ok:
            self._do(lambda: self._svc.discard(self._actor, t.id, reason))

    def undo(self) -> None:
        t = self._selected()
        if t is not None:
            self._do(lambda: self._svc.undo(self._actor, t.id))

    # ---------- previsión ----------
    def _forecast_tab(self) -> QWidget:
        self.own_balance = QCheckBox("Escribir yo el saldo de partida:")
        self.opening = NumberEdit()
        self.opening.setDecimals(2)
        self.opening.setRange(-9999999.99, 9999999.99)
        self.opening.setSuffix(" €")
        self.opening.setKeyboardTracking(False)
        self.opening.setEnabled(False)
        self.forecast, self.forecast_note = table(()), note("")
        self.forecast_note.setMinimumHeight(60)
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.addLayout(row_of(self.own_balance, self.opening, button("Exportar PDF", lambda: self.export("pdf")),
                             button("Exportar Excel", lambda: self.export("xlsx"))))
        lay.addWidget(self.forecast, 1)
        lay.addWidget(self.forecast_note)
        self.own_balance.toggled.connect(self.opening.setEnabled)
        self.own_balance.toggled.connect(self.refresh)
        self.opening.valueChanged.connect(self.refresh)
        return page

    def _load_forecast(self) -> None:
        opening = Decimal(f"{self.opening.value():.2f}") if self.own_balance.isChecked() else None
        self._report = self._svc.forecast_report(self._actor, opening)
        show_report(self.forecast, self._report)
        self.forecast_note.setText("\n".join(f"{a}." for a, _ in self._report.summary))

    def _missing_tab(self) -> QWidget:
        self.missing = table(())
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.addWidget(note("Cobros y pagos registrados que no han aparecido en el banco. Si alguno es antiguo, compruebe que "
                           "se hizo de verdad."))
        lay.addLayout(row_of(button("Exportar PDF", lambda: self.export("pdf")),
                             button("Exportar Excel", lambda: self.export("xlsx"))))
        lay.addWidget(self.missing, 1)
        return page

    def _load_missing(self) -> None:
        self._report = self._svc.not_in_bank(self._actor)
        show_report(self.missing, self._report)

    def export(self, fmt: str) -> None:
        if self._report:
            export_report(self, self._report, lambda: self._svc.company_info(self._actor), fmt)

    # ---------- cuentas ----------
    def _accounts_tab(self) -> QWidget:
        self.acc_table = table(("Cuenta", "Acaba en", "En uso"))
        self.acc_empty = EmptyTable(self.acc_table, "Todavía no hay cuentas. Escriba el nombre de la suya aquí debajo y "
                                    "pulse «Guardar cuenta».")
        self.acc_table.currentCellChanged.connect(self._select_account)
        self.acc_name, self.acc_last4, self.acc_active = QLineEdit(), QLineEdit(), QCheckBox("En uso")
        self.acc_last4.setMaxLength(4)
        self.acc_active.setChecked(True)
        self._acc_id: int | None = None
        form = QFormLayout()
        form.addRow("&Nombre:", self.acc_name)
        form.addRow("&Cuatro últimas cifras:", self.acc_last4)
        form.addRow(self.acc_active)
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.addWidget(self.acc_table, 1)
        lay.addLayout(form)
        lay.addWidget(note("Las cuatro últimas cifras evitan importar el extracto de otra cuenta. El número completo no se "
                           "guarda aquí."))
        lay.addLayout(row_of(button("Nueva", self.new_account, self._can_edit),
                             button("Guardar cuenta", self.save_account, self._can_edit)))
        return page

    def _select_account(self, row: int, *_) -> None:
        if 0 <= row < len(self._accounts):
            a = self._accounts[row]
            self._acc_id = a.id
            self.acc_name.setText(a.name)
            self.acc_last4.setText(a.last4)
            self.acc_active.setChecked(a.active)

    def new_account(self) -> None:
        self.acc_table.setCurrentCell(-1, -1)
        self._acc_id = None
        self.acc_name.clear()
        self.acc_last4.clear()
        self.acc_active.setChecked(True)

    def save_account(self) -> None:
        if self._do(lambda: self._svc.save_account(self._actor, BankAccount(
                self.acc_name.text(), self.acc_last4.text(), self.acc_active.isChecked(), self._acc_id))):
            self.new_account()
