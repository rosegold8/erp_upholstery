"""Tres propuestas de diseño para Tapicerías Perales.   python demo.py [patron|muestrario|hilo]
Teclas 1, 2 y 3: cambiar de propuesta. Ctrl+K: buscador de acciones. Todo son vectores: ni imágenes, ni navegador."""
import sys
from pathlib import Path

from PySide6.QtCore import QAbstractTableModel, QPointF, QRectF, Qt
from PySide6.QtGui import (QBrush, QColor, QFont, QFontDatabase, QFontMetricsF, QKeySequence, QPainter, QPainterPath, QPen,
                           QPixmap, QShortcut)
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QFrame, QHeaderView, QLineEdit, QListWidget, QStyle,
                               QStyledItemDelegate, QTableView, QVBoxLayout, QWidget)

from datos import ENCARGOS, FASES, SECCIONES, VENTAS, euros, plazo
from muebles import MUEBLES

L, R, C = Qt.AlignmentFlag.AlignLeft, Qt.AlignmentFlag.AlignRight, Qt.AlignmentFlag.AlignHCenter
TOTAL = sum(e.importe for e in ENCARGOS)
TEMAS = {
    "patron": dict(font="Instrument Sans", bg="#ffffff", ink="#10131f", soft="#5b6072", line="#d9dce6", acc="#1b3cff", on="#ffffff",
                   sel="#eef1ff", alert="#d4210b", panel="#ffffff"),
    "muestrario": dict(font="Familjen Grotesk", bg="#ffffff", ink="#1a1413", soft="#6a5f5c", line="#e4dedb", acc="#1a1413", on="#ffffff",
                       sel="#f3efec", alert="#b3261e", panel="#ffffff"),
    "hilo": dict(font="Hanken Grotesk", bg="#0c2f2e", ink="#eef5ef", soft="#9dbab3", line="#23504d", acc="#ff8466", on="#0c2f2e",
                 sel="#154341", alert="#ffb3a0", panel="#0f3837"),
}


def col(c, a=255):
    q = QColor(c)
    q.setAlpha(a)
    return q


def claro(c):
    q = QColor(c)
    return (q.red() * 299 + q.green() * 587 + q.blue() * 114) / 1000 > 140


def trama():
    """Textura de tejido: un cuadrito de 6 px que se repite. Se crea una vez."""
    pm = QPixmap(6, 6)
    pm.fill(Qt.GlobalColor.transparent)
    q = QPainter(pm)
    q.fillRect(0, 0, 3, 1, col("#ffffff", 26))
    q.fillRect(3, 3, 3, 1, col("#ffffff", 26))
    q.fillRect(4, 0, 1, 3, col("#000000", 22))
    q.fillRect(1, 3, 1, 3, col("#000000", 22))
    q.end()
    return QBrush(pm)


