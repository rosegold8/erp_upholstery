"""Impuestos: borradores de los modelos, libros registro, calendario y porcentajes con vigencia."""
from __future__ import annotations

from datetime import date
from decimal import Decimal

from PySide6.QtCore import QDate, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QDateEdit, QDialog, QDialogButtonBox,
                               QDoubleSpinBox, QFormLayout, QHBoxLayout, QInputDialog, QLabel, QMessageBox,
                               QPushButton, QSpinBox, QTableWidget, QTableWidgetItem, QTabWidget, QVBoxLayout,
                               QWidget)

from ..core import permissions
from ..core.errors import AppError
from ..core.models import User
from ..domain.reports import Report
from ..domain.taxes import PARAMETERS, Deadline, quarter_of
from ..services.taxes import BOOKS, FILED_BOXES, TaxesService
from .widgets import export_report, show_report

TITLE = "Impuestos"
RED = QColor("#b00020")


def _table(columns=()) -> QTableWidget:
    t = QTableWidget(0, len(columns))
    t.setHorizontalHeaderLabels(columns)
    t.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    t.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    t.setAlternatingRowColors(True)
    t.horizontalHeader().setStretchLastSection(True)
    return t


def _fill(table: QTableWidget, rows, red=()) -> None:
    table.setRowCount(len(rows))
    for i, row in enumerate(rows):
        for j, v in enumerate(row):
            item = QTableWidgetItem(v)
            if i in red:
                item.setForeground(RED)
            table.setItem(i, j, item)
    table.resizeColumnsToContents()
    table.horizontalHeader().setStretchLastSection(True)


def _spin(value, minimum=-99999999.0) -> QDoubleSpinBox:
    s = QDoubleSpinBox()
    s.setDecimals(2)
    s.setRange(minimum, 99999999.0)
    s.setValue(float(value))
    return s


def _year(value: int) -> QSpinBox:
    s = QSpinBox()
    s.setRange(2000, 2100)
    s.setValue(value)
    return s


def _date(value: date) -> QDateEdit:
    d = QDateEdit(QDate(value))
    d.setCalendarPopup(True)
    d.setDisplayFormat("dd/MM/yyyy")
    return d


class FilingDialog(QDialog):
    """Fecha y resultado de una declaración ya presentada."""

    def __init__(self, title: str, boxes: dict[str, Decimal], ask_refund: bool, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Registrar como presentado")
        self.filed_on = _date(date.today())
        self.boxes = {c: _spin(v) for c, v in boxes.items()}
        self.refund = QCheckBox("Pedí la devolución en lugar de compensar")
        form = QFormLayout(self)
        form.addRow(QLabel(f"<b>{title}</b>"))
        form.addRow("Fecha de presentación:", self.filed_on)
        for code, spin in self.boxes.items():
            form.addRow(f"Casilla {code}:", spin)
        if ask_refund:
            form.addRow(self.refund)
        if boxes:
            note = QLabel("Si presentó otras cifras, escríbalas aquí: los periodos siguientes partirán de ellas.")
            note.setWordWrap(True)
            form.addRow(note)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Save).setText("Registrar")
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("Cancelar")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)

    def amounts(self) -> dict[str, Decimal]:
        return {c: Decimal(f"{s.value():.2f}") for c, s in self.boxes.items()}


