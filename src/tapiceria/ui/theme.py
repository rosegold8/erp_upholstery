"""Aspecto del programa: colores con significado, letras y estilo común de los controles. Siempre en claro.

Ninguna pantalla escribe un color fijo: lo pide aquí por su significado (`theme.color("danger")`).
Los contrastes se comprueban en tests/unit/test_theme.py.
"""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QLibraryInfo, QLocale, Qt, QTranslator
from PySide6.QtGui import QBrush, QColor, QFont, QFontDatabase, QPalette
from PySide6.QtWidgets import QApplication, QTableWidgetItem

HERE = Path(__file__).parent
TOKENS = {
    "window": "#f1efe9", "surface": "#fffdf6", "sidebar": "#faf8f2", "raised": "#fff6dc",
    "border": "#bfa35c", "line": "#e4dcc6",
    "text": "#2d2a25", "muted": "#5f584b",
    "accent": "#ffd473", "accent_hover": "#ffc95f", "on_accent": "#2d2a25",
    "selection": "#fff0bd", "selected": "#ffd469", "header": "#ffe29a",
    "danger": "#8f3a10", "success": "#1b6e3c",
    "alert": "#fbdcb0", "on_alert": "#7f320c", "notice": "#fff3cd", "on_notice": "#5c4300",
    "neutral": "#e8e4d9", "done": "#dcecd8", "strip": "#35312a", "on_strip": "#fff6dc",
    "sky_top": "#e6e4dd", "sky": "#fbdf8f", "sun": "#fff0b8", "hill_far": "#e2934f", "hill": "#d67a3b",
    "hill_near": "#cc6432",
}
# etiquetas de estado: (fondo, texto)
CHIPS = {"draft": ("neutral", "muted"), "open": ("header", "text"), "done": ("done", "success"),
         "void": ("alert", "on_alert")}


def color(name: str) -> QColor:
    return QColor(TOKENS[name])


def title_font() -> QFont:
    return QFont("Outfit", 17, QFont.Weight.DemiBold)


def mark(item: QTableWidgetItem, kind: str) -> None:
    """Resalta una celda. El fondo y el texto cambian siempre juntos."""
    item.setBackground(QBrush(color(kind)))
    item.setForeground(QBrush(color(f"on_{kind}")))


def _palette() -> QPalette:
    p, r = QPalette(), QPalette.ColorRole
    for role, name in ((r.Window, "window"), (r.Base, "surface"), (r.AlternateBase, "window"), (r.Button, "raised"),
                       (r.ToolTipBase, "raised"), (r.WindowText, "text"), (r.Text, "text"), (r.ButtonText, "text"),
                       (r.ToolTipText, "text"), (r.PlaceholderText, "muted"), (r.Highlight, "selection"),
                       (r.HighlightedText, "text"), (r.Mid, "border"), (r.Link, "text")):
        p.setColor(role, color(name))
    for role in (r.WindowText, r.Text, r.ButtonText):
        p.setColor(QPalette.ColorGroup.Disabled, role, color("muted"))
    return p


