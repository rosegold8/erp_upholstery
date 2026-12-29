"""Gestión de usuarios y roles (solo administrador)."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QAction, QKeySequence, QShortcut
from PySide6.QtWidgets import (QComboBox, QDialog, QDialogButtonBox, QFormLayout, QHBoxLayout,
                               QLineEdit, QMessageBox, QPushButton, QTableWidget,
                               QTableWidgetItem, QVBoxLayout, QWidget, QAbstractItemView)

from ..core import permissions
from ..core.errors import AppError
from ..core.models import User
from ..services.auth import AuthService
from .widgets import follow_state, layout_columns, primary


class UserDialog(QDialog):
    """Alta (user=None) o edición de un usuario."""

    def __init__(self, user: User | None = None, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Nuevo usuario" if user is None else "Editar usuario")
        self.username = QLineEdit(user.username if user else "")
        self.username.setEnabled(user is None)
        self.full_name = QLineEdit(user.full_name if user else "")
        self.role = QComboBox()
        for r in permissions.ROLES:
            self.role.addItem(permissions.ROLE_LABELS[r], r)
        if user:
            self.role.setCurrentIndex(self.role.findData(user.role))
        self.password = QLineEdit()
        self.password.setEchoMode(QLineEdit.EchoMode.Password)
        form = QFormLayout()
        form.addRow("&Usuario:", self.username)
        form.addRow("&Nombre completo:", self.full_name)
        form.addRow("&Rol:", self.role)
        if user is None:
            form.addRow("Contraseña &inicial:", self.password)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save |
                                   QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(buttons)


class UsersView(QWidget):
    COLUMNS = ("Usuario", "Nombre", "Rol", "Estado", "Último acceso")

    def __init__(self, auth: AuthService, actor: User, parent=None):
        super().__init__(parent)
        self._auth, self._actor = auth, actor
        self._users: list[User] = []
        self.table = QTableWidget(0, len(self.COLUMNS))
        self.table.setHorizontalHeaderLabels(self.COLUMNS)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        layout_columns(self.table, 1)
        self.table.doubleClicked.connect(self.edit_user)

        def btn(text, slot, shortcut=None):
            b = QPushButton(text)
            b.clicked.connect(slot)
            if shortcut:
                QShortcut(QKeySequence(shortcut), self, activated=slot)
            return b

        row = QHBoxLayout()
        row.addWidget(primary(btn("Nuevo (Ctrl+N)", self.new_user, "Ctrl+N")))
        row.addWidget(btn("Editar (Ctrl+E)", self.edit_user, "Ctrl+E"))
        toggle = btn("Dar de baja (Supr)", self.toggle_active, "Del")
        follow_state(self.table, toggle, lambda: self._users[self.table.currentRow()].active, "Supr")
        row.addWidget(toggle)
        row.addWidget(btn("Restablecer contraseña", self.reset_password))
        row.addStretch()
        layout = QVBoxLayout(self)
        layout.addLayout(row)
        layout.addWidget(self.table)
        self.refresh()

    def refresh(self) -> None:
        try:
            self._users = self._auth.list_users(self._actor)
        except AppError as exc:
            QMessageBox.warning(self, "Usuarios", str(exc))
            return
        self.table.setRowCount(len(self._users))
        for i, u in enumerate(self._users):
            last = u.last_login.strftime("%d/%m/%Y %H:%M") if u.last_login else "—"
            values = (u.username, u.full_name, permissions.ROLE_LABELS[u.role],
                      "Activo" if u.active else "Baja", last)
            for j, v in enumerate(values):
                self.table.setItem(i, j, QTableWidgetItem(v))

    def _selected(self) -> User | None:
        r = self.table.currentRow()
        if r < 0:
            QMessageBox.information(self, "Usuarios", "Seleccione un usuario de la lista.")
            return None
        return self._users[r]

    def _run(self, action) -> None:
        try:
            action()
        except AppError as exc:
            QMessageBox.warning(self, "Usuarios", str(exc))
        self.refresh()

    def new_user(self) -> None:
        dlg = UserDialog(parent=self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self._run(lambda: self._auth.create_user(
                self._actor, dlg.username.text(), dlg.full_name.text(),
                dlg.password.text(), dlg.role.currentData()))

    def edit_user(self) -> None:
        u = self._selected()
        if not u:
            return
        dlg = UserDialog(u, self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self._run(lambda: self._auth.update_user(
                self._actor, u.id, dlg.full_name.text(), dlg.role.currentData()))

    def toggle_active(self) -> None:
        u = self._selected()
        if u:
            self._run(lambda: self._auth.set_user_active(self._actor, u.id, not u.active))

    def reset_password(self) -> None:
        u = self._selected()
        if not u:
            return
        dlg = QDialog(self)
        dlg.setWindowTitle(f"Restablecer contraseña de {u.username}")
        pwd = QLineEdit()
        pwd.setEchoMode(QLineEdit.EchoMode.Password)
        form = QFormLayout()
        form.addRow("Nueva contraseña temporal:", pwd)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok |
                              QDialogButtonBox.StandardButton.Cancel)
        bb.accepted.connect(dlg.accept)
        bb.rejected.connect(dlg.reject)
        lay = QVBoxLayout(dlg)
        lay.addLayout(form)
        lay.addWidget(bb)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self._run(lambda: self._auth.reset_password(self._actor, u.id, pwd.text()))
