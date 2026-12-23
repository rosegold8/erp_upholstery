"""Pestañas de rollos, retales y material reservado, dentro de Inventario."""
from __future__ import annotations

from decimal import Decimal

from PySide6.QtCore import Signal
from PySide6.QtGui import QBrush, QColor
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDoubleSpinBox, QFormLayout, QGroupBox, QLabel, QLineEdit, QMessageBox,
                               QVBoxLayout, QWidget)

from ..core import permissions
from ..core.errors import AppError, ReservedStockError
from ..core.models import User
from ..domain.product import Product
from ..domain.rolls import KIND_LABELS, Cut, Lot, Reservation, cut_lot, metres
from ..services.inventory import InventoryService
from .widgets import buttons, button, cm, dec, fill, note, row_of, spin, table


def run_confirming(parent: QWidget, title: str, action) -> bool:
    """Ejecuta `action(use_reserved)`. Si gasta material reservado, lo pregunta antes de repetirla."""
    try:
        try:
            action(False)
        except ReservedStockError as exc:
            if QMessageBox.question(parent, title, f"{exc}\n\n¿Quiere gastarla igualmente?") != \
                    QMessageBox.StandardButton.Yes:
                return False
            action(True)
    except AppError as exc:
        QMessageBox.warning(parent, title, str(exc))
        return False
    return True


def length_spin(value=0) -> QDoubleSpinBox:
    return spin(value, 3, 99999.999, " m")


class LotFields:
    """Lote, ubicación y ancho, para la entrada de un rollo y para su ficha."""

    def __init__(self, form: QFormLayout, lot: Lot):
        self.supplier_lot, self.location = QLineEdit(lot.supplier_lot), QLineEdit(lot.location)
        for w in (self.supplier_lot, self.location):
            w.setMaxLength(60)
        self.location.setPlaceholderText("Estante 2, altillo…")
        self.width = cm(lot.width_cm)
        form.addRow("&Lote del fabricante:", self.supplier_lot)
        form.addRow("U&bicación:", self.location)
        form.addRow("&Ancho útil:", self.width)

    @classmethod
    def for_product(cls, form: QFormLayout, p: Product) -> "LotFields":
        return cls(form, Lot(width_cm=p.usable_width_cm or Decimal(0)))

    def value(self) -> Lot:
        return Lot(width_cm=dec(self.width), supplier_lot=self.supplier_lot.text(), location=self.location.text())


class CutDialog(QDialog):
    def __init__(self, lot: Lot, orders: list[Reservation], parent=None):
        super().__init__(parent)
        self._lot = lot
        self.setWindowTitle(f"Cortar de {lot.code}")
        self.setMinimumWidth(500)
        self.length = length_spin()
        self.order = QComboBox()
        self.order.addItem("(ninguno)", None)
        for r in orders:
            self.order.addItem(f"{r.order_number}: {metres(r.quantity)} reservados", r.sales_document_id)
        self.reason = QLineEdit()
        self.reason.setMaxLength(180)
        form = QFormLayout()
        form.addRow(QLabel(f"<b>{lot.product_name}</b>: {metres(lot.length_m)} de largo × "
                           f"{lot.width_cm:.0f} cm de ancho"))
        form.addRow("&Metros que corta:", self.length)
        form.addRow("&Para el pedido:", self.order)
        form.addRow("M&otivo:", self.reason)
        self.keep = QGroupBox("Guardar un &retal")
        self.keep.setCheckable(True)
        self.keep.setChecked(False)
        self.rem_width, self.rem_length, self.location = cm(), length_spin(), QLineEdit()
        self.location.setMaxLength(60)
        inner = QFormLayout(self.keep)
        inner.addRow("&Ancho:", self.rem_width)
        inner.addRow("&Largo:", self.rem_length)
        inner.addRow("&Ubicación:", self.location)
        self.waste = length_spin()
        extra = QFormLayout()
        extra.addRow("De lo cortado, m&erma que se tira:", self.waste)
        self.result = note("")
        self.result.setStyleSheet("font-weight:bold; padding:4px;")
        lay = QVBoxLayout(self)
        lay.addLayout(form)
        lay.addWidget(self.keep)
        lay.addLayout(extra)
        lay.addWidget(self.result)
        lay.addWidget(buttons(self, "Cortar", self.accept))
        for w in (self.length, self.rem_width, self.rem_length, self.waste):
            w.valueChanged.connect(self._show)
        self.keep.toggled.connect(self._show)
        self._show()

    def value(self) -> Cut:
        keep = self.keep.isChecked()
        return Cut(dec(self.length), dec(self.rem_width) if keep else Decimal(0),
                   dec(self.rem_length) if keep else Decimal(0), dec(self.waste), self.location.text())

    def _show(self) -> None:
        try:
            r = cut_lot(self._lot, self.value())
        except AppError as exc:
            self.result.setText(str(exc) if self.length.value() else "")
            return
        text = f"Se gastan {metres(r.used)}"
        if r.waste:
            text += f", se tiran {metres(r.waste)}"
        if r.remnant:
            text += f" y el retal cuenta como {metres(r.remnant.quantity)} de tela"
        self.result.setText(text + ".")