_QSS = """
QPushButton, QToolButton {{ background: {surface}; border: 1px solid {border}; border-radius: 15px; padding: 0 14px;
    min-height: 28px; }}
QPushButton:hover, QToolButton:hover {{ background: {raised}; }}
QPushButton:pressed, QToolButton:pressed {{ background: {selection}; }}
QPushButton:focus, QToolButton:focus {{ border: 2px solid {text}; padding: 0 13px; min-height: 26px; }}
QPushButton:disabled, QToolButton:disabled {{ background: transparent; color: {muted}; border-color: {line}; }}
QPushButton[primary="true"], QToolButton[primary="true"], QDialog QPushButton:default {{
    background: {accent}; color: {on_accent}; font-weight: 600; }}
QPushButton[primary="true"]:hover, QToolButton[primary="true"]:hover, QDialog QPushButton:default:hover {{
    background: {accent_hover}; }}
QToolButton[primary="true"] {{ padding-right: 30px; }}
QToolButton::menu-button {{ width: 24px; border: none; }}
QToolButton::menu-arrow {{ image: url({chevron}); width: 10px; height: 10px; }}
QToolButton::menu-indicator {{ image: none; }}
QMenu {{ background: {surface}; border: 1px solid {border}; padding: 6px 0; }}
QMenu::item {{ padding: 7px 22px; }}
QMenu::item:selected {{ background: {selection}; color: {text}; }}
QMenu::separator {{ height: 1px; background: {line}; margin: 5px 0; }}
QLineEdit {{ background: {surface}; border: 1px solid {border}; border-radius: 8px; padding: 0 10px; min-height: 28px; }}
QLineEdit:focus {{ border: 2px solid {text}; padding: 0 9px; min-height: 26px; }}
QAbstractSpinBox QLineEdit, QComboBox QLineEdit {{ border: none; padding: 0; min-height: 0; background: transparent; }}
QAbstractSpinBox {{ min-height: 26px; }}
QDoubleSpinBox {{ background: {surface}; border: 1px solid {border}; border-radius: 8px; padding: 0 10px; min-height: 28px; }}
QDoubleSpinBox:focus {{ border: 2px solid {text}; padding: 0 9px; min-height: 26px; }}
QDoubleSpinBox:disabled {{ background: {window}; color: {muted}; border-color: {line}; }}
QTableWidget QAbstractSpinBox, QTableWidget QDoubleSpinBox:focus {{ min-height: 0; }}
QComboBox {{ background: {surface}; border: 1px solid {border}; border-radius: 8px; padding: 0 10px; min-height: 28px; }}
QComboBox:focus {{ border: 2px solid {text}; padding: 0 9px; min-height: 26px; }}
QComboBox:disabled, QLineEdit:disabled {{ background: {window}; color: {muted}; border-color: {line}; }}
QComboBox::drop-down {{ border: none; width: 26px; }}
QComboBox::down-arrow {{ image: url({chevron}); width: 10px; height: 10px; }}
QTableWidget {{ gridline-color: {line}; background: {surface}; border: 1px solid {line}; border-radius: 10px;
    selection-background-color: {selection}; selection-color: {text}; outline: 0; }}
QHeaderView {{ background: transparent; }}
QHeaderView::section {{ background: {header}; color: {text}; border: none; padding: 9px 6px; font-weight: 600; }}
QHeaderView[rounded="true"]::section:horizontal:first {{ border-top-left-radius: 9px; }}
QHeaderView::section:horizontal:last {{ border-top-right-radius: 9px; }}
QHeaderView[rounded="true"]::section:horizontal:only-one {{ border-top-left-radius: 9px; border-top-right-radius: 9px; }}
QHeaderView::section:vertical {{ background: {sidebar}; color: {muted}; padding: 0 6px; font-weight: 400; }}
QTableCornerButton::section {{ background: {header}; border: none; border-top-left-radius: 9px; }}
QWidget#sidebar, QListWidget#navigation {{ background: {sidebar}; border: none; outline: 0; }}
QListWidget#navigation::item {{ padding: 0 12px; margin: 1px 10px; border-radius: 8px; }}
QListWidget#navigation::item:hover:enabled {{ background: {raised}; }}
QListWidget#navigation::item:selected {{ background: {selected}; color: {text}; }}
QListWidget#navigation::item:disabled {{ color: {muted}; }}
QTabWidget::pane {{ border: 1px solid {line}; border-radius: 8px; top: -1px; }}
QTabBar::tab {{ background: transparent; color: {muted}; border: none; border-bottom: 3px solid transparent;
    padding: 7px 14px; }}
QTabBar::tab:selected {{ color: {text}; border-bottom-color: {accent}; font-weight: 600; }}
QTabBar::tab:hover, QTabBar::tab:focus {{ color: {text}; background: {raised}; }}
QLabel[role="notice"] {{ background: {notice}; color: {on_notice}; border: 1px solid {border}; border-radius: 8px;
    padding: 8px 10px; }}
QFrame[role="notice"], QFrame[role="alert"] {{ border: 1px solid {border}; border-radius: 10px; }}
QFrame[role="notice"] {{ background: {notice}; }}
QFrame[role="alert"] {{ background: {alert}; }}
QFrame[role="notice"] QLabel {{ color: {on_notice}; }}
QFrame[role="alert"] QLabel {{ color: {on_alert}; }}
QFrame[role="group"] {{ background: {sidebar}; border: 1px solid {line}; border-radius: 10px; }}
QFrame[role="total"] {{ background: {raised}; border: 1px solid {border}; border-radius: 10px; }}
QPlainTextEdit, QListWidget {{ background: {surface}; border: 1px solid {border}; border-radius: 8px; }}
QPlainTextEdit:focus, QListWidget:focus {{ border: 2px solid {text}; }}
QListWidget#navigation:focus {{ border: none; }}
QLabel[role="empty"] {{ color: {muted}; }}
QFrame#nextStep {{ background: {strip}; border-radius: 12px; }}
QFrame#nextStep QLabel {{ color: {on_strip}; }}
QFrame#nextStep QPushButton:focus {{ border-color: {on_strip}; }}
QPushButton#tile, QPushButton#lateTile {{ background: {surface}; border: 1px solid {line}; border-radius: 12px; padding: 0;
    text-align: left; }}
QPushButton#lateTile {{ background: {alert}; border-color: {border}; }}
QPushButton#tile:hover, QPushButton#lateTile:hover {{ background: {raised}; border-color: {border}; }}
QPushButton#tile:focus, QPushButton#lateTile:focus {{ border: 2px solid {text}; }}
QPushButton#tile QLabel[role="small"] {{ color: {muted}; }}
QPushButton#lateTile QLabel[role="small"] {{ color: {on_alert}; }}
QScrollArea#home, QWidget#homePage {{ background: {window}; border: none; }}
QLabel[role="error"] {{ color: {danger}; }}
"""


def translate(app: QApplication) -> bool:
    """Pone en español los botones propios de Qt (Guardar, Cancelar, Sí, No). False si falta la traducción."""
    translator = QTranslator(app)
    return (translator.load("qtbase_es", QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath))
            and app.installTranslator(translator))


def apply(app: QApplication) -> None:
    QLocale.setDefault(QLocale("es_ES"))      # importes y fechas se escriben igual en cualquier Windows
    app.styleHints().setColorScheme(Qt.ColorScheme.Light)      # también la barra de título, con Windows en oscuro
    app.setStyle("Fusion")                    # igual en Windows 10, Windows 11 y las pruebas
    for f in sorted((HERE / "fonts").glob("*.ttf")):
        QFontDatabase.addApplicationFont(str(f))
    font = QFont("Figtree", 10)
    font.setFeature(QFont.Tag("tnum"), 1)     # cifras del mismo ancho: los importes quedan en columna
    app.setFont(font)
    app.setPalette(_palette())
    app.setStyleSheet(_QSS.format(chevron=(HERE / "chevron.png").as_posix(), **TOKENS))
