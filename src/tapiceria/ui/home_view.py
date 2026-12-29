"""Inicio: el sol con los trabajos en marcha, los accesos, las cifras, el taller y lo último de hoy."""
from __future__ import annotations

from math import cos, pi, sin
from typing import Callable

from PySide6.QtCore import QPointF, QRectF, QSize, Qt
from PySide6.QtGui import QFont, QKeySequence, QLinearGradient, QPainter, QPainterPath, QPen, QRadialGradient, QShortcut
from PySide6.QtWidgets import (QGridLayout, QHBoxLayout, QLabel, QPushButton, QScrollArea, QSizePolicy, QVBoxLayout,
                               QWidget)

from ..core import permissions
from ..core.models import User
from ..domain.home import day_text, greeting, headline, work_name
from ..domain.reports import money
from ..domain.work import ORDER, STAGES, WorkOrder
from ..services.home import HomeService, Overview
from . import theme
from .header import paint_hills, paint_sky
from .widgets import EmptyState, Notice, button, guarded, note, primary

# acceso: (texto, adónde lleva, permiso, trazos en una cuadrícula de 24; «o» es un círculo: centro y radio)
SHORTCUTS = (
    ("Presupuestos", "presupuestos", "ventas.ver",
     (((6, 3), (14, 3), (18, 7), (18, 21), (6, 21), (6, 3)), ((9, 11), (15, 11)), ((9, 15), (15, 15)))),
    ("Taller", "taller", "trabajos.ver",
     (((6, 11), (6, 6), (18, 6), (18, 11)), ((3, 11), (6, 11), (6, 14), (18, 14), (18, 11), (21, 11), (21, 18), (3, 18), (3, 11)),
      ((6, 18), (6, 20)), ((18, 18), (18, 20)))),
    ("Inventario", "inventario", "stock.ver",
     (((4, 8), (12, 4), (20, 8), (20, 17), (12, 21), (4, 17), (4, 8), (12, 12), (20, 8)), ((12, 12), (12, 21)))),
    ("Compras", "compras", "compras.ver",
     (((3, 5), (6, 5), (8, 15), (18, 15), (20, 8), (7, 8)), ("o", 10, 19, 1.4), ("o", 16, 19, 1.4))),
    ("Cobros", "cobros", "contabilidad.ver",
     (("o", 12, 12, 9), ((15.5, 8.5), (13, 7.5), (10, 9), (9, 12), (10, 15), (13, 16.5), (15.5, 15.5)),
      ((7, 11), (13, 11)), ((7, 13.5), (13, 13.5)))),
    ("Informes", "informes", "informes.ver",
     (((4, 20), (20, 20)), ((7, 16), (7, 12)), ((12, 16), (12, 6)), ((17, 16), (17, 9)))),
)


def _big(size: int) -> QFont:
    font = theme.title_font()
    font.setPointSize(size)
    return font


class _Line(QLabel):
    """Una línea que no ensancha la ventana: si no cabe acaba en «…», y entera sale al pasar el ratón (la lleva la tarjeta)."""

    def __init__(self, text: str):
        super().__init__(text)
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)

    def paintEvent(self, event) -> None:
        text = self.fontMetrics().elidedText(self.text(), Qt.TextElideMode.ElideRight, self.width())
        p = QPainter(self)
        p.setFont(self.font())
        p.setPen(self.palette().color(self.foregroundRole()))
        p.drawText(self.rect(), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, text)


class Tile(QPushButton):
    """Tarjeta que se pulsa, con el ratón o el teclado."""

    def __init__(self, slot: Callable, spoken: str, late: bool = False):
        super().__init__()
        self.setObjectName("lateTile" if late else "tile")
        self.setAccessibleName(spoken)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.clicked.connect(lambda: slot())
        self.box = QVBoxLayout(self)
        self.box.setContentsMargins(14, 6, 14, 6)
        self.box.setSpacing(1)

    def line(self, text: str, small: bool = False, font: QFont | None = None) -> None:
        label = _Line(text)
        label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        if small:
            label.setProperty("role", "small")
        if font:
            label.setFont(font)
        self.box.addWidget(label)
        self.setToolTip("\n".join(filter(None, (self.toolTip(), text))))

    def sizeHint(self) -> QSize:
        return self.box.sizeHint()

    def minimumSizeHint(self) -> QSize:
        return self.box.minimumSize()


class Stages(QWidget):
    """Una raya por fase, llenas hasta la actual."""

    def __init__(self, done: int, late: bool):
        super().__init__()
        self._done, self._late = done, late
        self.setFixedHeight(11)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        step = self.width() / len(ORDER)
        for i in range(len(ORDER)):
            p.setBrush(theme.color(("hill_near" if self._late else "border") if i < self._done else "line"))
            p.drawRoundedRect(QRectF(i * step, 3, step - 4, 6), 3, 3)


