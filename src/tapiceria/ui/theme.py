"""Aspecto del programa: colores con significado, en claro y en oscuro, y estilo común de los controles.

Ninguna pantalla escribe un color fijo: lo pide aquí por su significado (`theme.color("danger")`), porque el mismo
rojo no se lee sobre blanco y sobre negro. Los contrastes se comprueban en tests/unit/test_theme.py.
"""
from __future__ import annotations

from PySide6.QtCore import QLibraryInfo, Qt, QTranslator
from PySide6.QtGui import QBrush, QColor, QPalette
from PySide6.QtWidgets import QApplication, QTableWidgetItem

LIGHT = {
    "window": "#f7f4ec", "surface": "#ffffff", "raised": "#efe9db", "border": "#cfc6b2",
    "text": "#24211c", "muted": "#665f52",
    "accent": "#ffc95f", "on_accent": "#24211c", "selection": "#ffe5ad",
    "danger": "#b00020", "success": "#1b6e3c",
    "alert": "#fde3e1", "on_alert": "#7a0c18", "notice": "#fff3cd", "on_notice": "#5c4300",
}
DARK = {
    "window": "#1d1c1a", "surface": "#282624", "raised": "#35322e", "border": "#4d4842",
    "text": "#f3f0ea", "muted": "#b8b0a4",
    "accent": "#ffc95f", "on_accent": "#24211c", "selection": "#5a4a25",
    "danger": "#ff9a94", "success": "#7dd3a0",
    "alert": "#54282a", "on_alert": "#ffdcd9", "notice": "#463a18", "on_notice": "#ffe6a8",
}
_current = LIGHT


def color(name: str) -> QColor:
    return QColor(_current[name])


def mark(item: QTableWidgetItem, kind: str) -> None:
    """Resalta una celda. El fondo y el texto cambian siempre juntos."""
    item.setBackground(QBrush(color(kind)))
    item.setForeground(QBrush(color(f"on_{kind}")))


def _palette(t: dict[str, str]) -> QPalette:
    p, r = QPalette(), QPalette.ColorRole
    for role, name in ((r.Window, "window"), (r.Base, "surface"), (r.AlternateBase, "window"), (r.Button, "raised"),
                       (r.ToolTipBase, "raised"), (r.WindowText, "text"), (r.Text, "text"), (r.ButtonText, "text"),
                       (r.ToolTipText, "text"), (r.PlaceholderText, "muted"), (r.Highlight, "selection"),
                       (r.HighlightedText, "text"), (r.Mid, "border"), (r.Link, "text")):
        p.setColor(role, QColor(t[name]))
    for role in (r.WindowText, r.Text, r.ButtonText):
        p.setColor(QPalette.ColorGroup.Disabled, role, QColor(t["muted"]))
    return p


_QSS = """
QPushButton, QToolButton {{ background: {raised}; border: 1px solid {border}; border-radius: 4px; padding: 5px 9px; }}
QPushButton:hover, QToolButton:hover {{ border-color: {muted}; }}
QPushButton:focus, QToolButton:focus {{ border: 2px solid {accent}; padding: 4px 8px; }}
QPushButton:disabled, QToolButton:disabled {{ background: transparent; color: {muted}; }}
QPushButton[primary="true"], QToolButton[primary="true"], QDialog QPushButton:default {{
    background: {accent}; color: {on_accent}; border-color: {accent}; font-weight: 600; }}
QPushButton[primary="true"]:focus, QToolButton[primary="true"]:focus {{ border-color: {text}; }}
QToolButton[primary="true"] {{ padding-right: 26px; }}
QToolButton::menu-button {{ width: 20px; border: none; }}
QToolButton::menu-indicator {{ image: none; }}
QLineEdit {{ background: {surface}; border: 1px solid {border}; border-radius: 4px; padding: 5px 8px; }}
QLineEdit:focus {{ border-color: {accent}; }}
QHeaderView::section {{ background: {raised}; color: {text}; border: none; border-bottom: 1px solid {border};
    padding: 6px 4px; font-weight: 600; }}
QTableWidget {{ border: 1px solid {border}; gridline-color: {raised}; }}
QListWidget#navigation {{ background: {surface}; border: none; border-right: 1px solid {border}; padding: 4px 0; outline: 0; }}
QListWidget#navigation::item {{ padding: 0 10px 0 16px; border-left: 3px solid transparent; }}
QListWidget#navigation::item:hover:enabled {{ background: {raised}; }}
QListWidget#navigation::item:selected {{ background: {selection}; color: {text}; border-left: 3px solid {accent}; }}
QListWidget#navigation::item:disabled {{ color: {muted}; padding: 12px 10px 0 8px; }}
QTabWidget::pane {{ border: 1px solid {border}; top: -1px; }}
QTabBar::tab {{ background: {window}; color: {muted}; border: 1px solid {border}; padding: 6px 12px; margin-right: 2px; }}
QTabBar::tab:selected {{ color: {text}; border-bottom: 2px solid {accent}; font-weight: 600; }}
QTabBar::tab:hover, QTabBar::tab:focus {{ color: {text}; background: {raised}; }}
QLabel[role="notice"] {{ background: {notice}; color: {on_notice}; border: 1px solid {border}; padding: 6px; }}
QLabel[role="error"] {{ color: {danger}; }}
"""


def translate(app: QApplication) -> bool:
    """Pone en español los botones propios de Qt (Guardar, Cancelar, Sí, No). False si falta la traducción."""
    translator = QTranslator(app)
    return (translator.load("qtbase_es", QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath))
            and app.installTranslator(translator))


def apply(app: QApplication, scheme: str | None = None) -> None:
    """Aplica el tema. Sin `scheme` ("light" o "dark"), sigue el modo claro u oscuro de Windows."""
    global _current
    if scheme is None:
        if not app.property("themed"):
            app.setProperty("themed", True)
            app.styleHints().colorSchemeChanged.connect(lambda _: apply(app))
        scheme = "dark" if app.styleHints().colorScheme() == Qt.ColorScheme.Dark else "light"
    _current = DARK if scheme == "dark" else LIGHT
    app.setStyle("Fusion")                    # igual en Windows 10, Windows 11 y las pruebas
    app.setPalette(_palette(_current))
    app.setStyleSheet(_QSS.format(**_current))
