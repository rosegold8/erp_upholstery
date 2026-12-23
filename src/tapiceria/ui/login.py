"""Diálogos de inicio de sesión y cambio de contraseña."""
from __future__ import annotations

from PySide6.QtWidgets import (QDialog, QDialogButtonBox, QFormLayout, QLabel, QLineEdit,
                               QMessageBox, QVBoxLayout)

from ..core.branding import APP_NAME
from ..core.errors import AppError
from ..core.models import User
from ..services.auth import AuthService


class LoginDialog(QDialog):
    def __init__(self, auth: AuthService, parent=None):
        super().__init__(parent)
        self._auth = auth
        self.user: User | None = None
        self.setWindowTitle(f"{APP_NAME} — Iniciar sesión")
        self.setModal(True)
        self.username = QLineEdit()
        self.password = QLineEdit()
        self.password.setEchoMode(QLineEdit.EchoMode.Password)
        self.error = QLabel()
        self.error.setStyleSheet("color: #b00020;")
        self.error.setWordWrap(True)
        form = QFormLayout()
        form.addRow("&Usuario:", self.username)
        form.addRow("&Contraseña:", self.password)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok |
                                   QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText("Entrar")
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("Salir")
        buttons.accepted.connect(self._try_login)
        buttons.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(self.error)
        layout.addWidget(buttons)
        self.setMinimumWidth(340)

    def _try_login(self) -> None:
        try:
            self.user = self._auth.login(self.username.text(), self.password.text())
        except AppError as exc:
            self.error.setText(str(exc))
            self.password.clear()
            self.password.setFocus()
            return
        self.accept()


class ChangePasswordDialog(QDialog):
    def __init__(self, auth: AuthService, user: User, forced: bool = False, parent=None):
        super().__init__(parent)
        self._auth, self._user = auth, user
        self.setWindowTitle("Cambiar contraseña")
        self.setModal(True)
        self.old = QLineEdit()
        self.new = QLineEdit()
        self.again = QLineEdit()
        for w in (self.old, self.new, self.again):
            w.setEchoMode(QLineEdit.EchoMode.Password)
        form = QFormLayout()
        form.addRow("Contraseña &actual:", self.old)
        form.addRow("&Nueva contraseña:", self.new)
        form.addRow("&Repetir nueva:", self.again)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok |
                                   QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self._save)
        buttons.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        if forced:
            layout.addWidget(QLabel("Debe cambiar su contraseña antes de continuar."))
        layout.addLayout(form)
        layout.addWidget(buttons)

    def _save(self) -> None:
        if self.new.text() != self.again.text():
            QMessageBox.warning(self, "Cambiar contraseña", "Las contraseñas nuevas no coinciden.")
            return
        try:
            self._auth.change_own_password(self._user.id, self.old.text(), self.new.text())
        except AppError as exc:
            QMessageBox.warning(self, "Cambiar contraseña", str(exc))
            return
        self.accept()
