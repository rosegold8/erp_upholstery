"""Informes: selector, parámetros, vista previa y exportación a PDF / Excel."""
from __future__ import annotations

from datetime import date

from PySide6.QtCore import QDate, Qt
from PySide6.QtGui import QFont, QKeySequence, QShortcut
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QDateEdit, QFileDialog,
                               QFormLayout, QGroupBox, QHBoxLayout, QLabel, QListWidget,
                               QMessageBox, QPushButton, QSpinBox, QTableWidget, QTableWidgetItem,
                               QVBoxLayout, QWidget)

from ..core.errors import AppError
from ..core.models import User
from ..domain.reports import Report, format_cell
from ..reports.excel_report import build_report_xlsx
from ..reports.pdf_report import build_report_pdf
from ..services.reports import ReportsService

REPORTS = (
    ("sales", "Ventas por periodo"),
    ("expenses", "Gastos por periodo"),
    ("assets", "Bienes de inversión"),
    ("stock", "Stock valorado"),
    ("receivable", "Cuentas pendientes de cobro"),
    ("payable", "Cuentas pendientes de pago"),
)


class ReportsView(QWidget):
    def __init__(self, service: ReportsService, actor: User, parent=None):
        super().__init__(parent)
        self._svc, self._actor = service, actor
        self._report: Report | None = None

        self.menu = QListWidget()
        self.menu.setMaximumWidth(230)
        for key, title in REPORTS:
            self.menu.addItem(title)
        self.menu.currentRowChanged.connect(self._on_report_changed)

        today = QDate.currentDate()
        self.date_from = QDateEdit(QDate(today.year(), 1, 1))
        self.date_to = QDateEdit(today)
        for d in (self.date_from, self.date_to):
            d.setCalendarPopup(True)
            d.setDisplayFormat("dd/MM/yyyy")
        self.group = QComboBox()
        for k, t in (("documento", "Detalle por documento"), ("mes", "Por mes"),
                     ("cliente", "Por cliente")):
            self.group.addItem(t, k)
        self.expense_group = QComboBox()
        self.expense_group.addItem("Detalle por documento", "documento")
        self.expense_group.addItem("Por categoría", "categoria")
        self.year = QSpinBox()
        self.year.setRange(2000, 2100)
        self.year.setValue(today.year())
        self.category = QComboBox()
        self.category.addItem("Todas las categorías", None)
        try:
            for c in self._svc.categories(actor):
                self.category.addItem(c.name, c.id)
        except AppError:
            pass
        self.include_zero = QCheckBox("Incluir productos sin existencias")
        self.include_inactive = QCheckBox("Incluir productos de baja")
        self.overdue_only = QCheckBox("Solo vencidas")
        self.as_of = QDateEdit(today)
        self.as_of.setCalendarPopup(True)
        self.as_of.setDisplayFormat("dd/MM/yyyy")

        self.form = QFormLayout()
        self._rows = {
            "from": ("Desde:", self.date_from), "to": ("Hasta:", self.date_to),
            "group": ("Agrupar:", self.group), "egroup": ("Agrupar:", self.expense_group),
            "year": ("Año:", self.year), "cat": ("Categoría:", self.category),
            "zero": ("", self.include_zero), "inactive": ("", self.include_inactive),
            "asof": ("A fecha:", self.as_of), "overdue": ("", self.overdue_only),
        }
        for label, w in self._rows.values():
            self.form.addRow(label, w)
        params = QGroupBox("Parámetros")
        params.setLayout(self.form)

        self.generate_btn = QPushButton("Generar (F9)")
        self.generate_btn.clicked.connect(self.generate)
        self.pdf_btn = QPushButton("Exportar PDF (Ctrl+P)")
        self.pdf_btn.clicked.connect(lambda: self.export("pdf"))
        self.xlsx_btn = QPushButton("Exportar Excel (Ctrl+E)")
        self.xlsx_btn.clicked.connect(lambda: self.export("xlsx"))
        buttons = QHBoxLayout()
        for b in (self.generate_btn, self.pdf_btn, self.xlsx_btn):
            buttons.addWidget(b)
        buttons.addStretch()

        self.title = QLabel()
        f = QFont()
        f.setBold(True)
        f.setPointSize(12)
        self.title.setFont(f)
        self.subtitle = QLabel()
        self.subtitle.setWordWrap(True)
        self.table = QTableWidget(0, 0)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setAlternatingRowColors(True)
        self.summary = QLabel()
        self.summary.setWordWrap(True)

        right = QVBoxLayout()
        right.addWidget(params)
        right.addLayout(buttons)
        right.addWidget(self.title)
        right.addWidget(self.subtitle)
        right.addWidget(self.table, 1)
        right.addWidget(self.summary)
        lay = QHBoxLayout(self)
        lay.addWidget(self.menu)
        lay.addLayout(right, 1)

        QShortcut(QKeySequence("F9"), self, activated=self.generate)
        QShortcut(QKeySequence("Ctrl+P"), self, activated=lambda: self.export("pdf"))
        QShortcut(QKeySequence("Ctrl+E"), self, activated=lambda: self.export("xlsx"))
        self.menu.setCurrentRow(0)

    # ---------- parámetros según el informe ----------
    @property
    def kind(self) -> str:
        return REPORTS[max(self.menu.currentRow(), 0)][0]

    def _on_report_changed(self) -> None:
        visible = {
            "sales": ("from", "to", "group"),
            "expenses": ("from", "to", "egroup"),
            "assets": ("year",),
            "stock": ("cat", "zero", "inactive"),
            "receivable": ("asof", "overdue"),
            "payable": ("asof", "overdue"),
        }[self.kind]
        for key, (label, w) in self._rows.items():
            show = key in visible
            w.setVisible(show)
            lbl = self.form.labelForField(w)
            if lbl:
                lbl.setVisible(show)
        self._report = None
        self.table.setRowCount(0)
        self.table.setColumnCount(0)
        self.title.setText("")
        self.subtitle.setText("Elija los parámetros y pulse «Generar».")
        self.summary.setText("")

    # ---------- generación ----------
    def build(self) -> Report:
        k = self.kind
        if k == "sales":
            return self._svc.sales_report(self._actor, self.date_from.date().toPython(),
                                          self.date_to.date().toPython(), self.group.currentData())
        if k == "expenses":
            return self._svc.expenses_report(self._actor, self.date_from.date().toPython(),
                                             self.date_to.date().toPython(), self.expense_group.currentData())
        if k == "assets":
            return self._svc.assets_report(self._actor, self.year.value())
        if k == "stock":
            return self._svc.stock_report(self._actor, self.category.currentData(),
                                          self.include_zero.isChecked(),
                                          self.include_inactive.isChecked())
        return self._svc.pending_report(self._actor, "clientes" if k == "receivable" else "proveedores",
                                        self.overdue_only.isChecked(), self.as_of.date().toPython())

    def generate(self) -> Report | None:
        try:
            self._report = rep = self.build()
        except AppError as exc:
            QMessageBox.warning(self, "Informes", str(exc))
            return None
        self.title.setText(rep.title)
        self.subtitle.setText(rep.subtitle)
        cols = rep.columns
        self.table.setColumnCount(len(cols))
        self.table.setHorizontalHeaderLabels([c.header for c in cols])
        all_rows = list(rep.rows) + ([rep.totals] if rep.totals is not None else [])
        self.table.setRowCount(len(all_rows))
        for i, row in enumerate(all_rows):
            is_total = rep.totals is not None and i == len(all_rows) - 1
            for j, (c, v) in enumerate(zip(cols, row)):
                item = QTableWidgetItem(format_cell(c.kind, v))
                if c.numeric:
                    item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                if is_total:
                    font = item.font()
                    font.setBold(True)
                    item.setFont(font)
                self.table.setItem(i, j, item)
        self.table.resizeColumnsToContents()
        self.table.horizontalHeader().setStretchLastSection(True)
        self.summary.setText("\n".join(f"{a}: {b}" if b else a for a, b in rep.summary))
        if not rep.rows:
            self.summary.setText("Sin datos para los criterios seleccionados.\n" + self.summary.text())
        return rep

    # ---------- exportación ----------
    def export(self, fmt: str) -> None:
        rep = self._report or self.generate()
        if rep is None:
            return
        ext, label, builder = (("pdf", "PDF (*.pdf)", build_report_pdf) if fmt == "pdf"
                               else ("xlsx", "Excel (*.xlsx)", build_report_xlsx))
        default = f"{rep.filename_stem}_{date.today():%Y%m%d}.{ext}"
        path, _ = QFileDialog.getSaveFileName(self, "Guardar informe", default, label)
        if not path:
            return
        try:
            builder(rep, self._svc.company_info(self._actor), path)
        except (AppError, OSError) as exc:
            QMessageBox.warning(self, "Informes", f"No se pudo guardar el fichero:\n{exc}")
            return
        QMessageBox.information(self, "Informes", f"Informe guardado en:\n{path}")
