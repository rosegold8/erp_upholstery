"""Muebles de los clientes: lista, ficha con trabajos anteriores y fotos."""
from __future__ import annotations

import tempfile
from dataclasses import replace
from pathlib import Path

from PySide6.QtCore import QSize, Qt, QUrl
from PySide6.QtGui import QDesktopServices, QIcon, QKeySequence, QPixmap, QShortcut
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QGroupBox,
                               QHBoxLayout, QLineEdit, QListWidget, QListWidgetItem, QMessageBox, QPlainTextEdit,
                               QVBoxLayout, QWidget)

from ..core import permissions
from ..core.errors import AppError
from ..core.models import User
from ..domain.attachments import Attachment
from ..domain.furniture import STAGES, Furniture
from ..domain.sales import LABELS, STATUS_LABELS
from ..reports.document_pdf import money
from ..services.furniture import FurnitureService
from .widgets import button, buttons, fill, follow_state, layout_columns, note, primary, row_of, table

TITLE = "Muebles"


class NewFurnitureDialog(QDialog):
    """Alta rápida: cliente y descripción. Las fotos se añaden después, en la ficha."""

    def __init__(self, customers, customer_id: int | None = None, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Nuevo mueble")
        self.setMinimumWidth(460)
        self.customer = QComboBox()
        for c in customers:
            self.customer.addItem(c.name, c.id)
        if customer_id:
            self.customer.setCurrentIndex(max(0, self.customer.findData(customer_id)))
            self.customer.setEnabled(False)
        self.name = QLineEdit()
        self.name.setMaxLength(150)
        self.name.setPlaceholderText("Butaca orejera azul, 6 sillas de comedor…")
        form = QFormLayout()
        form.addRow("&Cliente:", self.customer)
        form.addRow("&Mueble *:", self.name)
        lay = QVBoxLayout(self)
        lay.addLayout(form)
        lay.addWidget(buttons(self, "Crear", self.accept))

    def value(self) -> Furniture:
        return Furniture(self.customer.currentData() or 0, self.name.text())


def create_furniture(parent, svc: FurnitureService, actor: User, customers, customer_id: int | None = None) -> int | None:
    """Pide los datos hasta que se guardan o se cancela. Devuelve el mueble nuevo."""
    dlg = NewFurnitureDialog(customers, customer_id, parent)
    while dlg.exec() == QDialog.DialogCode.Accepted:
        try:
            return svc.save(actor, dlg.value())
        except AppError as exc:
            QMessageBox.warning(parent, TITLE, str(exc))
    return None


class FurnitureDialog(QDialog):
    """Ficha. Las fotos se guardan al momento; el resto, con «Guardar»."""

    def __init__(self, svc: FurnitureService, actor: User, item: Furniture, jobs, parent=None):
        super().__init__(parent)
        self._svc, self._actor, self._item = svc, actor, item
        self._photos: dict[int, Attachment] = {}
        can = permissions.can(actor.role, "trabajos.editar")
        self.setWindowTitle(f"{item.code}. {item.name}")
        self.resize(860, 680)
        self.name, self.notes = QLineEdit(item.name), QPlainTextEdit(item.notes)
        self.name.setMaxLength(150)
        self.notes.setPlaceholderText("Estado de la madera, medidas, preferencias del cliente…")
        self.notes.setFixedHeight(60)
        form = QFormLayout()
        form.addRow("Cliente:", note(item.customer_name))
        form.addRow("&Mueble *:", self.name)
        form.addRow("&Notas:", self.notes)
        lay = QVBoxLayout(self)
        lay.addLayout(form)
        self.lists: dict[str, QListWidget] = {}
        pictures = QHBoxLayout()
        for stage, label in STAGES.items():
            box, view = QGroupBox(f"Fotos de {label.lower()}"), QListWidget()
            view.setViewMode(QListWidget.ViewMode.IconMode)
            view.setIconSize(QSize(150, 150))
            view.setResizeMode(QListWidget.ResizeMode.Adjust)
            view.setMovement(QListWidget.Movement.Static)
            view.itemDoubleClicked.connect(self.open_photo)
            inner = QVBoxLayout(box)
            inner.addLayout(row_of(button("Añadir fotos…", lambda _=False, s=stage: self.add_photos(s), can),
                                   button("Quitar", lambda _=False, s=stage: self.remove_photo(s), can)))
            inner.addWidget(view)
            self.lists[stage] = view
            pictures.addWidget(box)
        lay.addLayout(pictures, 2)
        box = QGroupBox("Trabajos")
        inner = QVBoxLayout(box)
        self.jobs = table(("Fecha", "Documento", "Trabajo", "Importe sin IVA", "Estado"))
        fill(self.jobs, [(f"{j.when:%d/%m/%Y}", f"{LABELS[j.doc_type]} {j.number or '(borrador)'}", j.description,
                          money(-j.amount if j.doc_type == "rectificativa" else j.amount), STATUS_LABELS[j.status])
                         for j in jobs])
        inner.addWidget(note("Para que un trabajo salga aquí, elija este mueble en la línea del presupuesto, el pedido o la "
                             "factura.") if not jobs else self.jobs)
        lay.addWidget(box, 1)
        if can:
            lay.addWidget(buttons(self, "Guardar", self.accept))
            QShortcut(QKeySequence("Ctrl+S"), self, activated=self.accept)
        else:
            self.name.setReadOnly(True)
            self.notes.setReadOnly(True)
            bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
            bb.rejected.connect(self.reject)
            lay.addWidget(bb)
        self.load_photos()

    def value(self) -> Furniture:
        return replace(self._item, name=self.name.text(), notes=self.notes.toPlainText())

    # ---------- fotos ----------
    def _warn(self, text) -> None:
        QMessageBox.warning(self, "Fotos", str(text))

    def load_photos(self) -> None:
        try:
            photos = self._svc.photos(self._actor, self._item.id)
        except AppError as exc:
            self._warn(exc)
            return
        self._photos = {a.id: a for a in photos}
        for view in self.lists.values():
            view.clear()
        for a in photos:
            pix = QPixmap()
            pix.loadFromData(a.data)
            item = QListWidgetItem(QIcon(pix.scaled(150, 150, Qt.AspectRatioMode.KeepAspectRatio,
                                                    Qt.TransformationMode.SmoothTransformation)),
                                   f"{a.created_at:%d/%m/%Y}")
            item.setData(Qt.ItemDataRole.UserRole, a.id)
            item.setToolTip(a.filename)
            self.lists[a.label].addItem(item)

    def add_photos(self, stage: str) -> None:
        paths, _ = QFileDialog.getOpenFileNames(self, "Añadir fotos", "", "Fotos (*.jpg *.jpeg *.png)")
        problems = []
        for p in paths:
            try:
                self._svc.add_photo(self._actor, self._item.id, stage, Path(p).name, Path(p).read_bytes())
            except (AppError, OSError) as exc:
                problems.append(f"{Path(p).name}: {exc}")
        if problems:
            self._warn("No se han guardado estas fotos:\n" + "\n".join(problems))
        self.load_photos()

    def remove_photo(self, stage: str) -> None:
        item = self.lists[stage].currentItem()
        if item is None:
            self._warn("Seleccione una foto.")
            return
        if QMessageBox.question(self, "Fotos", "¿Eliminar esta foto? No se podrá recuperar.") != \
                QMessageBox.StandardButton.Yes:
            return
        try:
            self._svc.delete_photo(self._actor, item.data(Qt.ItemDataRole.UserRole))
        except AppError as exc:
            self._warn(exc)
        self.load_photos()

    def open_photo(self, item: QListWidgetItem) -> None:
        a = self._photos[item.data(Qt.ItemDataRole.UserRole)]
        try:
            path = Path(tempfile.mkdtemp(prefix="tapiceria_")) / a.filename
            path.write_bytes(a.data)
        except OSError as exc:
            self._warn(exc)
            return
        if not QDesktopServices.openUrl(QUrl.fromLocalFile(str(path))):
            self._warn(f"No hay ningún programa para abrirla. Se ha guardado en:\n{path}")


class FurnitureView(QWidget):
    COLS = ("Código", "Cliente", "Mueble", "Último trabajo", "Fotos", "Estado")

    def __init__(self, svc: FurnitureService, customers, actor: User, parent=None):
        """`customers`: función que devuelve los clientes en activo."""
        super().__init__(parent)
        self._svc, self._customers, self._actor = svc, customers, actor
        self._items: list[Furniture] = []
        can = permissions.can(actor.role, "trabajos.editar")
        self.search = QLineEdit()
        self.search.setPlaceholderText("Buscar por mueble, cliente o notas (Ctrl+F)…")
        self.search.setClearButtonEnabled(True)
        self.search.setMinimumWidth(380)
        self.inactive = QCheckBox("Mostrar bajas")
        self.search.textChanged.connect(self.refresh)
        self.inactive.toggled.connect(self.refresh)
        self.table = table(self.COLS)
        layout_columns(self.table, 2, (4,))
        self.table.doubleClicked.connect(self.open)
        toggle = button("Dar de baja", self.toggle, can)
        follow_state(self.table, toggle, lambda: self._items[self.table.currentRow()].active)
        lay = QVBoxLayout(self)
        lay.addLayout(row_of(self.search, self.inactive))
        lay.addLayout(row_of(primary(button("Nuevo mueble (Ctrl+N)", self.new, can)), button("Abrir ficha (Ctrl+E)", self.open),
                             toggle))
        lay.addWidget(self.table)
        for key, slot in (("Ctrl+F", self.search.setFocus), ("F5", self.refresh), ("Ctrl+E", self.open)):
            QShortcut(QKeySequence(key), self, activated=slot)
        if can:
            QShortcut(QKeySequence("Ctrl+N"), self, activated=self.new)
        self.refresh()

    def refresh(self) -> None:
        try:
            self._items = self._svc.search(self._actor, self.search.text(), None, self.inactive.isChecked())
        except AppError as exc:
            QMessageBox.warning(self, TITLE, str(exc))
            return
        fill(self.table, [(f.code, f.customer_name, f.name, f"{f.last_job:%d/%m/%Y}" if f.last_job else "",
                           str(f.photos or ""), "Activo" if f.active else "Baja") for f in self._items])

    def _selected(self) -> Furniture | None:
        r = self.table.currentRow()
        if not 0 <= r < len(self._items):
            QMessageBox.information(self, TITLE, "Seleccione un mueble de la lista.")
            return None
        return self._items[r]

    def new(self) -> None:
        try:
            customers = self._customers()
        except AppError as exc:
            QMessageBox.warning(self, TITLE, str(exc))
            return
        new_id = create_furniture(self, self._svc, self._actor, customers)
        self.refresh()
        if new_id:
            self.show_item(new_id)

    def open(self) -> None:
        f = self._selected()
        if f:
            self.show_item(f.id)

    def show_item(self, item_id: int) -> None:
        try:
            dlg = FurnitureDialog(self._svc, self._actor, *self._svc.get(self._actor, item_id), self)
        except AppError as exc:
            QMessageBox.warning(self, TITLE, str(exc))
            return
        while dlg.exec() == QDialog.DialogCode.Accepted:
            try:
                self._svc.save(self._actor, dlg.value())
            except AppError as exc:
                QMessageBox.warning(self, TITLE, str(exc))
                continue
            break
        self.refresh()

    def toggle(self) -> None:
        f = self._selected()
        if not f:
            return
        try:
            self._svc.set_active(self._actor, f.id, not f.active)
        except AppError as exc:
            QMessageBox.warning(self, TITLE, str(exc))
        self.refresh()
