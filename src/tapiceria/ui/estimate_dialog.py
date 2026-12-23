"""Cálculo de un trabajo de tapicería, sus materiales, y los tipos de pieza."""
from __future__ import annotations

from dataclasses import replace
from decimal import Decimal

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox,
                               QFormLayout, QGroupBox, QLabel, QLineEdit, QMessageBox, QRadioButton, QSpinBox,
                               QStackedWidget, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)

from ..core import permissions
from ..core.errors import AppError
from ..core.models import User
from ..domain.estimates import (Calc, Component, Estimate, Fabric, FoamKg, FoamSheet, PerPiece, Piece, PieceType,
                                clean_estimate)
from ..domain.sales import DocLine
from ..reports.document_pdf import money, qty
from ..services.estimates import EstimateDefaults, EstimatesService, line_from_estimate
from .widgets import VatCombo, button, note, row_of


def spin(value=0, decimals: int = 2, maximum: float = 9999999.99, suffix: str = " €") -> QDoubleSpinBox:
    s = QDoubleSpinBox()
    s.setDecimals(decimals)
    s.setRange(0, maximum)
    s.setSuffix(suffix)
    s.setValue(float(value or 0))
    return s


def cm(value=0) -> QDoubleSpinBox:
    return spin(value, 1, 9999.9, " cm")


def count(value: int = 1) -> QSpinBox:
    s = QSpinBox()
    s.setRange(1, 999)
    s.setValue(value)
    return s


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