class Shortcut(QPushButton):
    """Acceso redondo con su nombre debajo."""
    HEIGHT, CIRCLE = 64, 40

    def __init__(self, text: str, strokes, slot: Callable, parent: QWidget):
        super().__init__(text, parent)
        self._strokes = strokes
        self._pill = self.fontMetrics().horizontalAdvance(text) + 14
        # solo lo que se ve: así no tapa el nombre del acceso de al lado
        self.setFixedSize(max(self._pill, self.CIRCLE) + 4, self.HEIGHT)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.clicked.connect(lambda: slot())

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, d = self.width(), self.CIRCLE
        active = self.underMouse() or self.isDown()
        p.setPen(QPen(theme.color("text"), 2) if self.hasFocus() else QPen(theme.color("border"), 1))
        p.setBrush(theme.color("accent" if active else "surface"))
        p.drawEllipse(QRectF((w - d) / 2, 1, d, d))
        pill = QRectF(0, 0, self._pill, 19)
        pill.moveCenter(QPointF(w / 2, d + 13))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(theme.color("surface"))
        p.drawRoundedRect(pill, 9, 9)
        p.setPen(theme.color("text"))
        p.drawText(pill, Qt.AlignmentFlag.AlignCenter, self.text())
        p.translate((w - 22) / 2, 1 + (d - 22) / 2)
        p.scale(22 / 24, 22 / 24)
        p.setPen(QPen(theme.color("text"), 1.7, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap,
                      Qt.PenJoinStyle.RoundJoin))
        p.setBrush(Qt.BrushStyle.NoBrush)
        for s in self._strokes:
            if s[0] == "o":
                p.drawEllipse(QPointF(s[1], s[2]), s[3], s[3])
            else:
                path = QPainterPath(QPointF(*s[0]))
                for point in s[1:]:
                    path.lineTo(QPointF(*point))
                p.drawPath(path)


class Sun(QWidget):
    """El sol, con una cifra dentro y los accesos alrededor."""

    def __init__(self, shortcuts: list[tuple], go: Callable):
        super().__init__()
        self.setMinimumSize(350, 252)
        self.number, self.caption, self.extra = "", "", ""
        self.buttons = [Shortcut(text, strokes, lambda place=place: go(place), self)
                        for text, place, _, strokes in shortcuts]
        self._angles = [2 * pi * i / len(self.buttons) - pi / 2 for i in range(len(self.buttons))]

    def show_figure(self, number: str, caption: str, extra: str) -> None:
        self.number, self.caption, self.extra = number, caption, extra
        self.setAccessibleName(f"{number} {caption}. {extra}")
        self.update()

    def _geometry(self) -> tuple[QPointF, float]:
        """(centro, radio del anillo). Los botones caben enteros arriba y abajo."""
        above, below = Shortcut.CIRCLE / 2 + 2, Shortcut.HEIGHT - Shortcut.CIRCLE / 2
        sides = [(self.width() - b.width()) / 2 / abs(cos(a)) for a, b in zip(self._angles, self.buttons)
                 if abs(cos(a)) > .01]
        radius = min((self.height() - above - below) / 2, 150, *sides)
        return QPointF(self.width() / 2, (self.height() + above - below) / 2), radius

    def resizeEvent(self, event) -> None:
        center, radius = self._geometry()
        for angle, b in zip(self._angles, self.buttons):
            b.move(round(center.x() + radius * cos(angle) - b.width() / 2),
                   round(center.y() + radius * sin(angle) - Shortcut.CIRCLE / 2 - 1))

    def paintEvent(self, event) -> None:
        center, ring = self._geometry()
        sun = ring * .7
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        glow = QRadialGradient(center, ring * 1.25)
        for at, alpha in ((.5, 255), (1, 0)):
            c = theme.color("sun")
            c.setAlpha(alpha)
            glow.setColorAt(at, c)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(glow)
        p.drawEllipse(center, ring * 1.25, ring * 1.25)
        p.setPen(QPen(theme.color("border"), 1.5, Qt.PenStyle.DashLine))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawEllipse(center, ring, ring)
        fill = QLinearGradient(center.x(), center.y() - sun, center.x(), center.y() + sun)
        fill.setColorAt(0, theme.color("sun"))
        fill.setColorAt(1, theme.color("accent_hover"))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(fill)
        p.drawEllipse(center, sun, sun)
        p.setPen(theme.color("text"))
        bold = QFont(self.font())
        bold.setWeight(QFont.Weight.DemiBold)
        for text, font, y, h in ((self.number, _big(28), -46, 46), (self.caption, bold, 0, 18),
                                 (self.extra, self.font(), 18, 18)):
            p.setFont(font)
            p.drawText(QRectF(center.x() - sun, center.y() + y, 2 * sun, h), Qt.AlignmentFlag.AlignCenter, text)