class LotDialog(QDialog):
    """Ficha de un rollo o retal."""

    def __init__(self, lot: Lot, parent=None):
        super().__init__(parent)
        self.setWindowTitle(f"Datos de {lot.code}")
        self.setMinimumWidth(400)
        self.kind = QComboBox()
        for k, v in KIND_LABELS.items():
            self.kind.addItem(v, k)
        self.kind.setCurrentIndex(self.kind.findData(lot.kind))
        form = QFormLayout()
        form.addRow("&Tipo:", self.kind)
        self.fields = LotFields(form, lot)
        lay = QVBoxLayout(self)
        lay.addLayout(form)
        lay.addWidget(buttons(self, "Guardar", self.accept))


class LengthDialog(QDialog):
    """Metros y un texto: sirve para dividir un rollo y para recontarlo."""

    def __init__(self, title: str, help_: str, length_label: str, text_label: str, value: Decimal, parent=None):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setMinimumWidth(420)
        self.length, self.text = length_spin(value), QLineEdit()
        self.text.setMaxLength(60)
        form = QFormLayout()
        form.addRow(length_label, self.length)
        form.addRow(text_label, self.text)
        lay = QVBoxLayout(self)
        lay.addWidget(note(help_))
        lay.addLayout(form)
        lay.addWidget(buttons(self, "Aceptar", self.accept))


