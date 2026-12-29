"""Cabecera de cada pantalla: título, resumen y, donde se pide, un atardecer dibujado."""
from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QLinearGradient, QPainter, QPainterPath
from PySide6.QtWidgets import QLabel, QVBoxLayout, QWidget

from . import theme


# altura de cada colina, de izquierda a derecha, en partes del dibujo desde abajo
HILLS = (("hill_far", (.10, .24, .20, .30, .20)), ("hill", (.05, .12, .16, .12, .13)),
         ("hill_near", (.03, .06, .04, .08, .03)))


def paint_sky(p: QPainter, w: float, h: float) -> None:
    sky = QLinearGradient(0, 0, 0, h)
    sky.setColorAt(0, theme.color("sky_top"))
    sky.setColorAt(.8, theme.color("sky"))
    p.fillRect(QRectF(0, 0, w, h), sky)


def paint_hills(p: QPainter, w: float, h: float) -> None:
    for name, heights in HILLS:
        step = w / (len(heights) - 1)
        points = [QPointF(i * step, h * (1 - y)) for i, y in enumerate(heights)]
        path = QPainterPath(points[0])
        for a, b in zip(points, points[1:]):
            path.cubicTo(QPointF(a.x() + step / 2, a.y()), QPointF(b.x() - step / 2, b.y()), b)
        path.lineTo(w, h)
        path.lineTo(0, h)
        p.fillPath(path, theme.color(name))


class Header(QWidget):
    SUNSET_HEIGHT = 88

    def __init__(self):
        super().__init__()
        self.title, self.summary = QLabel(), QLabel()
        self.title.setFont(theme.title_font())
        lay = QVBoxLayout(self)
        lay.setContentsMargins(11, 10, 11, 0)
        lay.setSpacing(0)
        lay.addWidget(self.title)
        lay.addWidget(self.summary)
        lay.addStretch()
        self._sunset = False

    def show_section(self, title: str, summary: str = "", sunset: bool = False) -> None:
        self.title.setText(title)
        self.set_summary(summary)
        self._sunset = sunset
        self.setFixedHeight(self.SUNSET_HEIGHT if sunset else self.layout().sizeHint().height())
        self.update()

    def set_summary(self, text: str) -> None:
        self.summary.setText(text)
        self.summary.setVisible(bool(text))

    def paintEvent(self, event) -> None:
        if not self._sunset:
            return
        w, h = self.width(), self.height()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        paint_sky(p, w, h)
        sun, center = theme.color("sun"), QPointF(w - 150, h * .85)
        for radius, alpha in ((86, 70), (72, 110), (58, 255)):
            sun.setAlpha(alpha)
            p.setBrush(sun)
            p.drawEllipse(center, radius, radius)
        paint_hills(p, w, h)