class MaterialDialog(QDialog):
    """Un material del trabajo. `kind`: tela, espuma u otro."""
    TITLES = {"tela": "Tela", "espuma": "Espuma", "otro": "Herraje u otro material"}
    PIECES = ("Pieza", "Ancho", "Alto (largo del rollo)", "Por mueble")

    def __init__(self, kind: str, products, quantity: int, component: Component | None = None, readonly=False,
                 parent=None):
        super().__init__(parent)
        self.setWindowTitle(self.TITLES[kind])
        self.setMinimumWidth(620)
        self.bb: QDialogButtonBox | None = None
        self._kind, self._n, self._products = kind, quantity, {p.id: p for p in products}
        calc = component.calc if component else None
        self.product = QComboBox()
        self.product.addItem("(sin producto del catálogo)", None)
        for p in products:
            self.product.addItem(f"{p.reference} — {p.name}", p.id)
        if component and component.product_id and self.product.findData(component.product_id) < 0:
            self.product.addItem(component.description, component.product_id)      # dado de baja
        self.product.setCurrentIndex(max(0, self.product.findData(component.product_id if component else None)))
        self.description = QLineEdit(component.description if component else "")
        self.description.setMaxLength(200)
        self.cost = spin(component.unit_cost if component else 0)
        self.cost_label = QLabel()
        form = QFormLayout()
        form.addRow("&Producto:", self.product)
        form.addRow("&Descripción *:", self.description)
        self.modes: list[QRadioButton] = []
        self.pages = QStackedWidget()
        {"tela": self._fabric, "espuma": self._foam, "otro": self._other}[kind](calc)
        form.addRow(self.cost_label, self.cost)
        self.result = note("")
        self.result.setStyleSheet("font-weight:bold; padding:4px;")
        lay = QVBoxLayout(self)
        lay.addLayout(form)
        if self.modes:
            lay.addLayout(row_of(*self.modes))
        lay.addWidget(self.pages)
        lay.addWidget(self.result)
        self.bb = buttons(self, "Aceptar", self._accept)
        lay.addWidget(self.bb)
        for i, m in enumerate(self.modes):
            m.toggled.connect(lambda on, i=i: on and self._mode(i))
        self.product.currentIndexChanged.connect(self._on_product)
        for w in self.findChildren(QDoubleSpinBox) + self.findChildren(QSpinBox):
            w.valueChanged.connect(self._show)
        self._mode(self.pages.currentIndex())
        if readonly:
            for w in (self.product, self.description, self.cost, self.pages, *self.modes):
                w.setEnabled(False)
            self.bb.button(QDialogButtonBox.StandardButton.Cancel).setText("Cerrar")
            for b in self.bb.buttons():
                b.setVisible(b is self.bb.button(QDialogButtonBox.StandardButton.Cancel))

    # ---------- formularios ----------
    def _page(self, *rows) -> None:
        w = QWidget()
        form = QFormLayout(w)
        for label, widget in rows:
            form.addRow(label, widget)
        self.pages.addWidget(w)

    def _set_modes(self, *texts: str, current: int) -> None:
        self.modes = [QRadioButton(t) for t in texts]
        self.modes[current].setChecked(True)
        self.pages.setCurrentIndex(current)

    def _fabric(self, calc: Calc | None) -> None:
        f = calc if isinstance(calc, Fabric) else Fabric()
        self.pieces = QTableWidget(0, len(self.PIECES))
        self.pieces.setHorizontalHeaderLabels(self.PIECES)
        self.pieces.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.pieces.setMinimumHeight(170)
        for j, w in enumerate((200, 110, 160, 90)):
            self.pieces.setColumnWidth(j, w)
        self.width_cm, self.repeat = cm(f.usable_width), cm(f.pattern_repeat)
        self.repeat.setSpecialValueText("Lisa, sin dibujo")
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.addWidget(note("Piezas de tela de UN mueble, con los márgenes de costura incluidos."))
        lay.addLayout(row_of(button("Añadir pieza", lambda: self.add_piece()),
                             button("Quitar pieza", self.remove_piece)))
        lay.addWidget(self.pieces)
        form = QFormLayout()
        form.addRow("&Ancho útil de la tela:", self.width_cm)
        form.addRow("&Repetición del dibujo:", self.repeat)
        lay.addLayout(form)
        self.pages.addWidget(w)
        for p in f.pieces or (Piece(Decimal(0), Decimal(0)),):
            self.add_piece(p)
        self.metres = spin(calc.each if isinstance(calc, PerPiece) else 1, 3, 9999, " m")
        self._page(("&Metros por mueble:", self.metres))
        self._set_modes("Calcular con las piezas", "Ya sé los metros", current=int(isinstance(calc, PerPiece)))

    def add_piece(self, p: Piece = Piece(Decimal(0), Decimal(0))) -> None:
        r = self.pieces.rowCount()
        self.pieces.insertRow(r)
        widgets = (QLineEdit(p.name), cm(p.width), cm(p.height), count(p.count))
        for j, w in enumerate(widgets):
            self.pieces.setCellWidget(r, j, w)
        for w in widgets[1:]:
            w.valueChanged.connect(self._show)
        if self.bb:                                          # ya construido: lo añade la persona
            self._show()

    def remove_piece(self) -> None:
        r = self.pieces.currentRow() if self.pieces.currentRow() >= 0 else self.pieces.rowCount() - 1
        self.pieces.removeRow(r)
        self._show()

    def _foam(self, calc: Calc | None) -> None:
        k = calc if isinstance(calc, FoamKg) else FoamKg()
        s = calc if isinstance(calc, FoamSheet) else FoamSheet()
        self.kg = (cm(k.length), cm(k.width), cm(k.thickness), spin(k.density, 1, 999, " kg/m³"), count(k.count))
        self.sheet = (cm(s.length), cm(s.width), cm(s.sheet_length), cm(s.sheet_width), count(s.count))
        self._page(*zip(("&Largo:", "&Ancho:", "&Grosor:", "De&nsidad:", "Piezas por &mueble:"), self.kg))
        self._page(*zip(("&Largo:", "&Ancho:", "Largo de la plancha:", "Ancho de la plancha:", "Piezas por &mueble:"),
                        self.sheet))
        self._set_modes("La pago por kilo", "La pago por plancha", current=int(isinstance(calc, FoamSheet)))

    def _other(self, calc: Calc | None) -> None:
        self.each = spin(calc.each if isinstance(calc, PerPiece) else 1, 3, 99999, "")
        self._page(("Cantidad por &mueble:", self.each))

    # ---------- cálculo a la vista ----------
    def _mode(self, i: int) -> None:
        self.pages.setCurrentIndex(i)
        self.cost_label.setText("Coste por " + {"tela": "metro", "espuma": ("kilo", "plancha")[i], "otro": "unidad"}
                                [self._kind] + " (sin IVA):")
        self._show()

    def _on_product(self) -> None:
        p = self._products.get(self.product.currentData())
        if not p:
            return
        self.description.setText(p.name)
        self.cost.setValue(float(p.cost_price))
        if self._kind == "tela":
            self.width_cm.setValue(float(p.usable_width_cm or 0))
            self.repeat.setValue(float(p.pattern_repeat_cm or 0))

    def _calc(self) -> Calc:
        second = self.pages.currentIndex() == 1
        if self._kind == "otro":
            return PerPiece(dec(self.each))
        if self._kind == "espuma":
            *measures, n = self.sheet if second else self.kg
            values = [dec(m) for m in measures]
            return FoamSheet(*values, n.value()) if second else FoamKg(*values, n.value())
        if second:
            return PerPiece(dec(self.metres))
        cells = [[self.pieces.cellWidget(r, j) for j in range(4)] for r in range(self.pieces.rowCount())]
        return Fabric(tuple(Piece(dec(w), dec(h), n.value(), name.text()) for name, w, h, n in cells),
                      dec(self.width_cm), dec(self.repeat))

    def value(self) -> Component:
        return Component(self.description.text(), dec(self.cost), self._calc(), self.product.currentData())

    def _checked(self, c: Component) -> Component:
        return clean_estimate(Estimate("-", self._n, components=(c,))).components[0]

    def _show(self) -> None:
        try:
            c = self._checked(replace(self.value(), description="-"))
        except AppError as exc:
            self.result.setText(str(exc))
            return
        what = {"tela": "m", "espuma": "kg" if isinstance(c.calc, FoamKg) else "planchas", "otro": "unidades"}
        self.result.setText(f"Para {self._n} {'mueble' if self._n == 1 else 'muebles'}: {qty(c.quantity)} "
                            f"{what[self._kind]}, {money(c.cost)}")

    def _accept(self) -> None:
        try:
            self._checked(self.value())
        except AppError as exc:
            QMessageBox.warning(self, self.windowTitle(), str(exc))
            return
        self.accept()


