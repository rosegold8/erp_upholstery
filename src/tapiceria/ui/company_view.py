"""Datos fiscales de la empresa y logotipo."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QKeySequence, QPixmap, QShortcut
from PySide6.QtWidgets import (QFileDialog, QFormLayout, QHBoxLayout, QLabel, QLineEdit,
                               QMessageBox, QPushButton, QVBoxLayout, QWidget)

from ..core.errors import AppError
from ..core.models import User
from ..domain.company import FIELDS, Company
from ..services.company import CompanyService
from .widgets import primary

_LABELS = {"name": "&Nombre fiscal *:", "tax_id": "N&IF *:", "address": "&Dirección *:",
           "postal_code": "&Código postal *:", "city": "&Población *:", "province": "P&rovincia:",
           "phone": "&Teléfono:", "email": "Corr&eo electrónico:",
           "website": "Página &web:", "iban": "I&BAN:", "payment_terms": "Condicione&s de pago:"}


class CompanyView(QWidget):
    def __init__(self, service: CompanyService, actor: User, parent=None):
        super().__init__(parent)
        self._svc, self._actor = service, actor
        self._logo: bytes | None = None
        intro = QLabel("Estos datos aparecen en sus presupuestos, pedidos y facturas. "
                       "Los marcados con * son obligatorios en una factura.")
        intro.setWordWrap(True)
        form = QFormLayout()
        self.inputs = {f: QLineEdit() for f in FIELDS}
        for f, w in self.inputs.items():
            w.setMaximumWidth(460)
            form.addRow(_LABELS[f], w)
        self.inputs["iban"].setPlaceholderText("Cuenta donde le pagan sus clientes")
        self.inputs["payment_terms"].setPlaceholderText("Por ejemplo: 60 % de adelanto y el resto a la entrega")
        self.preview = QLabel()
        self.preview.setFixedSize(260, 110)
        self.preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.preview.setStyleSheet("border: 1px solid palette(mid);")
        pick = QPushButton("Elegir &logotipo…")
        pick.clicked.connect(self.pick_logo)
        remove = QPushButton("&Quitar logotipo")
        remove.clicked.connect(lambda: self._show_logo(None))
        side = QVBoxLayout()
        side.addWidget(pick)
        side.addWidget(remove)
        side.addStretch()
        row = QHBoxLayout()
        row.addWidget(self.preview)
        row.addLayout(side)
        row.addStretch()
        form.addRow("Logotipo:", row)
        save = primary(QPushButton("Guardar (Ctrl+S)"))
        save.clicked.connect(self.save)
        QShortcut(QKeySequence("Ctrl+S"), self, activated=self.save)
        lay = QVBoxLayout(self)
        lay.addWidget(intro)
        lay.addLayout(form)
        lay.addWidget(save, alignment=Qt.AlignmentFlag.AlignLeft)
        lay.addStretch()
        self.load()

    def load(self) -> None:
        try:
            company = self._svc.get(self._actor)
        except AppError as exc:
            QMessageBox.warning(self, "Datos de la empresa", str(exc))
            return
        self._show(company)

    def _show(self, company: Company) -> None:
        for f, w in self.inputs.items():
            w.setText(getattr(company, f))
            w.setCursorPosition(0)
        self._show_logo(company.logo)

    def _show_logo(self, data: bytes | None) -> bool:
        pix = QPixmap()
        if data is not None and not pix.loadFromData(data):
            QMessageBox.warning(self, "Datos de la empresa", "No se puede abrir esa imagen.")
            return False
        self._logo = data
        if data is None:
            self.preview.setPixmap(QPixmap())
            self.preview.setText("Sin logotipo")
        else:
            self.preview.setPixmap(pix.scaled(self.preview.size(),
                                              Qt.AspectRatioMode.KeepAspectRatio,
                                              Qt.TransformationMode.SmoothTransformation))
        return True

    def pick_logo(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Elegir logotipo", "",
                                              "Imágenes (*.png *.jpg *.jpeg)")
        if not path:
            return
        try:
            self._show_logo(Path(path).read_bytes())
        except OSError as exc:
            QMessageBox.warning(self, "Datos de la empresa", f"No se puede leer el archivo:\n{exc}")

    def save(self) -> None:
        data = Company(**{f: w.text() for f, w in self.inputs.items()}, logo=self._logo)
        try:
            self._show(self._svc.save(self._actor, data))
        except AppError as exc:
            QMessageBox.warning(self, "Datos de la empresa", str(exc))
            return
        QMessageBox.information(self, "Datos de la empresa", "Datos guardados.")