class TaxesView(QWidget):
    notice_changed = Signal(str)

    def __init__(self, svc: TaxesService, actor: User, parent=None):
        super().__init__(parent)
        self._svc, self._actor = svc, actor
        self._can_edit = permissions.can(actor.role, "fiscal.editar")
        self._report: Report | None = None
        self._deadlines: list[Deadline] = []
        self.notice = QLabel()
        self.notice.setWordWrap(True)
        self.notice.setStyleSheet("color:#b00020; font-weight:bold; padding:4px;")
        self.tabs = QTabWidget()
        self.tabs.addTab(self._models_tab(), "Modelos y libros")
        self.tabs.addTab(self._calendar_tab(), "Calendario")
        self.tabs.addTab(self._parameters_tab(), "Porcentajes y límites")
        self.tabs.currentChanged.connect(self.refresh)
        lay = QVBoxLayout(self)
        lay.addWidget(self.notice)
        lay.addWidget(self.tabs, 1)
        self._load_notice()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self.refresh()

    def refresh(self) -> None:
        self._load_notice()
        (self.calculate, self.load_calendar, self.load_parameters)[self.tabs.currentIndex()]()

    def _load_notice(self) -> None:
        try:
            items = self._svc.pending(self._actor)
        except AppError as exc:
            self.notice.setText(str(exc))
            return
        parts = [f"{d.model} ({d.period}): {'venció' if d.due < date.today() else 'vence'} el {d.due:%d/%m/%Y}"
                 for d in items]
        self.notice.setText("Plazos de impuestos: " + "; ".join(parts) if parts else "")
        self.notice.setVisible(bool(parts))
        self.notice_changed.emit(self.notice.text())

    def _buttons(self, *specs) -> tuple[QHBoxLayout, list[QPushButton]]:
        row, out = QHBoxLayout(), []
        for text, slot in specs:
            b = QPushButton(text)
            b.clicked.connect(slot)
            row.addWidget(b)
            out.append(b)
        row.addStretch()
        return row, out

    # ---------- modelos y libros ----------
    def _models_tab(self) -> QWidget:
        today = date.today()
        # lo habitual es preparar el trimestre que acaba de terminar
        last = quarter_of(today) - 1 or 4
        self.year = _year(today.year - (last == 4))
        self.period = QComboBox()
        for q in range(1, 5):
            self.period.addItem(f"{q}.º trimestre", q)
        self.period.addItem("Todo el año", 0)
        self.period.setCurrentIndex(last - 1)
        self.what = QComboBox()
        self.what.setMinimumWidth(320)
        self.title, self.subtitle, self.notes = QLabel(), QLabel(), QLabel()
        self.title.setStyleSheet("font-size:14pt; font-weight:bold;")
        self.notes.setWordWrap(True)
        self.table = _table()
        head = QHBoxLayout()
        for label, w in (("Año:", self.year), ("Periodo:", self.period), ("Ver:", self.what)):
            head.addWidget(QLabel(label))
            head.addWidget(w)
        head.addStretch()
        row, (_, _, self.file_btn, self.unfile_btn, self.prior_btn) = self._buttons(
            ("Exportar PDF", lambda: self.export("pdf")), ("Exportar Excel", lambda: self.export("xlsx")),
            ("Registrar como presentado…", self.register), ("Quitar el registro", self.unregister),
            ("Rendimiento del año anterior…", self.edit_prior_net))
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.addLayout(head)
        lay.addLayout(row)
        for w in (self.title, self.subtitle, self.notes):
            lay.addWidget(w)
        lay.addWidget(self.table, 1)
        self._load_choices()
        self.year.valueChanged.connect(self.calculate)
        self.period.currentIndexChanged.connect(self._load_choices)
        self.period.currentIndexChanged.connect(self.calculate)
        self.what.currentIndexChanged.connect(self.calculate)
        return page

    def _load_choices(self) -> None:
        models = ((("303", "303: IVA"), ("130", "130: pago fraccionado del IRPF"),
                   ("111", "111: retenciones a profesionales"), ("115", "115: retenciones de alquileres"))
                  if self.period.currentData() else
                  (("390", "390: resumen anual de IVA"), ("347", "347: operaciones con terceros")))
        old = self.what.currentData()
        self.what.blockSignals(True)
        self.what.clear()
        for key, text in (*models, *BOOKS.items()):
            self.what.addItem(text, key)
        self.what.setCurrentIndex(max(self.what.findData(old), 0))
        self.what.blockSignals(False)

    def _where(self) -> tuple[str, int, int]:
        return self.what.currentData(), self.year.value(), self.period.currentData()

    def _build(self) -> Report | None:
        key, year, quarter = self._where()
        if key in BOOKS:
            return self._svc.book(self._actor, key, year, quarter)
        if key == "347":
            return self._svc.report_347(self._actor, year)
        if key == "390":
            return self._svc.model_report(self._svc.annual_vat(self._actor, year), f"Año {year}")
        model = next((m for m in self._svc.quarter(self._actor, year, quarter) if m.code == key), None)
        return self._svc.model_report(model, f"{quarter}.º trimestre de {year}") if model else None

    def calculate(self) -> None:
        key = self._where()[0]
        try:
            self._report = rep = self._build()
        except AppError as exc:
            self._report = rep = None
            QMessageBox.warning(self, TITLE, str(exc))
        self.file_btn.setEnabled(self._can_edit and rep is not None and key in FILED_BOXES)
        self.unfile_btn.setEnabled(self._can_edit and key in FILED_BOXES)
        self.prior_btn.setVisible(self._can_edit and key == "130")
        if rep is None:
            self.title.setText("Sin nada que declarar")
            self.subtitle.setText("No hay importes de este modelo en el periodo elegido.")
            self.notes.clear()
            self.table.setRowCount(0)
            return
        self.title.setText(rep.title)
        self.subtitle.setText(rep.subtitle)
        self.notes.setText("\n".join(f"{a} {b}" if b else a for a, b in rep.summary))
        show_report(self.table, rep)

    def export(self, fmt: str) -> None:
        if self._report:
            export_report(self, self._report, lambda: self._svc.company_info(self._actor), fmt)

    def _do(self, action) -> None:
        try:
            action()
        except AppError as exc:
            QMessageBox.warning(self, TITLE, str(exc))
        self.refresh()

    def register(self) -> None:
        key, year, quarter = self._where()
        try:
            boxes = self._svc.computed_boxes(self._actor, key, year, quarter)
        except AppError as exc:
            QMessageBox.warning(self, TITLE, str(exc))
            return
        dlg = FilingDialog(f"Modelo {key}, {self.period.currentText()} de {year}", boxes,
                           key == "303" and quarter == 4, self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self._do(lambda: self._svc.register_filing(
                self._actor, key, year, quarter, dlg.filed_on.date().toPython(), dlg.amounts(),
                dlg.refund.isChecked()))

    def unregister(self) -> None:
        if QMessageBox.question(self, TITLE, "¿Quitar la anotación de que este modelo se presentó?\n"
                                "Los periodos siguientes volverán a usar las cifras calculadas."
                                ) == QMessageBox.StandardButton.Yes:
            self._do(lambda: self._svc.remove_filing(self._actor, *self._where()))

    def edit_prior_net(self) -> None:
        year = self.year.value()
        value = self._svc.prior_net(self._actor, year)
        text, ok = QInputDialog.getText(
            self, TITLE, f"Rendimiento neto de sus actividades en {year - 1}, según la declaración de la renta.\n"
            "Déjelo vacío si no lo sabe.", text="" if value is None else str(value))
        if ok:
            self._do(lambda: self._svc.set_prior_net(self._actor, year, text.strip().replace(",", ".")))

    # ---------- calendario ----------
    def _calendar_tab(self) -> QWidget:
        self.cal_year = _year(self.year.value())
        self.cal_year.valueChanged.connect(self.load_calendar)
        self.calendar = _table(("Modelo", "Qué es", "Periodo", "Desde", "Último día", "Estado"))
        self.calendar.doubleClicked.connect(self.open_deadline)
        head = QHBoxLayout()
        head.addWidget(QLabel("Declaraciones del año:"))
        head.addWidget(self.cal_year)
        head.addStretch()
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.addLayout(head)
        lay.addWidget(self.calendar, 1)
        note = QLabel("Doble clic para ver el modelo. Si el último día es festivo, el plazo se alarga al siguiente día "
                      "hábil. Con domiciliación bancaria termina unos días antes: compruébelo en la sede de la "
                      "Agencia Tributaria.")
        note.setWordWrap(True)
        lay.addWidget(note)
        return page

    def load_calendar(self) -> None:
        try:
            self._deadlines = self._svc.calendar(self._actor, self.cal_year.value())
        except AppError as exc:
            QMessageBox.warning(self, TITLE, str(exc))
            return
        today, rows, red = date.today(), [], set()
        for i, d in enumerate(self._deadlines):
            if d.filed_on:
                state = f"Presentado el {d.filed_on:%d/%m/%Y}"
            elif not d.can_file:
                state = "Lo carga el banco"
            elif today > d.due:
                state = "Plazo vencido, no consta como presentado"
                red.add(i)
            elif today >= d.opens:
                state = f"Quedan {(d.due - today).days} días"
            else:
                state = "Aún no se puede presentar"
            rows.append((d.model, d.title, d.period, f"{d.opens:%d/%m/%Y}", f"{d.due:%d/%m/%Y}", state))
        _fill(self.calendar, rows, red)

    def open_deadline(self) -> None:
        r = self.calendar.currentRow()
        if 0 <= r < len(self._deadlines):
            d = self._deadlines[r]
            self.year.setValue(d.year)
            self.period.setCurrentIndex(self.period.findData(d.quarter))
            self.what.setCurrentIndex(max(self.what.findData("390" if d.model == "303" and not d.quarter
                                                             else d.model), 0))
            self.tabs.setCurrentIndex(0)

    # ---------- parámetros ----------
    def _parameters_tab(self) -> QWidget:
        self.parameters = _table(("Concepto", "Desde", "Valor"))
        self.param = QComboBox()
        for name, (label, unit) in PARAMETERS.items():
            self.param.addItem(f"{label} ({unit})", name)
        self.param.currentIndexChanged.connect(self._param_changed)
        self.valid_from, self.value = _date(date.today()), _spin(0, 0)
        self.yes_no = QCheckBox("Sí")
        row, _ = self._buttons(("Guardar el cambio", self.save_parameter))
        form = QFormLayout()
        form.addRow("Cambiar:", self.param)
        form.addRow("A partir del:", self.valid_from)
        form.addRow("Nuevo valor:", self.value)
        form.addRow("", self.yes_no)
        form.addRow(row)
        page = QWidget()
        lay = QVBoxLayout(page)
        note = QLabel("Un cambio vale desde la fecha que indique. Los periodos que terminan antes conservan su valor.")
        note.setWordWrap(True)
        lay.addWidget(note)
        lay.addWidget(self.parameters, 1)
        box = QWidget()
        box.setLayout(form)
        box.setVisible(self._can_edit)
        lay.addWidget(box)
        self._param_changed()
        return page

    def _param_changed(self) -> None:
        yes_no = PARAMETERS[self.param.currentData()][1] == "sí/no"
        self.value.setVisible(not yes_no)
        self.yes_no.setVisible(yes_no)

    def load_parameters(self) -> None:
        try:
            rows = self._svc.parameters(self._actor)
        except AppError as exc:
            QMessageBox.warning(self, TITLE, str(exc))
            return
        always = min((p.valid_from for p in rows), default=None)
        _fill(self.parameters, [(PARAMETERS[p.name][0], "Siempre" if p.valid_from == always
                                 else f"{p.valid_from:%d/%m/%Y}", p.text()) for p in rows])

    def save_parameter(self) -> None:
        value = int(self.yes_no.isChecked()) if self.yes_no.isVisibleTo(self) else f"{self.value.value():.2f}"
        self._do(lambda: self._svc.set_parameter(self._actor, self.param.currentData(),
                                                 self.valid_from.date().toPython(), value))
