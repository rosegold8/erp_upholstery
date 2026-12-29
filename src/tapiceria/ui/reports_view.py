"""Informes: selector, parámetros, vista previa y exportación a PDF / Excel."""
from __future__ import annotations

from PySide6.QtCore import QDate
from PySide6.QtGui import QFont, QKeySequence, QShortcut
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QDateEdit, QFormLayout, QGroupBox, QHBoxLayout,
                               QLabel, QListWidget, QMessageBox, QPushButton, QSpinBox, QTableWidget, QVBoxLayout,
                               QWidget)

from ..core.errors import AppError
from ..core.models import User
from ..domain.reports import Report
from ..services.reports import ReportsService
from .widgets import EmptyTable, export_report, primary, show_report

REPORTS = (
    ("sales", "Ventas por periodo"),
    ("expenses", "Gastos por periodo"),
    ("assets", "Bienes de inversión"),
    ("stock", "Stock valorado"),
    ("receivable", "Cuentas pendientes de cobro"),
    ("payable", "Cuentas pendientes de pago"),
    ("profit", "Rentabilidad de los trabajos"),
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
        self.profit_group = QComboBox()
        self.profit_group.addItem("Por encargo", "trabajo")
        self.profit_group.addItem("Por tipo de trabajo", "tipo")
        self.include_open = QCheckBox("Incluir los que siguen en el taller")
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
            "pgroup": ("Agrupar:", self.profit_group), "open": ("", self.include_open),
            "year": ("Año:", self.year), "cat": ("Categoría:", self.category),
            "zero": ("", self.include_zero), "inactive": ("", self.include_inactive),
            "asof": ("A fecha:", self.as_of), "overdue": ("", self.overdue_only),
        }
        for label, w in self._rows.values():
            self.form.addRow(label, w)
        params = QGroupBox("Parámetros")
        params.setLayout(self.form)

        self.generate_btn = primary(QPushButton("Generar (F9)"))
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
            "profit": ("from", "to", "pgroup", "open"),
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
        if (empty := self.table.findChild(EmptyTable)):
            empty.hide()                      # todavía no se ha generado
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
        if k == "profit":
            return self._svc.profit_report(self._actor, self.date_from.date().toPython(), self.date_to.date().toPython(),
                                           self.profit_group.currentData(), self.include_open.isChecked())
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
        show_report(self.table, rep)
        self.summary.setText("\n".join(f"{a}: {b}" if b else a for a, b in rep.summary))
        if not rep.rows:
            self.summary.setText("Sin datos para los criterios seleccionados.\n" + self.summary.text())
        return rep

    # ---------- exportación ----------
    def export(self, fmt: str) -> None:
        rep = self._report or self.generate()
        if rep is None:
            return
        export_report(self, rep, lambda: self._svc.company_info(self._actor), fmt)