class Lienzo(QWidget):
    """Base: pinta solo cuando cambia algo y guarda las zonas donde se puede pulsar."""

    def __init__(self, app):
        super().__init__()
        self.app, self.zonas, self.sobre = app, [], None
        self.setMouseTracking(True)

    @property
    def t(self):
        return self.app.t

    @property
    def s(self):
        w = self.window()
        return max(.82, min(1.4, min(w.width() / 1600, w.height() / 900)))

    def fuente(self, px, peso=400):
        f = QFont(self.t["font"])
        f.setPixelSize(max(11, round(px * self.s)))
        f.setVariableAxis(QFont.Tag("wght"), peso)          # fuente variable: un solo fichero para todos los grosores
        return f

    def cabe(self, s, px, peso, w):
        """Tamaño de letra con el que el texto entra entero."""
        while px > 16 and QFontMetricsF(self.fuente(px, peso)).horizontalAdvance(s) > w:
            px -= 1
        return px

    def txt(self, q, s, x, y, px=15, peso=400, c=None, al=L, w=None):
        f = self.fuente(px, peso)
        m = QFontMetricsF(f)
        if w:
            s = m.elidedText(s, Qt.TextElideMode.ElideRight, w)
        a = m.horizontalAdvance(s)
        q.setFont(f)
        q.setPen(QColor(c or self.t["ink"]))
        q.drawText(QPointF(x - (a if al == R else a / 2 if al == C else 0), y), s)
        return a

    def zona(self, r, clave):
        self.zonas.append((r, clave))
        return self.sobre == clave

    def mouseMoveEvent(self, e):
        k = next((k for r, k in reversed(self.zonas) if r.contains(e.position())), None)
        if k != self.sobre:
            cambian = [r for r, z in self.zonas if z in (k, self.sobre)]
            self.sobre = k
            self.setCursor(Qt.CursorShape.PointingHandCursor if k else Qt.CursorShape.ArrowCursor)
            for r in cambian:                                  # solo se repinta lo que cambia
                self.update(r.toAlignedRect().adjusted(-6, -6, 6, 6))

    def leaveEvent(self, _):
        self.sobre = None
        self.update()

    def mousePressEvent(self, e):
        k = next((k for r, k in reversed(self.zonas) if r.contains(e.position())), None)
        if k:
            self.app.pulsar(k)

    def paintEvent(self, _):
        self.zonas = []
        q = QPainter(self)
        q.setRenderHint(QPainter.RenderHint.Antialiasing)
        q.fillRect(self.rect(), QColor(self.t["bg"]))
        self.pintar(q, self.width(), self.height(), self.s)

    # ---- dibujo de muebles
    def mueble(self, q, tipo, r, modo, color, grosor=1.5):
        q.save()
        k = min(r.width() / 200, r.height() / 160)
        q.translate(r.center().x() - 100 * k, r.center().y() - 84 * k)
        q.scale(k, k)
        for nombre, p, tono in MUEBLES[tipo]:
            if modo == "linea":
                pen = QPen(QColor(color), grosor / k)
                pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
                q.setPen(pen)
                q.setBrush(QColor(self.t["bg"]))
                q.drawPath(p)
                if tono >= 0 and k > .9:                      # costura
                    b = p.boundingRect()
                    m = 4
                    q.save()
                    q.translate(b.center())
                    q.scale((b.width() - 2 * m) / b.width(), (b.height() - 2 * m) / b.height())
                    q.translate(-b.center())
                    pen = QPen(col(color, 130), 1 / k)
                    pen.setDashPattern([4, 3])
                    q.setPen(pen)
                    q.setBrush(Qt.BrushStyle.NoBrush)
                    q.drawPath(p)
                    q.restore()
            else:
                base = QColor(color)
                if modo == "vivo":
                    base = base.lighter(100 + (12 if claro(color) else 30))
                f = QColor("#2a1d16") if tono < 0 else (base, base.lighter(112), base.darker(114))[tono]
                q.setPen(QPen(base.darker(135), .8) if tono >= 0 else Qt.PenStyle.NoPen)
                q.setBrush(f)
                q.drawPath(p)
        q.restore()

    def boton(self, q, s, x, y, clave, fuerte=False, px=15):
        """Botón alineado por su esquina izquierda. Devuelve el ancho."""
        m = QFontMetricsF(self.fuente(px, 600))
        w, h = m.horizontalAdvance(s) + 34 * self.s, 40 * self.s
        r = QRectF(x, y, w, h)
        on = self.zona(r, clave)
        rad = {"patron": 3, "muestrario": 0, "hilo": h / 2}[self.app.tema]
        q.setPen(Qt.PenStyle.NoPen if fuerte else QPen(QColor(self.t["ink"] if on else self.t["line"]), 1.2))
        q.setBrush(QColor(self.t["acc"]) if fuerte else Qt.BrushStyle.NoBrush)
        q.drawRoundedRect(r, rad, rad)
        self.txt(q, s, r.center().x(), r.center().y() + m.capHeight() / 2, px, 600, self.t["on"] if fuerte else self.t["ink"], C)
        return w


class Barra(Lienzo):
    """Navegación. Cinco secciones en lugar de dieciséis; el resto se alcanza con Ctrl+K."""

    def pintar(self, q, w, h, s):
        tema, t = self.app.tema, self.t
        g = 40 * s
        y = h / 2 + 6 * s
        a = self.txt(q, "Tapicerías Perales", g, y, 19, 700)
        x = g + a + 48 * s
        for i, n in enumerate(SECCIONES):
            act = i == self.app.seccion
            m = QFontMetricsF(self.fuente(16, 600 if act else 500)).horizontalAdvance(n)
            on = self.zona(QRectF(x - 14 * s, 0, m + 28 * s, h), ("sec", i))
            self.txt(q, n, x, y, 16, 600 if act else 500, t["ink"] if act or on else t["soft"])
            if act:
                pen = QPen(QColor(t["acc"]), 3 * s)
                if tema == "patron":
                    pen.setDashPattern([3, 1.6])
                pen.setCapStyle(Qt.PenCapStyle.FlatCap)
                q.setPen(pen)
                q.drawLine(QPointF(x, h - 2 * s), QPointF(x + m, h - 2 * s))
            x += m + 36 * s
        bw = min(330 * s, w - x - g)
        r = QRectF(w - g - bw, h / 2 - 19 * s, bw, 38 * s)
        on = self.zona(r, ("paleta", 0))
        rad = {"patron": 3, "muestrario": 0, "hilo": 19 * s}[tema]
        q.setPen(QPen(QColor(t["soft"] if on else t["line"]), 1.2))
        q.setBrush(QColor(t["panel"]))
        q.drawRoundedRect(r, rad, rad)
        self.txt(q, "Buscar o hacer algo", r.x() + 16 * s, y, 15, 400, t["soft"])
        self.txt(q, "Ctrl K", r.right() - 16 * s, y, 14, 600, t["soft"], R)
        if tema != "muestrario":
            q.setPen(QPen(QColor(t["line"]), 1))
            q.drawLine(0, h - 1, w, h - 1)


