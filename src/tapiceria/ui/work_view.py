"""Órdenes de trabajo: tablero por fases y ficha con tiempos y material."""
from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

from PySide6.QtCore import Qt
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QDialog, QFormLayout, QHBoxLayout, QInputDialog,
                               QLabel, QLineEdit, QListWidget, QListWidgetItem, QMessageBox, QPlainTextEdit,
                               QScrollArea, QSpinBox, QStackedWidget, QTabWidget, QVBoxLayout, QWidget)

from ..core import permissions
from ..core.errors import AppError
from ..core.models import User
from ..domain.product import Product
from ..domain.rolls import Lot, metres
from ..domain.work import ORDER, STAGES, STATUS_LABELS, WorkOrder, hours
from ..services.work_orders import WorkDetail, WorkOrdersService
from .rolls_view import CutDialog, run_confirming
from . import theme
from .widgets import EmptyState, EmptyTable, attempt, button, buttons, date_edit, dec, fill, guarded, note, row_of, save_loop, spin, table

TITLE = "Órdenes de trabajo"


def amount(value: Decimal, unit: str) -> str:
    return metres(value)[:-1] + unit


class TimeDialog(QDialog):
    """Tiempo anotado a mano o corregido."""

    def __init__(self, title: str, reason_label: str, stages=None, stage: str | None = None, minutes: int = 0, parent=None):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setMinimumWidth(420)
        self.stage, self.day = QComboBox(), date_edit(date.today())
        for s in stages or ():
            self.stage.addItem(STAGES[s], s)
        if stage:
            self.stage.setCurrentIndex(max(0, self.stage.findData(stage)))
        self.hours, self.minutes = QSpinBox(), QSpinBox()
        self.hours.setRange(0, 24)
        self.hours.setSuffix(" h")
        self.minutes.setRange(0, 59)
        self.minutes.setSuffix(" min")
        self.hours.setValue(min(minutes // 60, 24))
        self.minutes.setValue(minutes % 60)
        self.reason = QLineEdit()
        self.reason.setMaxLength(200)
        form = QFormLayout()
        if stages:
            form.addRow("&Fase:", self.stage)
            form.addRow("&Día:", self.day)
        form.addRow("&Tiempo:", row_of(self.hours, self.minutes))
        form.addRow(reason_label, self.reason)
        lay = QVBoxLayout(self)
        lay.addLayout(form)
        lay.addWidget(buttons(self, "Guardar", self.accept))

    def total(self) -> int:
        return self.hours.value() * 60 + self.minutes.value()


class MaterialDialog(QDialog):
    """Qué se gasta. La tela por rollos se elige por su rollo o retal y se corta en el paso siguiente."""

    def __init__(self, products: list[Product], lots: list[Lot], planned, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Gastar material")
        self.setMinimumWidth(520)
        wanted = {}
        for c in planned:
            if c.product_id:
                wanted[c.product_id] = wanted.get(c.product_id, Decimal(0)) + c.quantity
        options = [(p, None) for p in products if not p.by_roll]
        by_id = {p.id: p for p in products}
        options += [(by_id[x.product_id], x) for x in lots if x.product_id in by_id and by_id[x.product_id].by_roll]
        self._options = sorted(options, key=lambda o: (o[0].id not in wanted, o[0].name))
        self._wanted = wanted
        self.item = QComboBox()
        for p, lot in self._options:
            text = (f"{p.name}. {lot.code}, {metres(lot.length_m)} × {lot.width_cm:.0f} cm"
                    + (f" ({lot.location})" if lot.location else "")) if lot else f"{p.name}. Hay {amount(p.stock, p.unit)}"
            self.item.addItem(("★ " if p.id in wanted else "") + text)
        self.quantity = spin(0, 3, 999999.999, "")
        form = QFormLayout()
        form.addRow("&Material:", self.item)
        form.addRow("&Cantidad:", self.quantity)
        self.help = note("")
        lay = QVBoxLayout(self)
        lay.addWidget(note("Con ★, lo presupuestado para este trabajo."))
        lay.addLayout(form)
        lay.addWidget(self.help)
        lay.addWidget(buttons(self, "Continuar", self.accept))
        self.item.currentIndexChanged.connect(self._show)
        self._show()

    def value(self) -> tuple[Product, Lot | None] | None:
        i = self.item.currentIndex()
        return self._options[i] if i >= 0 else None

    def _show(self) -> None:
        chosen = self.value()
        if not chosen:
            self.help.setText("No hay material en el almacén. Regístrelo primero con una entrada en Inventario.")
            return
        p, lot = chosen
        self.quantity.setEnabled(lot is None)
        self.quantity.setSuffix(f" {p.unit}")
        self.quantity.setValue(0 if lot else float(self._wanted.get(p.id, 0)))
        text = f"Presupuestado: {amount(self._wanted[p.id], p.unit)}. " if p.id in self._wanted else ""
        self.help.setText(text + ("Al continuar, indicará cuánto corta y si guarda un retal." if lot else ""))


class WorkDialog(QDialog):
    """Ficha. Las fases, los tiempos y el material se guardan al momento; la fecha y las notas, con «Guardar»."""

    def __init__(self, svc: WorkOrdersService, actor: User, detail: WorkDetail, parent=None):
        super().__init__(parent)
        self._svc, self._actor, self._d = svc, actor, detail
        w = detail.order
        can = permissions.can(actor.role, "trabajos.editar")
        self._can, self._can_stock = can, can and permissions.can(actor.role, "stock.editar")
        self.setWindowTitle(f"{w.code}. {w.description}")
        self.resize(820, 720)
        head = f"<b>{w.customer_name}</b>. Pedido {w.order_number}. {amount(w.quantity, 'ud')}"
        if w.furniture_name:
            head += f". Mueble: {w.furniture_name}"
        self.has_date = QCheckBox("Prometido para el")
        self.promised = date_edit(w.promised_on or svc.today() + timedelta(days=14))
        self.has_date.setChecked(w.promised_on is not None)
        self.promised.setEnabled(w.promised_on is not None)
        self.has_date.toggled.connect(self.promised.setEnabled)
        self.notes = QPlainTextEdit(w.notes)
        self.notes.setPlaceholderText("Instrucciones para el taller…")
        self.notes.setFixedHeight(54)
        self.state = note("")
        self.state.setStyleSheet("font-weight:bold; padding:4px;")
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel(head))
        lay.addLayout(row_of(self.has_date, self.promised))
        lay.addWidget(self.notes)
        lay.addWidget(self.state)

        work = QWidget()
        inner = QVBoxLayout(work)
        self.finish_b = button("Terminar fase", self.finish)
        self.skip_b = button("Omitir fase…", self.skip)
        self.back_b = button("Volver a la fase anterior", self.back)
        self.start_b = button("Iniciar contador", self.start)
        self.stop_b = button("Detener contador", self.stop)
        inner.addLayout(row_of(self.finish_b, self.skip_b, self.back_b))
        self.stages = table(("Fase", "Estado", "Tiempo", "Motivo"))
        inner.addWidget(self.stages, 3)
        self.add_b, self.fix_b = button("Anotar tiempo a mano…", self.add_time), button("Corregir tiempo…", self.fix_time)
        inner.addLayout(row_of(self.start_b, self.stop_b, self.add_b, self.fix_b))
        self.times = table(("Día", "Fase", "Persona", "Tiempo", "Corrección"))
        inner.addWidget(self.times, 2)

        material = QWidget()
        inner = QVBoxLayout(material)
        self.use_b, self.return_b = button("Gastar material…", self.use), button("Devolver al almacén", self.give_back)
        inner.addLayout(row_of(self.use_b, self.return_b))
        inner.addWidget(note("Sale del almacén al anotarlo aquí. No vuelve a salir al facturar."))
        self.used = table(("Día", "Material", "Cantidad", "Merma incluida", "Estado"))
        inner.addWidget(self.used, 2)
        inner.addWidget(QLabel("Presupuestado:"))
        self.planned = table(("Material", "Cantidad"))
        fill(self.planned, [(c.description, amount(c.quantity, c.calc.unit)) for c in detail.planned])
        inner.addWidget(self.planned, 1)
        self.tabs = QTabWidget()
        self.tabs.addTab(work, "Fases y tiempos")
        self.tabs.addTab(material, "Material")
        lay.addWidget(self.tabs, 1)
        if can:
            lay.addWidget(buttons(self, "Guardar", self.accept))
            QShortcut(QKeySequence("Ctrl+S"), self, activated=self.accept)
        else:
            for x in (self.has_date, self.promised):
                x.setEnabled(False)
            self.notes.setReadOnly(True)
            lay.addLayout(row_of(button("Cerrar", self.reject)))
        self.show_detail()

    # ---------- estado ----------
    def show_detail(self) -> None:
        w, d = self._d.order, self._d
        spent = {s: sum(t.minutes or 0 for t in d.times if t.stage == s) for s in ORDER}
        running = {t.stage: t for t in d.times if t.minutes is None}
        rows = []
        for s in ORDER:
            m = w.marks.get(s)
            state = ("Omitida" if m.skipped else f"Terminada el {m.closed_at:%d/%m/%Y}") if m else (
                "En curso" if s == w.stage and w.status == "abierta" else "")
            time = hours(spent[s]) if spent[s] else ""
            if s in running:
                time = f"{time} + en marcha" if time else "En marcha"
            rows.append((STAGES[s], state, time, m.reason if m else ""))
        fill(self.stages, rows)
        self.stages.selectRow(ORDER.index(w.stage) if w.stage else 0)
        fill(self.times, [(f"{t.started_at:%d/%m/%Y}", STAGES[t.stage], t.user_name,
                           "En marcha" if t.minutes is None else hours(t.minutes), t.correction) for t in d.times])
        fill(self.used, [(f"{m.created_at:%d/%m/%Y}" if m.created_at else "", m.product_name, amount(m.quantity, m.unit),
                          amount(m.waste, m.unit) if m.waste else "", "Devuelto" if m.returned else "Gastado")
                         for m in d.materials])
        text = f"{STATUS_LABELS[w.status]}. Tiempo total: {hours(w.minutes)}."
        if w.status == "abierta":
            text = f"Fase actual: {STAGES[w.stage]}. Tiempo total: {hours(w.minutes)}."
        if w.is_late(self._svc.today()):
            text += f" Se prometió para el {w.promised_on:%d/%m/%Y}."
        self.state.setText(text)
        is_open = self._can and w.status == "abierta"
        alive = w.status != "anulada"
        self.finish_b.setText(f"Terminar «{STAGES[w.stage]}»" if w.stage else "Terminar fase")
        self.finish_b.setEnabled(is_open)
        self.skip_b.setEnabled(is_open and w.stage != "entrega")
        self.back_b.setEnabled(self._can and alive and bool(w.marks))
        self.start_b.setEnabled(is_open)
        self.stop_b.setEnabled(self._can and any(t.user_id == self._actor.id for t in running.values()))
        self.add_b.setEnabled(self._can and alive)
        self.fix_b.setEnabled(self._can and bool(d.times))
        self.use_b.setEnabled(self._can_stock and alive)
        self.return_b.setEnabled(self._can_stock and bool(d.materials))

    def _run(self, action) -> bool:
        """Ejecuta la acción y vuelve a leer la orden, también si falla."""
        ok = True
        try:
            action()
        except AppError as exc:
            QMessageBox.warning(self, TITLE, str(exc))
            ok = False
        self._reload()
        return ok

    @guarded(TITLE)
    def _reload(self) -> None:
        self._d = self._svc.detail(self._actor, self._d.order.id)
        self.show_detail()

    def _reason(self, title: str, label: str) -> str | None:
        text, ok = QInputDialog.getText(self, title, label)
        return text if ok else None

    # ---------- fases ----------
    def finish(self) -> None:
        w = self._d.order
        if w.stage == "entrega" and QMessageBox.question(
                self, TITLE, "¿Marcar el trabajo como entregado? La orden saldrá del tablero.") != \
                QMessageBox.StandardButton.Yes:
            return
        self._run(lambda: self._svc.finish_stage(self._actor, w.id, w.stage))

    def skip(self) -> None:
        w = self._d.order
        reason = self._reason(f"Omitir «{STAGES[w.stage]}»", "¿Por qué no hace falta esta fase?")
        if reason is not None:
            self._run(lambda: self._svc.finish_stage(self._actor, w.id, w.stage, reason))

    def back(self) -> None:
        self._run(lambda: self._svc.reopen_stage(self._actor, self._d.order.id))

    # ---------- tiempos ----------
    def _stage(self) -> str:
        return ORDER[max(0, self.stages.currentRow())]

    def start(self) -> None:
        stopped = []
        if self._run(lambda: stopped.append(self._svc.start_timer(self._actor, self._d.order.id, self._stage()))) \
                and stopped[0]:
            t = stopped[0]
            QMessageBox.information(self, TITLE, f"Se ha detenido el contador que tenía en «{STAGES[t.stage]}»: "
                                                 f"{hours(t.minutes)}.")

    def stop(self) -> None:
        self._run(lambda: self._svc.stop_timer(self._actor))

    def add_time(self) -> None:
        w = self._d.order
        stages = [s for s in ORDER if not (s in w.marks and w.marks[s].skipped)]
        dlg = TimeDialog("Anotar tiempo", "¿&Por qué a mano? *:", stages, self._stage(), parent=self)
        while dlg.exec() == QDialog.DialogCode.Accepted:
            if self._run(lambda: self._svc.add_time(self._actor, w.id, dlg.stage.currentData(), dlg.day.date().toPython(),
                                                    dlg.total(), dlg.reason.text())):
                break

    def fix_time(self) -> None:
        r = self.times.currentRow()
        if not 0 <= r < len(self._d.times):
            QMessageBox.information(self, TITLE, "Seleccione un tiempo de la lista de abajo.")
            return
        t = self._d.times[r]
        dlg = TimeDialog("Corregir tiempo", "&Motivo *:", minutes=t.minutes or 0, parent=self)
        while dlg.exec() == QDialog.DialogCode.Accepted:
            if self._run(lambda: self._svc.correct_time(self._actor, t.id, dlg.total(), dlg.reason.text())):
                break

    # ---------- material ----------
    @guarded(TITLE)
    def use(self) -> None:
        w = self._d.order
        dlg = MaterialDialog(*self._svc.stock_options(self._actor), self._d.planned, self)
        while dlg.exec() == QDialog.DialogCode.Accepted and dlg.value():
            p, lot = dlg.value()
            if lot:
                cut = CutDialog(lot, self, f"{w.code}, {w.customer_name}")
                if cut.exec() != QDialog.DialogCode.Accepted:
                    continue
                done = run_confirming(self, TITLE, lambda force: self._svc.use_material(
                    self._actor, w.id, p.id, lot_id=lot.id, cut=cut.value(), use_reserved=force))
            else:
                done = run_confirming(self, TITLE, lambda force: self._svc.use_material(
                    self._actor, w.id, p.id, dec(dlg.quantity), use_reserved=force))
            if done:
                break
        self._reload()

    def give_back(self) -> None:
        r = self.used.currentRow()
        if not 0 <= r < len(self._d.materials):
            QMessageBox.information(self, TITLE, "Seleccione un material gastado.")
            return
        m = self._d.materials[r]
        if QMessageBox.question(self, TITLE, f"¿Devolver al almacén {amount(m.quantity, m.unit)} de «{m.product_name}»?"
                                ) == QMessageBox.StandardButton.Yes:
            self._run(lambda: self._svc.return_material(self._actor, m.id))

    def save(self) -> None:
        self._svc.update(self._actor, self._d.order.id,
                         self.promised.date().toPython() if self.has_date.isChecked() else None, self.notes.toPlainText())


class WorkView(QWidget):
    COLS = ("Orden", "Cliente", "Trabajo", "Pedido", "Prometido", "Entregado", "Tiempo")

    def __init__(self, svc: WorkOrdersService, actor: User, parent=None):
        super().__init__(parent)
        self._svc, self._actor = svc, actor
        self._closed: list[WorkOrder] = []
        self.search = QLineEdit()
        self.search.setPlaceholderText("Buscar por cliente, trabajo, mueble o pedido (Ctrl+F)…")
        self.search.setClearButtonEnabled(True)
        self.search.setMinimumWidth(300)
        self.status = QComboBox()
        for text, value in (("En el taller", "abierta"), ("Entregadas", "entregada"), ("Anuladas", "anulada")):
            self.status.addItem(text, value)
        self.late = QCheckBox("Solo las atrasadas")
        self.soon = QCheckBox("Solo las de los próximos 7 días")
        self.late.toggled.connect(lambda on: on and self.soon.setChecked(False))
        self.soon.toggled.connect(lambda on: on and self.late.setChecked(False))
        self.search.textChanged.connect(self.refresh)
        self.status.currentIndexChanged.connect(self.refresh)
        self.late.toggled.connect(self.refresh)
        self.soon.toggled.connect(self.refresh)
        self.timer = note("")
        self.stop_b = button("Detener contador", self.stop)

        board = QWidget()
        columns = QHBoxLayout(board)
        columns.setContentsMargins(0, 0, 0, 0)
        self.heads: dict[str, QLabel] = {}
        self.lists: dict[str, QListWidget] = {}
        for s in ORDER:
            col, head, view = QVBoxLayout(), QLabel(), QListWidget()
            head.setAlignment(Qt.AlignmentFlag.AlignCenter)
            view.setWordWrap(True)
            view.setSpacing(3)
            view.setMinimumWidth(140)
            view.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            view.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
            view.itemActivated.connect(lambda item: self.show_order(item.data(Qt.ItemDataRole.UserRole)))
            col.addWidget(head)
            col.addWidget(view)
            columns.addLayout(col)
            self.heads[s], self.lists[s] = head, view
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(board)
        self.table = table(self.COLS)
        self.table.doubleClicked.connect(lambda i: self.show_order(self._closed[i.row()].id))
        self.pages = QStackedWidget()
        self.pages.addWidget(scroll)
        self.pages.addWidget(self.table)
        self.empty_board = EmptyState("No hay trabajos en el taller. Cada orden se crea sola al emitir un pedido en "
                                      "«Ventas y facturación».")
        self.pages.addWidget(self.empty_board)
        self.empty_table = EmptyTable(self.table, "Aquí saldrán las órdenes entregadas.")
        self.help = note("Cada trabajo de un pedido emitido tiene su orden. Pulse dos veces una para abrirla. En naranja, las "
                         "que superan su fecha prometida.")
        lay = QVBoxLayout(self)
        lay.addLayout(row_of(self.search, self.status, self.late, self.soon))
        timer = QHBoxLayout()
        timer.addWidget(self.timer, 1)
        timer.addWidget(self.stop_b)
        lay.addLayout(timer)
        lay.addWidget(self.help)
        lay.addWidget(self.pages, 1)
        for key, slot in (("Ctrl+F", self.search.setFocus), ("F5", self.refresh)):
            QShortcut(QKeySequence(key), self, activated=slot)
        self.refresh()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self.refresh()                                   # los pedidos emitidos mientras tanto

    def show_board(self, soon: bool = False) -> None:
        """Todo el taller, sin más filtro que el de las entregas próximas."""
        self.search.clear()
        self.status.setCurrentIndex(0)
        self.late.setChecked(False)
        self.soon.setChecked(soon)

    @guarded(TITLE)
    def refresh(self) -> None:
        status = self.status.currentData()
        self.late.setEnabled(status == "abierta")
        self.soon.setEnabled(status == "abierta")
        self.pages.setCurrentIndex(0 if status == "abierta" else 1)
        mine = self._svc.running(self._actor)
        if status == "abierta":
            board = self._svc.board(self._actor, self.search.text(), self.late.isChecked(), self.soon.isChecked())
            self._show_board(board)
            if not any(board.values()):
                why = ("Ningún trabajo va con retraso." if self.late.isChecked() else
                       "No hay entregas en los próximos 7 días." if self.soon.isChecked() else "")
                self.empty_board.explain(bool(self.search.text()), "" if self.search.text() else why)
                self.pages.setCurrentIndex(2)
        else:
            self._closed = self._svc.search(self._actor, self.search.text(), status)
            fill(self.table, [(w.code, w.customer_name, w.description, w.order_number,
                               f"{w.promised_on:%d/%m/%Y}" if w.promised_on else "",
                               f"{w.delivered_on:%d/%m/%Y}" if w.delivered_on else "", hours(w.minutes))
                              for w in self._closed])
            self.empty_table.explain(bool(self.search.text()), "" if self.search.text() or status == "entregada"
                                     else "No hay órdenes anuladas.")
        self.timer.setVisible(mine is not None)
        self.stop_b.setVisible(mine is not None)
        if mine:
            t, w = mine
            self.timer.setText(f"<b>Contador en marcha</b>: {w.code}, {STAGES[t.stage].lower()}, desde las "
                               f"{t.started_at:%H:%M} del {t.started_at:%d/%m}.")

    def _show_board(self, board: dict[str, list[WorkOrder]]) -> None:
        today = self._svc.today()
        for s, orders in board.items():
            self.heads[s].setText(f"<b>{STAGES[s]}</b> ({len(orders)})")
            view = self.lists[s]
            view.clear()
            for w in orders:
                lines = [f"{w.code}{' ⏱' if w.running else ''}", w.customer_name, w.furniture_name or w.description]
                lines.append(f"{w.promised_on:%d/%m/%Y}" if w.promised_on else "Sin fecha")
                item = QListWidgetItem("\n".join(lines))
                item.setData(Qt.ItemDataRole.UserRole, w.id)
                item.setToolTip(f"{w.description}\nPedido {w.order_number}")
                if w.is_late(today):
                    theme.mark(item, "alert")
                view.addItem(item)

    def stop(self) -> None:
        attempt(self, TITLE, lambda: self._svc.stop_timer(self._actor))
        self.refresh()

    @guarded(TITLE)
    def show_order(self, order_id: int) -> None:
        dlg = WorkDialog(self._svc, self._actor, self._svc.detail(self._actor, order_id), self)
        save_loop(self, dlg, TITLE, lambda: dlg.save())
        self.refresh()