class Sky(QWidget):
    """Fondo de la parte de arriba."""

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        paint_sky(p, self.width(), self.height())
        paint_hills(p, self.width(), self.height())


def _count(n: int, one: str, many: str) -> str:
    return one if n == 1 else many


class HomeView(QScrollArea):
    CARDS = 4

    def __init__(self, svc: HomeService, actor: User, go: Callable, care: Callable | None = None, parent=None):
        """`go(sitio, id)` abre otra pantalla. `care` dice qué falta para que los datos estén a salvo."""
        super().__init__(parent)
        self._svc, self._actor, self._go, self._care = svc, actor, go, care
        self.setObjectName("home")
        self.setWidgetResizable(True)
        page = QWidget()
        page.setObjectName("homePage")
        self.title, self.text = QLabel(), note("")
        self.title.setFont(_big(23))
        self.title.setWordWrap(True)
        actions = QHBoxLayout()
        self.actions = []
        if permissions.can(actor.role, "ventas.editar"):
            self.actions.append(primary(button("Nuevo presupuesto", lambda: go("nuevo_presupuesto"))))
        if permissions.can(actor.role, "trabajos.ver"):
            self.actions.append(button("Ver el taller", lambda: go("taller")))
        for b in self.actions:
            actions.addWidget(b)
        actions.addStretch()
        words = QVBoxLayout()
        words.setSpacing(10)
        words.addStretch()
        words.addWidget(self.title)
        words.addWidget(self.text)
        words.addLayout(actions)
        words.addStretch()
        self.sun = Sun([s for s in SHORTCUTS if permissions.can(actor.role, s[2])], go)
        top = QHBoxLayout()
        top.addLayout(words, 5)
        top.addWidget(self.sun, 4)
        self._figures = QHBoxLayout()
        self._figures.setSpacing(10)
        self.no_backup = Notice("Todavía no hay ninguna copia de seguridad. Si este equipo se estropea, perderá todos "
                                "sus datos.", "alert", "Ir a las copias", lambda: go("copias"))
        sky = Sky()
        inside = QVBoxLayout(sky)
        inside.setContentsMargins(24, 8, 24, 12)
        inside.setSpacing(6)
        inside.addWidget(self.no_backup)
        inside.addLayout(top, 1)
        inside.addLayout(self._figures)

        self._works, self._today = QGridLayout(), QGridLayout()
        self._works.setSpacing(10)
        self._today.setColumnStretch(1, 1)
        self._today.setHorizontalSpacing(12)
        self._today.setVerticalSpacing(7)
        self.works_title, today_title = QLabel("En el taller"), QLabel("Último hoy")
        self.no_works = EmptyState("No hay trabajos en el taller. Cada orden se crea sola al emitir un pedido en "
                                   "«Ventas y facturación».")
        self.workshop = QWidget()
        left, right = QVBoxLayout(self.workshop), QVBoxLayout()
        left.setContentsMargins(0, 0, 0, 0)
        for title, lay, inner in ((self.works_title, left, self._works), (today_title, right, self._today)):
            title.setFont(_big(14))
            lay.setSpacing(6)
            lay.addWidget(title)
            lay.addLayout(inner)
        left.addWidget(self.no_works)
        left.addStretch()
        right.addStretch()
        below = QHBoxLayout()
        below.setContentsMargins(24, 6, 24, 6)
        below.setSpacing(24)
        below.addWidget(self.workshop, 5)
        self.workshop.setVisible(permissions.can(actor.role, "trabajos.ver"))
        below.addLayout(right, 3)
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        lay.addWidget(sky, 1)
        lay.addLayout(below)
        self.setWidget(page)
        self.figures: dict[str, Tile] = {}
        self.cards: list[Tile] = []
        self.events: list[QLabel] = []
        QShortcut(QKeySequence("F5"), self, activated=self.refresh)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        if not event.spontaneous():
            self.refresh()                       # lo hecho mientras tanto en otras pantallas

    @guarded("Inicio")
    def refresh(self) -> None:
        o = self._svc.overview(self._actor)
        self.no_backup.setVisible(self._care is not None and "sin_copia" in self._care())
        self._show_headline(o)
        self._show_figures(o)
        self._show_works(o)
        self._show_events(o)

    def _show_headline(self, o: Overview) -> None:
        hello = greeting(o.now)
        if o.works is not None:
            what, why = headline(o.works, o.today)
            self.title.setText(f"{hello}, {what}")
            self.text.setText(why)
            late = sum(w.is_late(o.today) for w in o.works)
            self.sun.show_figure(str(len(o.works)), _count(len(o.works), "encargo en marcha", "encargos en marcha"),
                                 "" if not o.works else f"{late} con retraso" if late else "todos a tiempo")
            return
        n, late = len(o.receivable or ()), sum(i.days_overdue(o.today) > 0 for i in o.receivable or ())
        self.title.setText(f"{hello}, " + (_count(late, "hay una factura vencida", f"hay {late} facturas vencidas")
                                           if late else "no hay facturas vencidas"))
        self.text.setText("En «Cobros y pagos» puede ver quién debe y registrar los cobros.")
        self.sun.show_figure(str(n), _count(n, "factura por cobrar", "facturas por cobrar"),
                             f"{late} con retraso" if late else "")

    def _show_figures(self, o: Overview) -> None:
        self._clear(self._figures)
        self.figures = {}
        found = []
        if o.receivable is not None:
            n = len(o.receivable)
            found.append(("cobros", money(sum(i.pending for i in o.receivable)), "pendiente de cobro",
                          f"{n} {_count(n, 'factura', 'facturas')}"))
        if o.low_stock is not None:
            n, names = len(o.low_stock), [p.name for p in o.low_stock[:2]]
            found.append(("stock_bajo", str(n), _count(n, "material con stock bajo", "materiales con stock bajo"),
                          ", ".join(names) + (f" y {n - 2} más" if n > 2 else "") if n else "Nada que reponer"))
        if o.quotes is not None:
            n = len(o.quotes)
            found.append(("sin_respuesta", str(n), _count(n, "presupuesto sin respuesta", "presupuestos sin respuesta"),
                          f"{o.quotes[0].customer_name}, {money(o.quotes[0].total)}" if n else "Ninguno por reclamar"))
        if o.works is not None:
            soon = o.due_soon
            found.append(("entregas", str(len(soon)), _count(len(soon), "entrega en 7 días", "entregas en 7 días"),
                          f"{work_name(soon[0])}, {day_text(soon[0].promised_on)}" if soon else "Ninguna prometida"))
        for place, number, caption, extra in found:
            tile = Tile(lambda place=place: self._go(place), f"{number} {caption}. {extra}")
            tile.line(number, font=_big(16))
            tile.line(caption)
            tile.line(extra, small=True)
            self._figures.addWidget(tile, 1)
            self.figures[place] = tile

    def _show_works(self, o: Overview) -> None:
        self._clear(self._works)
        self.cards = []
        if o.works is None:
            return
        self.no_works.setVisible(not o.works)
        shown, total = o.works[:self.CARDS], len(o.works)
        self.works_title.setText("En el taller" + (f": los {len(shown)} más urgentes de {total}"
                                                   if total > len(shown) else ""))
        for i, w in enumerate(shown):
            card = self._card(w, w.is_late(o.today))
            self._works.addWidget(card, i // 2, i % 2)
            self.cards.append(card)
        for j in (0, 1):
            self._works.setColumnStretch(j, 1)

    def _card(self, w: WorkOrder, late: bool) -> Tile:
        done = ORDER.index(w.stage) + 1 if w.stage else len(ORDER)
        stage = f"{STAGES[w.stage or ORDER[-1]]}, fase {done} de {len(ORDER)}"
        when = ("Sin fecha de entrega" if not w.promised_on else
                f"Atrasado, era para el {day_text(w.promised_on)}" if late else f"Entrega el {day_text(w.promised_on)}")
        card = Tile(lambda: self._go("trabajo", w.id), f"{work_name(w)}, {w.customer_name}. {stage}. {when}", late)
        card.line(work_name(w), font=_big(11))
        card.line(w.customer_name)
        card.box.addWidget(Stages(done, late))
        card.line(stage, small=True)
        card.line(when, small=True)
        return card

    def _show_events(self, o: Overview) -> None:
        self._clear(self._today)
        self.events = []
        for i, e in enumerate(o.events):
            at, text = QLabel(f"<b>{e.at:%H:%M}</b>"), note(e.text())
            text.setTextFormat(Qt.TextFormat.PlainText)
            self._today.addWidget(at, i, 0, Qt.AlignmentFlag.AlignTop)
            self._today.addWidget(text, i, 1)
            self.events.append(text)
        if not o.events:
            empty = note("Aquí saldrá lo que se haga hoy: documentos emitidos, cobros, compras y trabajos.")
            empty.setProperty("role", "empty")
            self._today.addWidget(empty, 0, 0, 1, 2)

    @staticmethod
    def _clear(layout) -> None:
        while layout.count():
            w = layout.takeAt(0).widget()
            if w:
                w.hide()
                w.deleteLater()
