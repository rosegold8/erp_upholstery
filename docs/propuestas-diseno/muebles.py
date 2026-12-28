"""Siluetas de muebles dibujadas con vectores en una caja de 200 x 160. No hay imágenes que cargar."""
from PySide6.QtCore import QPointF, QRectF
from PySide6.QtGui import QPainterPath


def rr(x, y, w, h, r=6):
    p = QPainterPath()
    p.addRoundedRect(QRectF(x, y, w, h), r, r)
    return p


def poly(*pts):
    p = QPainterPath(QPointF(*pts[0]))
    for a in pts[1:]:
        p.lineTo(*a) if len(a) == 2 else p.cubicTo(*a)
    p.closeSubpath()
    return p


def legs(*xs, y=136, h=16, lean=3):
    return [("pata", poly((x - 3, y), (x + 3, y), (x + 1.5 + (lean if x > 100 else -lean), y + h),
                          (x - 1.5 + (lean if x > 100 else -lean), y + h)), -1) for x in xs]


def _butaca():
    back = poly((56, 112), (52, 70, 50, 46, 56, 28), (66, 14, 134, 14, 144, 28), (150, 46, 148, 70, 144, 112))
    left = poly((56, 28), (42, 34, 38, 50, 40, 88), (56, 92), (54, 70, 52, 48, 56, 28))
    right = poly((144, 28), (158, 34, 162, 50, 160, 88), (144, 92), (146, 70, 148, 48, 144, 28))
    return legs(42, 158) + [("respaldo", back, 0), ("oreja", left, 1), ("oreja", right, 2),
                            ("base", rr(50, 112, 100, 26, 5), 2), ("asiento", rr(54, 94, 92, 24, 9), 1),
                            ("brazo", rr(30, 80, 28, 58, 11), 0), ("brazo", rr(142, 80, 28, 58, 11), 2)]


def _sofa():
    out = legs(24, 176) + [("respaldo", rr(18, 48, 164, 60, 12), 2)]
    out += [("cojin", rr(26 + i * 50, 54, 48, 48, 9), i % 2) for i in range(3)]
    out += [("base", rr(18, 114, 164, 24, 5), 2)]
    out += [("asiento", rr(26 + i * 50, 96, 48, 24, 7), 1 - i % 2) for i in range(3)]
    return out + [("brazo", rr(6, 74, 24, 64, 11), 0), ("brazo", rr(170, 74, 24, 64, 11), 2)]


def _silla():
    return legs(72, 128, y=104, h=48, lean=4) + [("poste", rr(74, 60, 5, 36, 2), -1), ("poste", rr(121, 60, 5, 36, 2), -1),
        ("respaldo", rr(66, 16, 68, 56, 18), 0), ("asiento", rr(60, 88, 80, 20, 9), 1)]


def _cabecero():
    out = legs(24, 176, y=126, h=26, lean=0)
    return out + [("canal", rr(12 + i * 22, 34 - (6 - abs(i - 3.5)) * 3, 22, 96 + (6 - abs(i - 3.5)) * 3, 10), i % 3) for i in range(8)]


def _chaise():
    body = poly((14, 116), (12, 80, 14, 40, 30, 34), (48, 30, 54, 60, 72, 78), (92, 94, 150, 90, 184, 94), (192, 96, 192, 112, 186, 118))
    return legs(30, 172, y=134) + [("respaldo", body, 0), ("base", rr(16, 114, 170, 22, 6), 2),
                                  ("rulo", rr(26, 66, 34, 16, 8), 1)]


def _banco():
    out = legs(18, 100, 182, y=126, h=26)
    out += [("respaldo", rr(8 + i * 46, 46, 46, 56, 6), i % 2) for i in range(4)]
    return out + [("asiento", rr(4, 100, 192, 28, 8), 1)]


def _descalzadora():
    back = poly((46, 104), (40, 40, 66, 26, 100, 26), (134, 26, 160, 40, 154, 104))
    return legs(60, 140) + [("respaldo", back, 0), ("asiento", rr(42, 90, 116, 28, 14), 1), ("base", rr(48, 114, 104, 24, 5), 2)]


MUEBLES = {k: f() for k, f in {"butaca": _butaca, "sofa": _sofa, "silla": _silla, "cabecero": _cabecero,
                               "chaise": _chaise, "banco": _banco, "descalzadora": _descalzadora}.items()}