class Inicio(Lienzo):
    def pintar(self, q, w, h, s):
        getattr(self, "_" + self.app.tema)(q, w, h, s)

    def cotas(self, q, a, b, texto, lado, s):
        """Línea de cota de un plano: del punto a al b, con su medida."""
        c = self.t["acc"]
        q.setPen(QPen(QColor(c), 1.2))
        q.drawLine(a, b)
        v = abs(a.x() - b.x()) < 1
        for p in (a, b):
            d = QPointF(6 * s, 0) if v else QPointF(0, 6 * s)
            q.drawLine(p - d, p + d)
        m = (a + b) / 2
        if v:
            q.save()
            q.translate(m.x() - 12 * s, m.y())
            q.rotate(-90)
            self.txt(q, texto, 0, 0, 15, 600, c, C)
            q.restore()
        else:
            self.txt(q, texto, m.x(), m.y() + 24 * s, 15, 600, c, C)

    # ---------------------------------------------------------------- 1. Patrón
    def _patron(self, q, w, h, s):
        t, e, g = self.t, ENCARGOS[self.app.sel], 40 * s
        corte = w * .57
        # papel de patronaje: marcas de cruz cada 80 px
        pen = QPen(QColor(t["line"]), 1)
        q.setPen(pen)
        paso = 80 * s
        y = paso / 2
        while y < h:
            x = paso / 2 if 140 * s < y < h - 110 * s else corte
            while x < corte:
                q.drawLine(QPointF(x - 3, y), QPointF(x + 3, y))
                q.drawLine(QPointF(x, y - 3), QPointF(x, y + 3))
                x += paso
            y += paso
        self.txt(q, e.pieza, g, 84 * s, 58, 600, w=corte - 2 * g)
        self.txt(q, f"{e.cliente}. {e.tela}.", g, 118 * s, 19, 400, t["soft"])
        r = QRectF(g + 90 * s, 150 * s, corte - 2 * g - 120 * s, h - 340 * s)
        self.mueble(q, e.mueble, r, "linea", t["ink"], 2.2 * s)
        k = min(r.width() / 200, r.height() / 160)
        cx, cy = r.center().x() - 100 * k, r.center().y() - 84 * k
        bb = QRectF()
        for _, p, _t in MUEBLES[e.mueble]:
            bb = bb.united(p.boundingRect())
        bx, by, bw, bh = cx + bb.x() * k, cy + bb.y() * k, bb.width() * k, bb.height() * k
        self.cotas(q, QPointF(bx, by + bh + 22 * s), QPointF(bx + bw, by + bh + 22 * s),
                   f"{e.metros:g} m de tela".replace(".", ","), "b", s)
        self.cotas(q, QPointF(bx - 28 * s, by), QPointF(bx - 28 * s, by + bh), f"{e.horas:g} h de trabajo".replace(".", ","), "l", s)
        # fases como una costura
        y = h - 78 * s
        x0, x1 = g, corte - g
        n = len(FASES) - 1
        for i in range(n):
            a, b = x0 + (x1 - x0) * i / n, x0 + (x1 - x0) * (i + 1) / n
            pen = QPen(QColor(t["acc"] if i < e.fase else t["line"]), 3 * s)
            pen.setDashPattern([3, 1.8])
            pen.setCapStyle(Qt.PenCapStyle.FlatCap)
            q.setPen(pen)
            q.drawLine(QPointF(a, y), QPointF(b, y))
        for i, f in enumerate(FASES):
            x = x0 + (x1 - x0) * i / n
            act = i == e.fase
            q.setPen(QPen(QColor(t["acc"] if i <= e.fase else t["soft"]), 2 * s))
            q.setBrush(QColor(t["acc"] if act else t["bg"]))
            z = (8 if act else 5) * s
            q.drawEllipse(QPointF(x, y), z, z)
            self.txt(q, f, x, y + 34 * s, 15, 700 if act else 400, t["ink"] if act else t["soft"], L if i == 0 else R if i == n else C)
        # derecha: el resto de encargos
        q.fillRect(QRectF(corte, 0, w - corte, h), QColor(t["acc"]))
        x, d = corte + 44 * s, w - g
        self.txt(q, euros(TOTAL), x, 84 * s, 50, 600, t["on"])
        self.txt(q, "en siete encargos. Uno va con retraso.", x, 118 * s, 19, 400, "#d5dcff")
        top = 156 * s
        alto = min(116 * s, (h - top - 24 * s) / len(ENCARGOS))
        for i, o in enumerate(ENCARGOS):
            fila = QRectF(corte, top + i * alto, w - corte, alto)
            on = self.zona(fila, ("enc", i))
            act = i == self.app.sel
            if act:
                q.fillRect(fila, QColor(t["on"]))
            elif on:
                q.fillRect(fila, QColor("#3350ff"))
            c1, c2 = (t["ink"], t["soft"]) if act else (t["on"], "#d5dcff")
            m = fila.center().y()
            old = self.app.t
            self.app.t = dict(t, bg=t["on"] if act else ("#3350ff" if on else t["acc"]))
            self.mueble(q, o.mueble, QRectF(x - 6 * s, m - 28 * s, 70 * s, 56 * s), "linea", c1, 1.3)
            self.app.t = old
            self.txt(q, o.pieza, x + 84 * s, m - 3 * s, 19, 600, c1, w=d - x - 260 * s)
            self.txt(q, o.cliente, x + 84 * s, m + 21 * s, 15, 400, c2, w=d - x - 260 * s)
            self.txt(q, euros(o.importe), d, m - 3 * s, 17, 600, c1, R)
            tarde = o.dias < 0
            self.txt(q, plazo(o), d, m + 21 * s, 15, 700 if tarde else 400, (t["alert"] if act else t["on"]) if tarde else c2, R)

    # ---------------------------------------------------------------- 2. Muestrario
    def _muestrario(self, q, w, h, s):
        orden = sorted(range(len(ENCARGOS)), key=lambda i: -ENCARGOS[i].importe)
        filas = [orden[:2], orden[2:4], orden[4:]]
        # tres columnas; dentro, cada muestra ocupa según su importe
        cw = [sum(ENCARGOS[i].importe for i in f) ** .55 for f in filas]
        x = 0.0
        for f, c in zip(filas, cw):
            an = w * c / sum(cw)
            pesos = [ENCARGOS[i].importe ** .6 for i in f]
            y = 0.0
            for i, p in zip(f, pesos):
                al = h * p / sum(pesos)
                self._muestra(q, i, QRectF(x, y, an, al), s)
                y += al
            x += an

    def _muestra(self, q, i, r, s):
        e = ENCARGOS[i]
        on = self.zona(r, ("enc", i))
        base = QColor(e.color)
        q.save()
        q.setClipRect(r)
        q.fillRect(r, base.lighter(106) if on else base)
        q.fillRect(r, self.app.trama)
        # el mueble, grande y recortado por el borde
        k = max(r.width() * .74, 220 * s)
        alto = min(k * .8, r.height() * .84)
        self.mueble(q, e.mueble, QRectF(r.right() - k * 1.04, r.bottom() - alto - 4 * s, k, alto), "vivo", e.color)
        c = "#1a1413" if claro(e.color) else "#ffffff"
        x, y = r.x() + 28 * s, r.y()
        g = r.height() > 330 * s
        px = self.cabe(e.pieza, 46 if g else 30, 700, r.width() - 56 * s)
        self.txt(q, e.pieza, x, y + (62 if g else 46) * s, px, 700, c, w=r.width() - 56 * s)
        self.txt(q, e.cliente, x, y + (92 if g else 72) * s, 18, 500, c, w=r.width() - 56 * s)
        yb = r.bottom() - 26 * s
        self.txt(q, FASES[e.fase], x, yb - 25 * s, 19, 700, c)
        if e.dias < 0:
            m = QFontMetricsF(self.fuente(16, 700)).horizontalAdvance(plazo(e))
            q.fillRect(QRectF(x - 8 * s, yb - 17 * s, m + 16 * s, 25 * s), QColor("#ffffff"))
            self.txt(q, plazo(e), x, yb, 16, 700, self.t["alert"])
        else:
            self.txt(q, plazo(e), x, yb, 16, 500, c)
        # siete puntadas: por dónde va
        for n in range(7):
            q.fillRect(QRectF(x + n * 15 * s, yb - 60 * s, 11 * s, 4 * s), col(c, 255 if n <= e.fase else 80))
        if on:
            q.setPen(QPen(QColor(c), 3 * s))
            q.setBrush(Qt.BrushStyle.NoBrush)
            q.drawRect(r.adjusted(8, 8, -8, -8))
        q.restore()

    # ---------------------------------------------------------------- 3. Hilo
    def _hilo(self, q, w, h, s):
        t, g = self.t, 40 * s
        self.txt(q, "Hoy se entrega la descalzadora", g, 92 * s, 54, 300)
        self.txt(q, "La chaise longue lleva cinco días de retraso y está en acabado.", g, 128 * s, 19, 400, t["soft"])
        y0, y1 = 190 * s, h - 210 * s
        n = len(FASES)
        cw = (w - 2 * g) / n
        por = {f: [i for i, e in enumerate(ENCARGOS) if e.fase == f] for f in range(n)}
        alt = [.66, .30, .62, .24, .58, .34, .60]
        pts = [QPointF(g + cw * (f + .5), y0 + (y1 - y0) * alt[f]) for f in range(n)]
        for f in range(n):
            x = g + cw * (f + .5)
            q.setPen(QPen(QColor(t["line"]), 1))
            q.drawLine(QPointF(x, y0 + 14 * s), QPointF(x, y1 + 6 * s))
            self.txt(q, FASES[f], x, y0, 17, 600, t["ink"] if por[f] else t["soft"], C)
        hilo = QPainterPath(QPointF(-20, pts[0].y() + 70 * s))
        ant = QPointF(-20, pts[0].y() + 70 * s)
        for p in pts + [QPointF(w + 20, pts[-1].y() - 80 * s)]:
            d = (p.x() - ant.x()) / 2
            hilo.cubicTo(ant.x() + d, ant.y(), p.x() - d, p.y(), p.x(), p.y())
            ant = p
        q.setBrush(Qt.BrushStyle.NoBrush)
        pen = QPen(QColor(t["acc"]), 5 * s)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        q.setPen(pen)
        q.drawPath(hilo)
        for f, p in enumerate(pts):
            for i in por[f]:
                e = ENCARGOS[i]
                rad = 58 * s
                on = self.zona(QRectF(p.x() - cw / 2, p.y() - rad, cw, rad * 2 + 74 * s), ("enc", i))
                act = i == self.app.sel
                q.setPen(QPen(QColor(t["acc"] if act else t["bg"]), (5 if act else 7) * s))
                q.setBrush(QColor(t["ink"] if act or on else "#dfeae3"))
                q.drawEllipse(p, rad, rad)
                self.mueble(q, e.mueble, QRectF(p.x() - 42 * s, p.y() - 34 * s, 84 * s, 68 * s), "lleno", e.color)
                # el texto va sobre el fondo, así el hilo no lo cruza
                m = max(QFontMetricsF(self.fuente(17, 600)).horizontalAdvance(e.pieza), 100 * s)
                q.fillRect(QRectF(p.x() - min(m, cw - 8) / 2 - 4, p.y() + rad + 9 * s, min(m, cw - 8) + 8, 52 * s), QColor(t["bg"]))
                self.txt(q, e.pieza, p.x(), p.y() + rad + 28 * s, 17, 600, None, C, cw - 10 * s)
                self.txt(q, plazo(e), p.x(), p.y() + rad + 51 * s, 15, 700 if e.dias < 0 else 400, t["alert"] if e.dias < 0 else t["soft"], C)
        # abajo: el encargo elegido, en una línea
        e = ENCARGOS[self.app.sel]
        yb = h - 150 * s
        q.fillRect(QRectF(0, yb, w, h - yb), QColor(t["panel"]))
        self.txt(q, e.pieza, g, yb + 62 * s, 32, 500)
        self.txt(q, f"{e.cliente}, {e.id}", g, yb + 94 * s, 17, 400, t["soft"])
        x = g + max(360 * s, w * .27)
        for a, b in ((e.tela, "Tela"), (f"{e.metros:g} m".replace(".", ","), "Gastados"), (f"{e.horas:g} h".replace(".", ","), "Trabajadas"),
                     (euros(e.importe), "Precio sin IVA")):
            an = self.txt(q, a, x, yb + 62 * s, 24, 500)
            self.txt(q, b, x, yb + 94 * s, 15, 400, t["soft"])
            x += max(an, 90 * s) + 50 * s
        m = QFontMetricsF(self.fuente(15, 600)).horizontalAdvance("Terminar fase") + 34 * s
        self.boton(q, "Terminar fase", w - g - m, yb + 52 * s, ("nada", 0), True)


