"""Controles compartidos por varios formularios."""
from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Callable

from PySide6.QtCore import QDate, Qt
from PySide6.QtWidgets import (QAbstractItemView, QComboBox, QDateEdit, QDialog, QDialogButtonBox, QDoubleSpinBox,
                               QFileDialog, QHBoxLayout, QLabel, QMessageBox, QPushButton, QTableWidget,
                               QTableWidgetItem, QWidget)

from ..core.errors import AppError
from ..domain.product import VAT_RATES
from ..domain.reports import Report, format_cell
from ..reports.excel_report import build_report_xlsx
from ..reports.pdf_report import build_report_pdf


class VatCombo(QComboBox):
    """Desplegable con los tipos de IVA. No usa `findData`: Qt compara los Decimal por identidad y no
    encuentra el 21.00 que llega de la base."""

    def __init__(self, rate: Decimal, parent=None):
        super().__init__(parent)
        for r in VAT_RATES:
            self.addItem(f"{r:.0f} %", r)
        self.set_rate(rate)

    def set_rate(self, rate: Decimal) -> None:
        self.setCurrentIndex(VAT_RATES.index(rate))


def date_edit(value: date) -> QDateEdit:
    d = QDateEdit(QDate(value))
    d.setCalendarPopup(True)
    d.setDisplayFormat("dd/MM/yyyy")
    return d


def button(text: str, slot, enabled: bool = True) -> QPushButton:
    b = QPushButton(text)
    b.setAutoDefault(False)
    b.clicked.connect(slot)
    b.setEnabled(enabled)
    return b


def row_of(*widgets) -> QHBoxLayout:
    row = QHBoxLayout()
    for w in widgets:
        row.addWidget(w)
    row.addStretch()
    return row


def note(text: str) -> QLabel:
    label = QLabel(text)
    label.setWordWrap(True)
    return label


def show_report(table: QTableWidget, rep: Report) -> None:
    """Vista previa de un informe en una tabla, con los totales en negrita."""
    table.setColumnCount(len(rep.columns))
    table.setHorizontalHeaderLabels([c.header for c in rep.columns])
    rows = list(rep.rows) + ([rep.totals] if rep.totals is not None else [])
    table.setRowCount(len(rows))
    for i, row in enumerate(rows):
        for j, (c, v) in enumerate(zip(rep.columns, row)):
            item = QTableWidgetItem(format_cell(c.kind, v))
            if c.numeric:
                item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            if i == len(rep.rows):
                font = item.font()
                font.setBold(True)
                item.setFont(font)
            table.setItem(i, j, item)
    table.resizeColumnsToContents()
    table.horizontalHeader().setStretchLastSection(True)


def export_report(parent: QWidget, rep: Report, company: Callable[[], dict], fmt: str) -> None:
    """Pregunta dónde guardar el informe y lo escribe en PDF o Excel."""
    ext, label, builder = (("pdf", "PDF (*.pdf)", build_report_pdf) if fmt == "pdf"
                           else ("xlsx", "Excel (*.xlsx)", build_report_xlsx))
    default = f"{rep.filename_stem}_{date.today():%Y%m%d}.{ext}"
    path, _ = QFileDialog.getSaveFileName(parent, "Guardar informe", default, label)
    if not path:
        return
    try:
        builder(rep, company(), path)
    except (AppError, OSError) as exc:
        QMessageBox.warning(parent, "Informes", f"No se pudo guardar el fichero:\n{exc}")
        return
    QMessageBox.information(parent, "Informes", f"Informe guardado en:\n{path}")


def spin(value=0, decimals: int = 2, maximum: float = 9999999.99, suffix: str = " €") -> QDoubleSpinBox:
    s = QDoubleSpinBox()
    s.setDecimals(decimals)
    s.setRange(0, maximum)
    s.setSuffix(suffix)
    s.setValue(float(value or 0))
    return s


def cm(value=0) -> QDoubleSpinBox:
    return spin(value, 1, 9999.9, " cm")


def dec(s: QDoubleSpinBox) -> Decimal:
    return Decimal(f"{s.value():.{s.decimals()}f}")


def table(headers: tuple[str, ...]) -> QTableWidget:
    t = QTableWidget(0, len(headers))
    t.setHorizontalHeaderLabels(headers)
    t.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    t.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    t.horizontalHeader().setStretchLastSection(True)
    return t


def fill(t: QTableWidget, rows: list[tuple]) -> None:
    t.setRowCount(len(rows))
    for i, row in enumerate(rows):
        for j, v in enumerate(row):
            t.setItem(i, j, QTableWidgetItem(v))
    t.resizeColumnsToContents()


def buttons(dlg: QDialog, accept: str, slot) -> QDialogButtonBox:
    bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
    bb.addButton(accept, QDialogButtonBox.ButtonRole.AcceptRole)
    bb.accepted.connect(slot)
    bb.rejected.connect(dlg.reject)
    return bb