class RollsTab(QWidget):
    COLS = ("Código", "Tela", "Tipo", "Lote", "Ancho", "Largo", "Cuenta como", "Ubicación", "Entrada")
    changed = Signal()

    def __init__(self, svc: InventoryService, actor: User, parent=None):
        super().__init__(parent)
        self._svc, self._actor = svc, actor
        self._lots: list[Lot] = []
        self.search = QLineEdit()
        self.search.setPlaceholderText("Buscar por tela, lote o ubicación…")
        self.search.setClearButtonEnabled(True)
        self.kind = QComboBox()
        self.kind.addItem("Rollos y retales", None)
        for k in KIND_LABELS:
            self.kind.addItem({"rollo": "Solo rollos", "retal": "Solo retales"}[k], k)
        self.empty = QCheckBox("Ver también los gastados")
        self.search.textChanged.connect(self.refresh)
        self.kind.currentIndexChanged.connect(self.refresh)
        self.empty.toggled.connect(self.refresh)
        can = permissions.can(actor.role, "stock.editar")
        self.table = table(self.COLS)
        self.info = note("")
        lay = QVBoxLayout(self)
        lay.addLayout(row_of(self.search, self.kind, self.empty))
        self.search.setMinimumWidth(320)
        lay.addLayout(row_of(button("Cortar…", self.cut, can), button("Dividir…", self.split, can),
                             button("Recontar…", self.count, can), button("Editar datos…", self.edit, can)))
        lay.addWidget(self.info)
        lay.addWidget(self.table)

    def refresh(self) -> None:
        try:
            self._lots = self._svc.lots(self._actor, self.search.text(), self.kind.currentData(),
                                        self.empty.isChecked())
        except AppError as exc:
            QMessageBox.warning(self, "Rollos y retales", str(exc))
            return
        fill(self.table, [(x.code, x.product_name, KIND_LABELS[x.kind], x.supplier_lot, f"{x.width_cm:.0f} cm",
                           metres(x.length_m), metres(x.quantity), x.location,
                           f"{x.created_at:%d/%m/%Y}" if x.created_at else "") for x in self._lots])
        self.info.setText("" if self._lots else "Para usar los rollos, abra cada tela en «Productos» y marque «Se guarda "
                          "por rollos». Lo que ya tenga pasará a un primer rollo.")
        self.info.setVisible(not self._lots)

    def _selected(self) -> Lot | None:
        r = self.table.currentRow()
        if not 0 <= r < len(self._lots):
            QMessageBox.information(self, "Rollos y retales", "Seleccione un rollo o un retal de la lista.")
            return None
        return self._lots[r]

    def _loop(self, dlg: QDialog, action) -> None:
        """Repite el formulario hasta que se guarda o se cancela."""
        while dlg.exec() == QDialog.DialogCode.Accepted:
            if run_confirming(self, dlg.windowTitle(), action):
                self.changed.emit()
                break

    def cut(self) -> None:
        lot = self._selected()
        if lot:
            orders = [r for r in self._svc.reservations(self._actor, lot.product_id) if not r.on_invoice]
            dlg = CutDialog(lot, orders, self)
            self._loop(dlg, lambda force: self._svc.cut(self._actor, lot.id, dlg.value(), dlg.order.currentData(),
                                                        dlg.reason.text(), force))

    def split(self) -> None:
        lot = self._selected()
        if lot:
            dlg = LengthDialog(f"Dividir {lot.code}", f"Pasa parte de {lot.code}, que tiene {metres(lot.length_m)}, a otro "
                               "rollo. Las existencias de la tela no cambian.", "&Metros del rollo nuevo:",
                               "&Ubicación del nuevo:", Decimal(0), self)
            self._loop(dlg, lambda _: self._svc.split(self._actor, lot.id, dec(dlg.length), dlg.text.text()))

    def count(self) -> None:
        lot = self._selected()
        if lot:
            dlg = LengthDialog(f"Recontar {lot.code}", "Escriba los metros de largo que hay de verdad. Ponga 0 si se ha "
                               "terminado.", "&Metros contados:", "M&otivo *:", lot.length_m, self)
            self._loop(dlg, lambda _: self._svc.count_lot(self._actor, lot.id, dec(dlg.length), dlg.text.text()))

    def edit(self) -> None:
        lot = self._selected()
        if lot:
            dlg = LotDialog(lot, self)

            def save(_) -> None:
                v = dlg.fields.value()
                self._svc.edit_lot(self._actor, lot.id, v.supplier_lot, v.location, v.width_cm, dlg.kind.currentData())
            self._loop(dlg, save)


class ReservationsTab(QWidget):
    COLS = ("Pedido", "Material", "Reservado", "Existencias", "Reservado en total", "Falta comprar", "Sale")
    MISSING = QBrush(QColor("#ffe0e0"))

    def __init__(self, svc: InventoryService, actor: User, parent=None):
        super().__init__(parent)
        self._svc, self._actor = svc, actor
        self.table = table(self.COLS)
        lay = QVBoxLayout(self)
        lay.addWidget(note("Material de los pedidos emitidos y sin facturar. Se libera al facturar o anular el pedido. En "
                           "rojo, lo que no alcanza para todos los pedidos."))
        lay.addWidget(self.table)

    def refresh(self) -> None:
        try:
            rows = self._svc.reservations(self._actor)
        except AppError as exc:
            QMessageBox.warning(self, "Material reservado", str(exc))
            return
        q = lambda v, r: metres(v)[:-1] + r.unit  # noqa: E731
        fill(self.table, [(r.order_number, r.product_name, q(r.quantity, r), q(r.stock, r), q(r.reserved, r),
                           q(r.missing, r) if r.missing else "", "Al facturar" if r.on_invoice else "En el taller")
                          for r in rows])
        for i, r in enumerate(rows):
            for j in range(len(self.COLS) if r.missing else 0):
                self.table.item(i, j).setBackground(self.MISSING)