class Modelo(QAbstractTableModel):
    COLS = ("Número", "Documento", "Encargo", "Fecha", "Total", "Estado")

    def rowCount(self, _=None):
        return len(VENTAS)

    def columnCount(self, _=None):
        return len(self.COLS)

    def data(self, ix, rol=Qt.ItemDataRole.DisplayRole):
        v = VENTAS[ix.row()]
        if rol == Qt.ItemDataRole.DisplayRole:
            e = ENCARGOS[v[3]]
            return (v[0], v[1], f"{e.cliente}\n{e.pieza}", v[2], euros(v[4]), v[5])[ix.column()]

    def headerData(self, i, o, rol=Qt.ItemDataRole.DisplayRole):
        if o == Qt.Orientation.Horizontal and rol == Qt.ItemDataRole.DisplayRole:
            return self.COLS[i]
        if o == Qt.Orientation.Horizontal and rol == Qt.ItemDataRole.TextAlignmentRole and i == 4:
            return int(R | Qt.AlignmentFlag.AlignVCenter)


class Fila(QStyledItemDelegate):
    def __init__(self, v):
        super().__init__(v)
        self.v = v

    def paint(self, q, op, ix):
        v, t, s, tema = self.v, self.v.t, self.v.s, self.v.app.tema
        r, c = QRectF(op.rect), ix.column()
        q.save()
        q.setRenderHint(QPainter.RenderHint.Antialiasing)
        sel = bool(op.state & QStyle.StateFlag.State_Selected)
        if sel:
            q.fillRect(r, QColor(t["sel"]))
        q.setPen(QPen(QColor(t["line"]), 1))
        q.drawLine(r.bottomLeft(), r.bottomRight())
        x, m, d = r.x() + 12 * s, r.center().y() + 5 * s, ix.data()
        e = ENCARGOS[VENTAS[ix.row()][3]]
        if c == 2:
            a, b = d.split("\n")
            if tema == "muestrario":
                z = QRectF(x, r.y(), 46 * s, r.height() - 1)
                q.fillRect(z, QColor(e.color))
                q.fillRect(z, v.app.trama)
                x += 62 * s
            elif tema == "hilo":
                q.setPen(Qt.PenStyle.NoPen)
                q.setBrush(QColor(e.color).lighter(125))
                q.drawEllipse(QPointF(x + 7 * s, m - 5 * s), 7 * s, 7 * s)
                x += 28 * s
            v.txt(q, a, x, m - 10 * s, 16, 600, w=r.right() - x - 8)
            v.txt(q, b, x, m + 11 * s, 14, 400, t["soft"], w=r.right() - x - 8)
        elif c == 4:
            v.txt(q, d, r.right() - 16 * s, m, 16, 600, al=R)
        elif c == 5:
            malo = d in ("Atrasado", "Pendiente")
            v.txt(q, d, x + 8 * s, m, 15, 700 if malo else 500, t["alert"] if malo else t["ink"])
        else:
            v.txt(q, d, x, m, 15, 600 if c == 0 else 400, None if c < 2 else t["soft"], w=r.width() - 14 * s)
        q.restore()


