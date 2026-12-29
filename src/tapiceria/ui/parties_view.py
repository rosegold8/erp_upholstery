"""Vista genérica de clientes / proveedores: listado, búsqueda, alta, edición y baja lógica."""
from __future__ import annotations

from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QDialog, QDialogButtonBox, QFormLayout, QHBoxLayout,
                               QLineEdit, QMessageBox, QPlainTextEdit, QPushButton, QSpinBox, QTableWidget,
                               QTableWidgetItem, QVBoxLayout, QWidget)

from ..core import permissions
from ..core.models import User
from ..domain.party import Party
from ..services.parties import PartiesService
from .widgets import EmptyTable, attempt, follow_state, guarded, layout_columns, primary, save_loop


class PartyDialog(QDialog):
    def __init__(self, title: str, party: Party | None = None, parent=None):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setMinimumWidth(460)
        p = party or Party()
        self.party_id = p.id
        self.code = QLineEdit(p.code)
        self.code.setReadOnly(True)
        self.code.setPlaceholderText("(se asigna automáticamente)")
        self.name = QLineEdit(p.name)
        self.tax_id = QLineEdit(p.tax_id or "")
        self.email = QLineEdit(p.email or "")
        self.phone = QLineEdit(p.phone or "")
        self.address = QLineEdit(p.address or "")
        self.city = QLineEdit(p.city or "")
        self.postal_code = QLineEdit(p.postal_code or "")
        self.province = QLineEdit(p.province or "")
        self.terms = QSpinBox()
        self.terms.setRange(0, 365)
        self.terms.setSuffix(" días")
        self.terms.setValue(p.payment_terms_days)
        self.notes = QPlainTextEdit(p.notes or "")
        self.notes.setFixedHeight(60)
        form = QFormLayout()
        form.addRow("Código:", self.code)
        form.addRow("&Nombre / razón social *:", self.name)
        form.addRow("NIF/CIF/&NIE:", self.tax_id)
        form.addRow("&Correo electrónico:", self.email)
        form.addRow("&Teléfono:", self.phone)
        form.addRow("&Dirección:", self.address)
        form.addRow("&Población:", self.city)
        form.addRow("C&ódigo postal:", self.postal_code)
        form.addRow("P&rovincia:", self.province)
        form.addRow("&Plazo de pago:", self.terms)
        form.addRow("N&otas:", self.notes)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save |
                                   QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        QShortcut(QKeySequence("Ctrl+S"), self, activated=self.accept)
        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(buttons)

    def value(self) -> Party:
        return Party(
            id=self.party_id, code=self.code.text(), name=self.name.text(),
            tax_id=self.tax_id.text(), email=self.email.text(), phone=self.phone.text(),
            address=self.address.text(), city=self.city.text(),
            postal_code=self.postal_code.text(), province=self.province.text(),
            payment_terms_days=self.terms.value(), notes=self.notes.toPlainText(),
        )


class PartiesView(QWidget):
    COLUMNS = ("Código", "Nombre", "NIF/CIF", "Teléfono", "Correo", "Población", "Estado")

    def __init__(self, service: PartiesService, actor: User, singular: str, plural: str,
                 perm: str, parent=None):
        super().__init__(parent)
        self._svc, self._actor, self._singular = service, actor, singular
        self._parties: list[Party] = []
        can_edit = permissions.can(actor.role, f"{perm}.editar")

        self.search = QLineEdit()
        self.search.setPlaceholderText(f"Buscar {plural} (Ctrl+F)…")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self.refresh)
        self.show_inactive = QCheckBox("Mostrar bajas")
        self.show_inactive.toggled.connect(self.refresh)

        self.table = QTableWidget(0, len(self.COLUMNS))
        self.table.setHorizontalHeaderLabels(self.COLUMNS)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        layout_columns(self.table, 1)
        if can_edit:
            self.table.doubleClicked.connect(self.edit)

        top = QHBoxLayout()
        top.addWidget(self.search, 1)
        top.addWidget(self.show_inactive)
        layout = QVBoxLayout(self)
        layout.addLayout(top)
        if can_edit:
            row = QHBoxLayout()
            for text, slot, key in (
                (f"Nuevo {singular} (Ctrl+N)", self.new, "Ctrl+N"),
                ("Editar (Ctrl+E)", self.edit, "Ctrl+E"),
                ("Dar de baja (Supr)", self.toggle_active, "Del"),
            ):
                b = QPushButton(text)
                b.clicked.connect(slot)
                if key == "Ctrl+N":
                    primary(b)
                elif key == "Del":
                    follow_state(self.table, b, lambda: self._parties[self.table.currentRow()].active, "Supr")
                QShortcut(QKeySequence(key), self, activated=slot)
                row.addWidget(b)
            row.addStretch()
            layout.addLayout(row)
        layout.addWidget(self.table)
        why = ("poder hacerle presupuestos y facturas" if singular == "cliente"
               else "poder hacerle pedidos y anotar sus facturas")
        self.empty = EmptyTable(self.table, f"Aquí saldrán sus {plural}. Cree el primero para {why}.",
                                *((f"Nuevo {singular}", self.new) if can_edit else ()))
        QShortcut(QKeySequence("Ctrl+F"), self, activated=self.search.setFocus)
        QShortcut(QKeySequence("F5"), self, activated=self.refresh)
        self.refresh()

    @guarded(lambda self: self._singular.capitalize())
    def refresh(self) -> None:
        self._parties = self._svc.search(self._actor, self.search.text(),
                                         self.show_inactive.isChecked())
        self.table.setRowCount(len(self._parties))
        for i, p in enumerate(self._parties):
            values = (p.code, p.name, p.tax_id or "", p.phone or "", p.email or "",
                      p.city or "", "Activo" if p.active else "Baja")
            for j, val in enumerate(values):
                self.table.setItem(i, j, QTableWidgetItem(val))
        self.empty.explain(bool(self.search.text()))

    def _selected(self) -> Party | None:
        r = self.table.currentRow()
        if r < 0:
            QMessageBox.information(self, self._singular.capitalize(),
                                    "Seleccione un registro de la lista.")
            return None
        return self._parties[r]

    def _save_dialog(self, dlg: PartyDialog, action) -> None:
        """Reabre el formulario con los datos escritos si la validación falla."""
        save_loop(self, dlg, self._singular.capitalize(), lambda: action(dlg.value()))
        self.refresh()

    def new(self) -> None:
        self._save_dialog(PartyDialog(f"Nuevo {self._singular}", parent=self),
                          lambda p: self._svc.create(self._actor, p))

    def edit(self) -> None:
        p = self._selected()
        if p:
            self._save_dialog(PartyDialog(f"Editar {self._singular}", p, self),
                              lambda d: self._svc.update(self._actor, d))

    def toggle_active(self) -> None:
        p = self._selected()
        if not p:
            return
        verb = "reactivar" if not p.active else "dar de baja"
        if QMessageBox.question(self, self._singular.capitalize(),
                                f"¿Desea {verb} a «{p.name}»?") != QMessageBox.StandardButton.Yes:
            return
        attempt(self, self._singular.capitalize(), lambda: self._svc.set_active(self._actor, p.id, not p.active))
        self.refresh()