def material_kind(c: Component, products) -> str:
    """Qué formulario abre un material guardado."""
    if isinstance(c.calc, Fabric):
        return "tela"
    if isinstance(c.calc, (FoamKg, FoamSheet)):
        return "espuma"
    p = next((p for p in products if p.id == c.product_id), None)
    return "tela" if p and p.unit == "m" and p.usable_width_cm else "otro"


class EstimateDialog(QDialog):
    COLS = ("Material", "Cantidad total", "Coste unitario", "Coste")

    def __init__(self, svc: EstimatesService, actor: User, products, estimate: Estimate | None = None,
                 vat_rate: Decimal = Decimal("21"), readonly: bool = False, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Trabajo de tapicería")
        self.resize(780, 640)
        self._products, self._readonly = products, readonly
        e = estimate or Estimate(margin_pct=svc.defaults(actor).margin_pct)
        self.components: list[Component] = list(e.components)
        self._types = {t.id: t for t in svc.piece_types(actor, include_inactive=True)}
        self.type = QComboBox()
        self.type.addItem("(otro)", None)
        for t in self._types.values():
            if t.active or t.id == e.piece_type_id:
                self.type.addItem(t.name, t.id)
        self.type.setCurrentIndex(max(0, self.type.findData(e.piece_type_id)))
        self.type.currentIndexChanged.connect(self._on_type)
        self.description = QLineEdit(e.description)
        self.description.setMaxLength(200)
        self.description.setPlaceholderText("Lo que leerá el cliente: Tapizar silla de comedor en tela…")
        self.quantity = count(e.quantity)
        self.labour, self.margin = spin(e.labour_price), spin(e.margin_pct, 2, 95, " %")
        self.fixed = QCheckBox("Poner yo el &precio:")
        self.price = spin(e.fixed_price if e.fixed_price is not None else e.unit_price)
        self.fixed.setChecked(e.fixed_price is not None)
        self.price.setEnabled(self.fixed.isChecked())
        self.vat = VatCombo(vat_rate)
        form = QFormLayout()
        form.addRow("&Tipo de pieza:", self.type)
        form.addRow("&Descripción *:", self.description)
        form.addRow("&Número de muebles iguales:", self.quantity)
        form.addRow("Mano de &obra por mueble:", self.labour)
        self.table = table(self.COLS)
        box = QGroupBox("Materiales")
        inner = QVBoxLayout(box)
        self.actions = [button("Añadir tela…", lambda: self.add("tela")),
                        button("Añadir espuma…", lambda: self.add("espuma")),
                        button("Añadir herraje u otro…", lambda: self.add("otro")),
                        button("Editar…", self.edit), button("Quitar", self.remove)]
        if readonly:
            self.actions[3].setText("Ver…")
        inner.addLayout(row_of(*self.actions))
        inner.addWidget(self.table)
        self.table.doubleClicked.connect(self.edit)
        bottom = QFormLayout()
        bottom.addRow("&Margen sobre los materiales:", self.margin)
        bottom.addRow(self.fixed, self.price)
        bottom.addRow("&IVA:", self.vat)
        self.summary = QLabel()
        self.summary.setTextFormat(Qt.TextFormat.RichText)
        self.summary.setMinimumHeight(110)
        lay = QVBoxLayout(self)
        lay.addLayout(form)
        lay.addWidget(box, 1)
        lay.addLayout(bottom)
        lay.addWidget(self.summary)
        if readonly:
            for w in (self.type, self.description, self.quantity, self.labour, self.margin, self.fixed, self.price,
                      self.vat, *self.actions[:3], self.actions[4]):
                w.setEnabled(False)
            bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
            bb.rejected.connect(self.reject)
        else:
            bb = buttons(self, "Aceptar", self._accept)
        lay.addWidget(bb)
        self.fixed.toggled.connect(self.price.setEnabled)
        self.fixed.toggled.connect(self._show)
        for w in (self.quantity, self.labour, self.margin, self.price):
            w.valueChanged.connect(self._show)
        self._show()

    def _on_type(self) -> None:
        t = self._types.get(self.type.currentData())
        if t:
            self.labour.setValue(float(t.labour_price))
            if not self.description.text().strip():
                self.description.setText(f"Tapizar {t.name[0].lower()}{t.name[1:]}")

    # ---------- materiales ----------
    def _material(self, kind: str, c: Component | None = None) -> Component | None:
        dlg = MaterialDialog(kind, [p for p in self._products if p.kind == "producto"], self.quantity.value(), c,
                             self._readonly, self)
        return dlg.value() if dlg.exec() == QDialog.DialogCode.Accepted else None

    def add(self, kind: str) -> None:
        c = self._material(kind)
        if c:
            self.components.append(c)
            self._show()

    def edit(self) -> None:
        r = self.table.currentRow()
        if r < 0:
            QMessageBox.information(self, "Materiales", "Seleccione un material de la lista.")
            return
        c = self._material(material_kind(self.components[r], self._products), self.components[r])
        if c and not self._readonly:
            self.components[r] = c
            self._show()

    def remove(self) -> None:
        r = self.table.currentRow()
        if r >= 0:
            del self.components[r]
            self._show()

    # ---------- resultado ----------
    def estimate(self) -> Estimate:
        return Estimate(self.description.text(), self.quantity.value(), dec(self.labour), dec(self.margin),
                        tuple(self.components), dec(self.price) if self.fixed.isChecked() else None,
                        self.type.currentData())

    def value(self) -> DocLine:
        return line_from_estimate(self.estimate(), self.vat.currentData())

    def _show(self) -> None:
        try:
            e = clean_estimate(replace(self.estimate(), description="-"))
        except AppError as exc:
            self.summary.setText(str(exc))
            return
        fill(self.table, [(c.description, qty(c.quantity), money(c.unit_cost), money(c.cost)) for c in e.components])
        if not self.fixed.isChecked():
            self.price.blockSignals(True)
            self.price.setValue(float(e.unit_price))
            self.price.blockSignals(False)
        pct = lambda v: "" if v is None else qty(v) + " %"  # noqa: E731
        if e.margin < 0:
            margin = f"<b style='color:#b00020'>Con este precio pierde {money(-e.margin)}</b>"
        else:
            margin = f"Margen: <b>{money(e.margin)}</b>"
            if e.materials_cost and e.real_margin_pct is not None:
                margin += (f", el {pct(e.real_margin_pct)} del precio de los materiales "
                           f"(equivale a recargar su coste un {pct(e.markup_pct)})")
        self.summary.setText(
            f"Coste de los materiales: <b>{money(e.materials_cost)}</b><br>Mano de obra: "
            f"<b>{money(e.labour_total)}</b><br>{margin}<br><span style='font-size:14px'>Precio: "
            f"<b>{money(e.unit_price)}</b> por mueble, <b>{money(e.total)}</b> en total, sin IVA</span><br>"
            "<i>El cliente solo ve la descripción y el precio.</i>")

    def _accept(self) -> None:
        try:
            self.value()
        except AppError as exc:
            QMessageBox.warning(self, "Trabajo de tapicería", str(exc))
            return
        self.accept()


class PieceTypesDialog(QDialog):
    """Tipos de pieza con su mano de obra, y lo que se propone en cada presupuesto."""

    def __init__(self, svc: EstimatesService, actor: User, parent=None):
        super().__init__(parent)
        self._svc, self._actor = svc, actor
        self._types: list[PieceType] = []
        self.setWindowTitle("Tipos de pieza y mano de obra")
        self.resize(560, 520)
        can = permissions.can(actor.role, "empresa.editar")
        self.table = table(("Tipo de pieza", "Mano de obra", "Activo"))
        self.table.itemSelectionChanged.connect(self._load)
        self.name, self.labour = QLineEdit(), spin()
        self.name.setMaxLength(80)
        self.name.setPlaceholderText("Silla de comedor, sofá de tres plazas…")
        form = QFormLayout()
        form.addRow("&Nombre:", self.name)
        form.addRow("&Mano de obra (sin IVA):", self.labour)
        d = svc.defaults(actor)
        self.margin, self.days = spin(d.margin_pct, 2, 95, " %"), count(d.followup_days)
        extra = QFormLayout()
        extra.addRow("Mar&gen propuesto sobre los materiales:", self.margin)
        extra.addRow("&Días para avisar de un presupuesto sin respuesta:", self.days)
        lay = QVBoxLayout(self)
        lay.addWidget(self.table)
        lay.addLayout(form)
        lay.addLayout(row_of(button("Añadir", self.add, can), button("Guardar cambios", self.save, can),
                             button("Baja / reactivar", self.toggle, can)))
        lay.addWidget(note("Cambiar un precio no altera los presupuestos ya hechos."))
        lay.addLayout(extra)
        lay.addLayout(row_of(button("Guardar propuesta", self.save_defaults, can)))
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        bb.rejected.connect(self.accept)
        lay.addWidget(bb)
        self.refresh()

    def refresh(self) -> None:
        self._types = self._svc.piece_types(self._actor, include_inactive=True)
        fill(self.table, [(t.name, money(t.labour_price), "Sí" if t.active else "No") for t in self._types])

    def _selected(self) -> PieceType | None:
        r = self.table.currentRow()
        return self._types[r] if 0 <= r < len(self._types) else None

    def _load(self) -> None:
        t = self._selected()
        if t:
            self.name.setText(t.name)
            self.labour.setValue(float(t.labour_price))

    def _run(self, action) -> None:
        try:
            action()
        except AppError as exc:
            QMessageBox.warning(self, self.windowTitle(), str(exc))
            return
        self.refresh()

    def add(self) -> None:
        self._run(lambda: self._svc.save_piece_type(self._actor, PieceType(self.name.text(), dec(self.labour))))

    def _change(self, **values) -> None:
        t = self._selected()
        if t is None:
            QMessageBox.information(self, self.windowTitle(), "Seleccione un tipo de pieza de la lista.")
            return
        self._run(lambda: self._svc.save_piece_type(self._actor, replace(t, **values)))

    def save(self) -> None:
        self._change(name=self.name.text(), labour_price=dec(self.labour))

    def toggle(self) -> None:
        t = self._selected()
        self._change(active=not t.active if t else True)

    def save_defaults(self) -> None:
        self._run(lambda: self._svc.set_defaults(self._actor, EstimateDefaults(dec(self.margin), self.days.value())))
