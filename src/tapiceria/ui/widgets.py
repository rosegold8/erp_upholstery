"""Controles compartidos por varios formularios."""
from __future__ import annotations

from datetime import date
from decimal import Decimal
from functools import wraps
from typing import Callable

from PySide6.QtCore import QDate, QEvent, QSize, Qt
from PySide6.QtGui import QKeyEvent, QKeySequence, QPainter, QShortcut
from PySide6.QtWidgets import (QAbstractButton, QAbstractItemView, QComboBox, QCompleter, QDateEdit, QDialog, QDialogButtonBox, QDoubleSpinBox,
                               QFileDialog, QFrame, QHBoxLayout, QLabel, QMenu, QMessageBox, QPushButton,
                               QSizePolicy, QStyle, QStyledItemDelegate, QStyleOptionViewItem, QTableWidget,
                               QTableWidgetItem, QToolButton, QVBoxLayout, QWidget)

from ..core.errors import AppError
from ..domain.product import VAT_RATES
from ..domain.reports import Report, format_cell
from ..reports.excel_report import build_report_xlsx
from ..reports.pdf_report import build_report_pdf
from . import theme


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


class NumberEdit(QDoubleSpinBox):
    """Campo de importe o cantidad. El punto y la coma valen igual para escribir los decimales: con el teclado
    numérico, «12.50» se leía como 1250. La rueda del ratón no cambia el valor al desplazarse por el formulario."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAlignment(Qt.AlignmentFlag.AlignRight)
        self.setButtonSymbols(self.ButtonSymbols.NoButtons)
        self.setGroupSeparatorShown(True)
        self.setMinimumWidth(130)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)

    def keyPressEvent(self, event) -> None:
        if event.text() in (".", ","):
            event = QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Comma, Qt.KeyboardModifier.NoModifier,
                              self.locale().decimalPoint())
        super().keyPressEvent(event)

    def focusInEvent(self, event) -> None:
        super().focusInEvent(event)
        if event.reason() != Qt.FocusReason.MouseFocusReason:
            self.selectAll()                      # también al abrirse el formulario: lo que se escribe lo sustituye

    def wheelEvent(self, event) -> None:
        event.ignore()


class SearchCombo(QComboBox):
    """Desplegable en el que se escribe para buscar, por cualquier parte del texto. Sin una elección clara no hay
    nada elegido: nunca se queda, sin avisar, lo que estaba antes."""

    def __init__(self, hint: str, parent=None):
        super().__init__(parent)
        self.setEditable(True)
        self.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.completer().setFilterMode(Qt.MatchFlag.MatchContains)
        self.completer().setCompletionMode(QCompleter.CompletionMode.PopupCompletion)
        self.lineEdit().setPlaceholderText(hint)
        self.lineEdit().editingFinished.connect(self.settle)
        self.editTextChanged.connect(self._exact)

    def _match(self) -> int:
        text = self.currentText().strip().lower()
        if text == self.itemText(self.currentIndex()).strip().lower():
            return self.currentIndex()
        found = [i for i in range(self.count()) if text and text in self.itemText(i).lower()]
        exact = [i for i in found if self.itemText(i).strip().lower() == text]
        return exact[0] if len(exact) == 1 else found[0] if len(found) == 1 else -1

    def _exact(self, text: str) -> None:
        i = self._match()
        if i != self.currentIndex() and i >= 0 and self.itemText(i) == text:
            self.setCurrentIndex(i)

    def settle(self) -> None:
        """Da por elegido lo que coincide con lo escrito, o nada."""
        self.setCurrentIndex(self._match())

    def currentData(self, role=Qt.ItemDataRole.UserRole):
        i = self._match()
        return self.itemData(i, role) if i >= 0 else None

    def focusInEvent(self, event) -> None:
        super().focusInEvent(event)
        if event.reason() != Qt.FocusReason.MouseFocusReason:
            self.lineEdit().selectAll()


def party_labels(parties) -> list[str]:
    """Nombre y NIF de cada uno. Dos con el mismo texto llevan además su código, para no confundirlos."""
    texts = [p.name + (f"  ({p.tax_id})" if p.tax_id else "") for p in parties]
    return [f"{t}  [{p.code or p.id}]" if texts.count(t) > 1 else t for t, p in zip(texts, parties)]


class FormDialog(QDialog):
    """Formulario largo: Intro pasa al campo siguiente en vez de guardar a medias. Se guarda con Ctrl+S."""

    def keyPressEvent(self, event) -> None:
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and not isinstance(self.focusWidget(), QAbstractButton):
            self.focusNextChild()
            return
        super().keyPressEvent(event)


class Group(QFrame):
    """Campos que van juntos, con su título. Lo que se añade va a `box`."""

    def __init__(self, title: str, *layouts):
        super().__init__()
        self.setProperty("role", "group")
        self.box = QVBoxLayout(self)
        self.box.setContentsMargins(14, 8, 14, 12)
        self.box.setSpacing(6)
        head = QLabel(title)
        font = theme.title_font()
        font.setPointSize(11)
        head.setFont(font)
        self.box.addWidget(head)
        for lay in layouts:
            self.box.addLayout(lay)
        if layouts:
            self.box.addStretch()                 # junto a otro más alto, los campos se quedan arriba


class TotalBox(QFrame):
    """Pie de un documento: los importes que lo forman y, destacado a la derecha, el total."""

    def __init__(self):
        super().__init__()
        self.setProperty("role", "total")
        self._parts, self._text = QHBoxLayout(), ""
        self._parts.setSpacing(26)
        self.label, self.amount = QLabel(), QLabel()
        font = theme.title_font()
        font.setPointSize(18)
        self.amount.setFont(font)
        self.note = note("")
        row = QHBoxLayout()
        row.addLayout(self._parts)
        row.addStretch()
        row.addWidget(self.label, alignment=Qt.AlignmentFlag.AlignVCenter)
        row.addSpacing(8)
        row.addWidget(self.amount, alignment=Qt.AlignmentFlag.AlignVCenter)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 8, 16, 8)
        lay.setSpacing(4)
        lay.addLayout(row)
        lay.addWidget(self.note)
        self.show_total([], "", "")

    def show_total(self, parts: list[tuple[str, str]], label: str, amount: str, text: str = "") -> None:
        """`parts`: (nombre, importe) de cada sumando. `text`: una aclaración debajo."""
        while self._parts.count():
            w = self._parts.takeAt(0).widget()
            w.hide()
            w.deleteLater()
        for name, value in parts:
            part = QLabel(f"{name}<br><b>{value}</b>")
            part.setAlignment(Qt.AlignmentFlag.AlignRight)
            self._parts.addWidget(part)
        self.label.setText(label)
        self.amount.setText(amount)
        self.note.setText(text)
        self.note.setVisible(bool(text))
        self._text = "   ".join([*(f"{n} {v}" for n, v in parts), f"{label} {amount}", text]).strip()

    def text(self) -> str:
        return self._text


def date_edit(value: date | None = None) -> QDateEdit:
    d = QDateEdit(QDate(value) if value else QDate.currentDate())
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


def primary(b):
    """Marca la acción principal de una pantalla: una por barra, aparte de la del paso siguiente."""
    b.setProperty("primary", True)
    return b


def follow_state(view, b: QPushButton, is_active: Callable[[], bool], key: str = "") -> None:
    """El botón `b` dice «Dar de baja» o «Reactivar» según la fila elegida en `view`."""
    def update(*_) -> None:
        inactive = 0 <= view.currentRow() < view.model().rowCount() and not is_active()
        b.setText(("Reactivar" if inactive else "Dar de baja") + (f" ({key})" if key else ""))

    view.itemSelectionChanged.connect(update)
    view.model().rowsInserted.connect(update)       # una lista que se vacía y se rellena pierde la fila elegida
    view.model().dataChanged.connect(lambda first, *_: first.row() == view.currentRow() and update())
    update()


def more_button(groups: list[list[tuple]]) -> QToolButton:
    """Botón con las acciones menos frecuentes. Cada grupo de (texto, función) va separado por una línea. Las que
    dependen del documento llevan además su nombre, y las activa `allow_actions`."""
    b = QToolButton()
    b.setText("Más acciones ▾")
    b.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
    menu = QMenu(b)
    for i, group in enumerate(groups):
        if i:
            menu.addSeparator()
        for text, slot, *name in group:
            act = menu.addAction(text)
            act.setData(name[0] if name else None)
            act.triggered.connect(lambda _=False, s=slot: s())
    b.setMenu(menu)
    return b


def allow_actions(more: QToolButton, allowed) -> None:
    for act in more.menu().actions():
        if act.data():
            act.setEnabled(act.data() in allowed)


class NextStep(QFrame):
    """Franja con el documento elegido, su situación y la acción con la que sigue."""

    def __init__(self, hint: str):
        super().__init__()
        self.setObjectName("nextStep")
        self.setFixedHeight(56)               # siempre igual: la tabla no salta al cambiar de fila
        self._hint, self._slot = hint, None
        self.title, self.text = QLabel(), QLabel()
        font = theme.title_font()
        font.setPointSize(12)
        self.title.setFont(font)
        for w in (self.title, self.text):     # un nombre muy largo no ensancha la ventana
            w.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.button = primary(button("", lambda: self._slot()))
        texts = QVBoxLayout()
        texts.setSpacing(0)
        texts.addWidget(self.title)
        texts.addWidget(self.text)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(16, 6, 12, 6)
        lay.addLayout(texts, 1)
        lay.addWidget(self.button)
        self.show_step()

    def show_step(self, title: str = "", text: str = "", action: str = "", slot: Callable | None = None) -> None:
        self.title.setText(title)
        self.title.setVisible(bool(title))
        self.text.setText(text or self._hint)
        self.text.setToolTip(text)
        self._slot = slot
        self.button.setText(action)
        self.button.setVisible(bool(action))


class Notice(QFrame):
    """Aviso con el botón que lo resuelve. `kind`: «notice» o, si es grave, «alert»."""

    def __init__(self, text: str, kind: str = "notice", action: str = "", slot: Callable | None = None):
        super().__init__()
        self.setProperty("role", kind)
        self.text = note(text)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(12, 6, 8, 6)
        lay.addWidget(self.text, 1)
        self.button = button(action, slot) if action else None
        if self.button:
            lay.addWidget(self.button)


class EmptyState(QWidget):
    """Qué hacer cuando una lista no tiene nada que enseñar."""

    def __init__(self, text: str, action: str = "", slot: Callable | None = None):
        super().__init__()
        self._text = text
        self.label = note(text)
        self.label.setProperty("role", "empty")
        self.label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.button = button(action, slot) if action else None
        lay = QVBoxLayout(self)
        lay.setSpacing(10)
        lay.addStretch()
        lay.addWidget(self.label)
        if self.button:
            lay.addWidget(self.button, alignment=Qt.AlignmentFlag.AlignHCenter)
        lay.addStretch()

    def explain(self, filtered: bool = False, text: str = "") -> None:
        """`filtered`: hay una búsqueda o un filtro puesto. `text`: en lugar del habitual, y sin botón."""
        self.label.setText(text or ("Nada coincide con lo que busca. Cambie el texto o los filtros." if filtered
                                    else self._text))
        if self.button:
            self.button.setHidden(bool(text) or filtered)


class EmptyTable(EmptyState):
    """El mismo texto, dentro de una tabla y solo mientras está vacía."""

    def __init__(self, t: QTableWidget, text: str, action: str = "", slot: Callable | None = None):
        super().__init__(text, action, slot)
        self._table = t
        lay = QVBoxLayout(t.viewport())
        lay.setContentsMargins(20, 0, 20, 0)
        lay.addWidget(self)
        self.explain()

    def explain(self, filtered: bool = False, text: str = "") -> None:
        super().explain(filtered, text)
        self.setHidden(self._table.rowCount() > 0)


def select_row(t: QTableWidget, row: int | None) -> None:
    """Elige una fila, o ninguna si `row` es None."""
    if row is None:
        t.setCurrentItem(None)
        t.clearSelection()
    else:
        t.setCurrentCell(row, 0)


class _Cell(QStyledItemDelegate):
    """Celda separada de la siguiente fila por una línea. `right`: alineada a la derecha."""
    MARGIN = 3                            # con lo que ya deja Qt, el texto queda bajo el de la cabecera

    def __init__(self, parent, right: bool = False):
        super().__init__(parent)
        self._right = right

    def initStyleOption(self, option, index) -> None:
        super().initStyleOption(option, index)
        if self._right:
            option.displayAlignment = Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter

    def sizeHint(self, option, index) -> QSize:
        return super().sizeHint(option, index) + QSize(2 * self.MARGIN, 0)

    def paint(self, painter, option, index) -> None:
        full = QStyleOptionViewItem(option)
        self.initStyleOption(full, index)
        full.widget.style().drawPrimitive(QStyle.PrimitiveElement.PE_PanelItemViewItem, full, painter, full.widget)
        inner = QStyleOptionViewItem(option)
        inner.rect = option.rect.adjusted(self.MARGIN, 0, -self.MARGIN, 0)
        super().paint(painter, inner, index)
        painter.setPen(theme.color("line"))
        painter.drawLine(option.rect.bottomLeft(), option.rect.bottomRight())


CHIP = Qt.ItemDataRole.UserRole


def chip(text: str, kind: str) -> QTableWidgetItem:
    """Celda de estado para una columna `chips` de `layout_columns`. `kind`: una de `theme.CHIPS`."""
    item = QTableWidgetItem(text)
    item.setData(CHIP, kind)
    return item


class _Chip(_Cell):
    """Estado escrito en una etiqueta de color."""
    PAD = 10

    def sizeHint(self, option, index) -> QSize:
        return super().sizeHint(option, index) + QSize(2 * self.PAD, 0)

    def paint(self, painter, option, index) -> None:
        full = QStyleOptionViewItem(option)
        self.initStyleOption(full, index)
        text, full.text = full.text, ""
        back, fore = (theme.color(t) for t in theme.CHIPS[index.data(CHIP)])
        full.widget.style().drawControl(QStyle.ControlElement.CE_ItemViewItem, full, painter, full.widget)
        pill = option.rect.adjusted(self.MARGIN, 7, -self.MARGIN, -7)
        pill.setWidth(min(pill.width(), full.fontMetrics.horizontalAdvance(text) + 2 * self.PAD))
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(back)
        painter.drawRoundedRect(pill, pill.height() / 2, pill.height() / 2)
        painter.setFont(full.font)
        painter.setPen(fore)
        painter.drawText(pill, Qt.AlignmentFlag.AlignCenter, text)
        painter.restore()
        painter.setPen(theme.color("line"))
        painter.drawLine(option.rect.bottomLeft(), option.rect.bottomRight())


def layout_columns(t: QTableWidget, main: int, right: tuple[int, ...] = (), chips: int = -1) -> None:
    """La columna `main` ocupa el espacio libre; las demás, lo que mide su contenido. `right`: importes y
    cantidades. `chips`: la columna de estado, hecha con `chip`."""
    header = t.horizontalHeader()
    header.setStretchLastSection(False)
    header.setProperty("rounded", True)
    header.setMinimumSectionSize(60)
    t.verticalHeader().hide()
    t.verticalHeader().setDefaultSectionSize(36)
    t.setShowGrid(False)
    left_cell, right_cell, chip_cell = _Cell(t), _Cell(t, right=True), _Chip(t)
    for j in range(t.columnCount()):
        header.setSectionResizeMode(j, header.ResizeMode.Stretch if j == main else header.ResizeMode.ResizeToContents)
        t.setItemDelegateForColumn(j, chip_cell if j == chips else right_cell if j in right else left_cell)
        t.horizontalHeaderItem(j).setTextAlignment(
            (Qt.AlignmentFlag.AlignRight if j in right else Qt.AlignmentFlag.AlignLeft) | Qt.AlignmentFlag.AlignVCenter)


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
    empty = table.findChild(EmptyTable) or EmptyTable(table, "No hay datos con estas fechas u opciones.")
    empty.explain()
    texts = [j for j, c in enumerate(rep.columns) if not c.numeric]
    layout_columns(table, texts[-1] if texts else 0, tuple(j for j, c in enumerate(rep.columns) if c.numeric))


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


def spin(value=0, decimals: int = 2, maximum: float = 9999999.99, suffix: str = " €",
         minimum: float = 0) -> QDoubleSpinBox:
    s = NumberEdit()
    s.setDecimals(decimals)
    s.setRange(minimum, maximum)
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


def fill(t: QTableWidget, rows: list[tuple], *, numeric: tuple = (), colors: list | None = None,
         resize: bool = True) -> None:
    """`numeric`: columnas alineadas a la derecha. `colors`: color del texto de cada fila, o None."""
    t.setRowCount(len(rows))
    for i, row in enumerate(rows):
        for j, v in enumerate(row):
            item = QTableWidgetItem(str(v))
            if j in numeric:
                item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            if colors and colors[i]:
                item.setForeground(colors[i])
            t.setItem(i, j, item)
    if resize and t.horizontalHeader().stretchLastSection():       # con `layout_columns` ya se ajustan solas
        t.resizeColumnsToContents()


def dialog_buttons(dlg: QDialog, save: bool = True) -> QDialogButtonBox:
    """Pie «Guardar / Cancelar» (con Ctrl+S) o, sin `save`, solo «Cerrar»."""
    std = QDialogButtonBox.StandardButton
    bb = QDialogButtonBox(std.Save | std.Cancel if save else std.Close)
    bb.accepted.connect(dlg.accept)
    bb.rejected.connect(dlg.reject)
    if save:
        bb.button(std.Save).setText("Guardar (Ctrl+S)")
        bb.button(std.Cancel).setText("Cancelar")
        QShortcut(QKeySequence("Ctrl+S"), dlg, activated=dlg.accept)
    else:
        bb.button(std.Close).setText("Cerrar")
    return bb


def buttons(dlg: QDialog, accept: str, slot, key: str = "") -> QDialogButtonBox:
    bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
    bb.addButton(accept + (f" ({key})" if key else ""), QDialogButtonBox.ButtonRole.AcceptRole)
    if key:
        QShortcut(QKeySequence(key), dlg, activated=slot)
    bb.accepted.connect(slot)
    bb.rejected.connect(dlg.reject)
    return bb


# ---------- errores de los casos de uso ----------
def guarded(title):
    """Para un método de una vista: si el servicio no deja hacerlo, se explica y el método no sigue.
    `title` es el título del aviso, o una función que lo saca de la vista."""
    def decorate(method):
        takes = method.__code__.co_argcount - 1             # Qt manda argumentos de más (p. ej. `checked`)

        @wraps(method)
        def run(self, *args, **kwargs):
            try:
                return method(self, *args[:takes], **kwargs)
            except AppError as exc:
                QMessageBox.warning(self, title(self) if callable(title) else title, str(exc))
                return None
        return run
    return decorate


def attempt(parent: QWidget, title: str, action: Callable[[], object], done: str = "") -> bool:
    """Ejecuta una acción; avisa si falla y, con `done`, también si sale bien."""
    try:
        action()
    except AppError as exc:
        QMessageBox.warning(parent, title, str(exc))
        return False
    if done:
        QMessageBox.information(parent, title, done)
    return True


def save_loop(parent: QWidget, dlg: QDialog, title: str, action: Callable[[], object], done: str = "") -> bool:
    """Reabre el formulario, con lo que se había escrito, hasta que se guarda o se cancela."""
    while dlg.exec() == QDialog.DialogCode.Accepted:
        if attempt(parent, title, action, done):
            return True
    return False