class Ventas(Lienzo):
    def __init__(self, app):
        super().__init__(app)
        self.tabla = v = QTableView(self)
        v.setModel(Modelo(v))
        v.setItemDelegate(Fila(self))
        v.verticalHeader().hide()
        v.setShowGrid(False)
        v.setFrameShape(QFrame.Shape.NoFrame)
        v.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        v.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        v.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        v.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        v.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        v.horizontalHeader().setHighlightSections(False)
        v.selectRow(2)
        v.selectionModel().selectionChanged.connect(lambda *_: self.update())

    def estilo(self):
        t, s = self.t, self.s
        f = self.fuente(14, 500)
        self.tabla.setStyleSheet(
            f"QTableView{{background:{t['bg']};outline:0}} QHeaderView{{background:{t['bg']}}}"
            f"QHeaderView::section{{background:{t['bg']};color:{t['soft']};border:0;border-bottom:1px solid {t['soft']};padding:0 {round(12 * s)}px}}"
            "QScrollBar:vertical{width:8px;background:transparent}QScrollBar::add-line,QScrollBar::sub-line{height:0}"
            f"QScrollBar::handle{{background:{t['line']};min-height:40px;border-radius:4px}}")
        h = self.tabla.horizontalHeader()
        h.setFont(f)
        h.setFixedHeight(round(40 * s))
        h.setDefaultAlignment(L | Qt.AlignmentFlag.AlignVCenter)
        self.tabla.verticalHeader().setDefaultSectionSize(round(58 * s))
        for i, a in ((0, 146), (1, 126), (3, 90), (4, 130), (5, 124)):
            self.tabla.setColumnWidth(i, round(a * s))
        g = 40 * s
        self.tabla.setGeometry(round(g - 12 * s), round(176 * s), round(self.corte - 2 * g + 24 * s), round(self.height() - 176 * s))

    @property
    def corte(self):
        return self.width() * .645

    def resizeEvent(self, _):
        self.estilo()

    def pintar(self, q, w, h, s):
        t, g, x0, tema = self.t, 40 * s, self.corte, self.app.tema
        self.txt(q, "Ventas", g, 78 * s, 50, 300 if tema == "hilo" else 600)
        x = g
        for i, n in enumerate(("Todo", "Presupuestos", "Pedidos", "Facturas")):
            on = self.zona(QRectF(x - 6, 104 * s, 120 * s, 44 * s), ("nada", i + 1))
            a = self.txt(q, n, x, 134 * s, 16, 700 if i == 0 else 400, t["ink"] if i == 0 or on else t["soft"])
            x += a + 30 * s
        m = QFontMetricsF(self.fuente(15, 600)).horizontalAdvance("Nuevo presupuesto") + 34 * s
        self.boton(q, "Nuevo presupuesto", x0 - g - m, 44 * s, ("nada", 9), True)
        ix = self.tabla.selectionModel().selectedRows()
        v = VENTAS[ix[0].row() if ix else 0]
        e = ENCARGOS[v[3]]
        panel = QRectF(x0, 0, w - x0, h)
        alto = h * .40
        px, d = x0 + 44 * s, w - g
        if tema == "muestrario":
            z = QRectF(x0, 0, w - x0, alto)
            q.fillRect(z, QColor(e.color))
            q.fillRect(z, self.app.trama)
            self.mueble(q, e.mueble, z.adjusted(40 * s, 24 * s, -40 * s, -10 * s), "vivo", e.color)
        elif tema == "patron":
            q.fillRect(QRectF(x0, 0, w - x0, alto), QColor(t["acc"]))
            old = self.app.t
            self.app.t = dict(t, bg=t["acc"])
            self.mueble(q, e.mueble, QRectF(x0, 0, w - x0, alto).adjusted(50 * s, 30 * s, -50 * s, -16 * s), "linea", "#ffffff", 2 * s)
            self.app.t = old
            q.setPen(QPen(QColor(t["line"]), 1))
            q.drawLine(QPointF(x0, alto), QPointF(x0, h))
        else:
            q.fillRect(panel, QColor(t["panel"]))
            c = QPointF(x0 + (w - x0) / 2, alto * .54)
            q.setPen(Qt.PenStyle.NoPen)
            q.setBrush(QColor("#dfeae3"))
            q.drawEllipse(c, alto * .40, alto * .40)
            self.mueble(q, e.mueble, QRectF(c.x() - alto * .31, c.y() - alto * .26, alto * .62, alto * .52), "lleno", e.color)
        y = alto + 52 * s
        self.txt(q, e.pieza, px, y, 30, 500 if tema == "hilo" else 600, w=d - px)
        self.txt(q, f"{e.cliente}. {v[0]}", px, y + 28 * s, 16, 400, t["soft"], w=d - px)
        pasos = [("Presupuesto aceptado", e.importe * 1.21), ("Adelanto del 60 %", e.importe * 1.21 * .6),
                 ("Trabajo terminado" if e.fase == 6 else f"En el taller: {FASES[e.fase].lower()}", None), ("Factura final", e.importe * 1.21 * .4)]
        hechos = 4 if e.fase == 6 else 1 if v[3] in (1, 3, 5) else 2
        y += 78 * s
        dy = min(52 * s, (h - y - 90 * s) / 4)
        for i, (n, imp) in enumerate(pasos):
            yy = y + i * dy
            if i < 3:
                pen = QPen(QColor(t["acc"] if i < hechos else t["line"]), 3 * s)
                pen.setCapStyle(Qt.PenCapStyle.FlatCap)
                if tema == "patron":
                    pen.setDashPattern([2.4, 1.6])
                q.setPen(pen)
                q.drawLine(QPointF(px + 7 * s, yy), QPointF(px + 7 * s, yy + dy))
            q.setPen(QPen(QColor(t["acc"] if i <= hechos else t["soft"]), 2 * s))
            q.setBrush(QColor(t["acc"] if i < hechos else t["panel"]))
            q.drawEllipse(QPointF(px + 7 * s, yy), 7 * s, 7 * s)
            self.txt(q, n, px + 32 * s, yy + 5 * s, 16, 600 if i == hechos else 400, t["ink"] if i <= hechos else t["soft"])
            if imp:
                self.txt(q, euros(round(imp + 1e-9, 2)), d, yy + 5 * s, 16, 600, t["ink"] if i <= hechos else t["soft"], R)
        yb = h - 64 * s
        a = self.boton(q, "Emitir factura", px, yb, ("nada", 11), True)
        self.boton(q, "Ver PDF", px + a + 12 * s, yb, ("nada", 12))


class Paleta(QFrame):
    """Ctrl+K: escribir lo que se quiere hacer."""
    ACC = (["Nuevo presupuesto", "Registrar un cobro", "Cortar tela de un rollo", "Terminar la fase de un encargo", "Hacer copia de seguridad"] +
           [f"Ir a {x}" for x in SECCIONES] + [f"Abrir {e.pieza}, {e.cliente}" for e in ENCARGOS])

    def __init__(self, app):
        super().__init__(app)
        self.app = app
        self.campo, self.lista = QLineEdit(), QListWidget()
        self.campo.setPlaceholderText("¿Qué quiere hacer?")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(8, 8, 8, 8)
        lay.addWidget(self.campo)
        lay.addWidget(self.lista)
        self.campo.textChanged.connect(self.filtrar)
        self.campo.returnPressed.connect(self.hacer)
        self.lista.itemClicked.connect(lambda _: self.hacer())
        QShortcut(QKeySequence("Esc"), self, activated=self.hide)
        self.hide()

    def filtrar(self, s=""):
        self.lista.clear()
        self.lista.addItems([a for a in self.ACC if all(p in a.lower() for p in s.lower().split())][:8])
        self.lista.setCurrentRow(0)

    def abrir(self):
        t, s = self.app.t, self.app.inicio.s
        self.setStyleSheet(f"Paleta{{background:{t['panel']};border:1.5px solid {t['ink']}}}"
                           f"QLineEdit{{border:0;background:transparent;color:{t['ink']};padding:{round(14 * s)}px}}"
                           f"QListWidget{{border:0;background:transparent;color:{t['ink']};outline:0}}"
                           f"QListWidget::item{{padding:{round(10 * s)}px {round(14 * s)}px}}"
                           f"QListWidget::item:selected{{background:{t['acc']};color:{t['on']}}}")
        self.campo.setFont(self.app.inicio.fuente(24, 500))
        self.lista.setFont(self.app.inicio.fuente(16, 500))
        w = round(660 * s)
        self.setGeometry((self.app.width() - w) // 2, round(130 * s), w, round(440 * s))
        self.campo.clear()
        self.filtrar()
        self.show()
        self.raise_()
        self.campo.setFocus()

    def hacer(self):
        it = self.lista.currentItem()
        s = it.text() if it else ""
        self.hide()
        if s.startswith("Ir a "):
            self.app.pulsar(("sec", SECCIONES.index(s[5:])))
        for i, e in enumerate(ENCARGOS):
            if s.startswith(f"Abrir {e.pieza},"):
                self.app.pulsar(("sec", 0))
                self.app.pulsar(("enc", i))


class Demo(QWidget):
    def __init__(self, tema="patron"):
        super().__init__()
        self.setWindowTitle("Tapicerías Perales")
        self.setMinimumSize(1180, 680)
        self.trama, self.seccion, self.sel = trama(), 0, 0
        self.tema, self.t = tema, TEMAS[tema]
        self.barra, self.inicio, self.ventas = Barra(self), Inicio(self), Ventas(self)
        for w in (self.barra, self.inicio, self.ventas):
            w.setParent(self)
        self.paleta = Paleta(self)
        for i, n in enumerate(TEMAS):
            QShortcut(QKeySequence(str(i + 1)), self, activated=lambda n=n: self.cambiar(n))
        QShortcut(QKeySequence("Ctrl+K"), self, activated=self.paleta.abrir)
        self.resize(1600, 900)
        self.pulsar(("sec", 0))

    def cambiar(self, tema):
        self.tema, self.t = tema, TEMAS[tema]
        self.ventas.estilo()
        for w in (self.barra, self.inicio, self.ventas, self.ventas.tabla.viewport()):
            w.update()

    def pulsar(self, k):
        if k[0] == "paleta":
            return self.paleta.abrir()
        if k[0] == "sec" and k[1] < 2:                     # las demás secciones no están en la demostración
            self.seccion = k[1]
            self.inicio.setVisible(k[1] == 0)
            self.ventas.setVisible(k[1] == 1)
        if k[0] == "enc":
            self.sel = k[1]
        self.barra.update()
        self.inicio.update()

    def resizeEvent(self, _):
        b = round(72 * self.inicio.s)
        self.barra.setGeometry(0, 0, self.width(), b)
        for w in (self.inicio, self.ventas):
            w.setGeometry(0, b, self.width(), self.height() - b)
        self.ventas.estilo()


def preparar():
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    for f in (Path(__file__).parent / "fuentes").glob("*.ttf"):
        QFontDatabase.addApplicationFont(str(f))
    return app


if __name__ == "__main__":
    app = preparar()
    d = Demo(next((a for a in sys.argv[1:] if a in TEMAS), "patron"))
    d.show()
    sys.exit(app.exec())
