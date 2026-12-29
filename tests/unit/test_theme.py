"""INT-02: todo texto se lee (WCAG AA: 4,5 a 1), siempre en claro, y ninguna pantalla escribe colores fijos."""
import os
import re
from pathlib import Path
from types import SimpleNamespace

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6.QtWidgets")
from PySide6.QtWidgets import QTableWidgetItem  # noqa: E402

from tapiceria.ui import theme

UI = Path(theme.__file__).parent
PAIRS = [(fg, bg) for fg in ("text", "muted", "danger", "success") for bg in ("window", "surface")]
PAIRS += [("text", "raised"), ("text", "selection"), ("on_accent", "accent"), ("on_alert", "alert"),
          ("on_notice", "notice"), ("text", "sidebar"), ("muted", "sidebar"), ("text", "selected"),
          ("text", "header"), ("on_strip", "strip"), ("text", "sky_top"), ("text", "sky")]
PAIRS += [(fg, bg) for bg, fg in theme.CHIPS.values()]


def luminance(color: str) -> float:
    parts = [int(color[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    r, g, b = (c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in parts)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast(a: str, b: str) -> float:
    hi, lo = sorted((luminance(a), luminance(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


@pytest.fixture
def app():
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    yield app
    app.setStyleSheet("")


@pytest.mark.parametrize("fg,bg", PAIRS)
def test_contraste_suficiente(fg, bg):
    assert contrast(theme.TOKENS[fg], theme.TOKENS[bg]) >= 4.5


def test_se_abre_en_claro_aunque_windows_este_en_oscuro(app):
    from PySide6.QtCore import Qt
    app.styleHints().setColorScheme(Qt.ColorScheme.Dark)
    theme.apply(app)
    assert app.styleHints().colorScheme() != Qt.ColorScheme.Dark
    assert app.palette().window().color() == theme.color("window")
    assert app.palette().text().color() == theme.color("text")


def test_las_letras_van_con_el_programa(app):
    from PySide6.QtGui import QFontInfo
    theme.apply(app)
    assert QFontInfo(app.font()).family() == "Figtree"
    assert QFontInfo(theme.title_font()).family() == "Outfit"


def test_el_boton_de_baja_dice_lo_que_hara():
    from PySide6.QtWidgets import QApplication, QPushButton, QTableWidget
    from tapiceria.ui.widgets import follow_state
    app = QApplication.instance() or QApplication([])
    active = [True, False]
    table = QTableWidget(2, 1)
    b = QPushButton()
    follow_state(table, b, lambda: active[table.currentRow()], "Supr")
    assert b.text() == "Dar de baja (Supr)"             # sin elegir nada
    table.setCurrentCell(1, 0)
    assert b.text() == "Reactivar (Supr)"
    active[1] = True                                    # se reactiva y la lista se vuelve a rellenar
    table.setItem(1, 0, QTableWidgetItem("Lino"))
    assert b.text() == "Dar de baja (Supr)"
    table.setRowCount(0)
    assert b.text() == "Dar de baja (Supr)"
    app.processEvents()


def test_un_resalte_cambia_fondo_y_texto():
    item = QTableWidgetItem("Lino")
    theme.mark(item, "alert")
    assert item.background().color() == theme.color("alert")
    assert item.foreground().color() == theme.color("on_alert")


def test_el_resalte_de_una_fila_se_ve_en_la_tabla(app):
    """El estilo común no puede tapar el fondo de una celda resaltada, como la de stock bajo."""
    from PySide6.QtWidgets import QTableWidget
    from tapiceria.ui.widgets import layout_columns
    theme.apply(app)
    table = QTableWidget(2, 2)
    table.setHorizontalHeaderLabels(["Nombre", "Stock"])
    layout_columns(table, 0, (1,))
    for j in range(2):
        table.setItem(0, j, QTableWidgetItem(""))
        theme.mark(table.item(0, j), "alert")
        table.setItem(1, j, QTableWidgetItem(""))
    image = table.viewport().grab().toImage()
    seen = [image.pixelColor(table.visualItemRect(table.item(i, j)).center()).name() for i in range(2) for j in range(2)]
    assert seen == [theme.TOKENS["alert"]] * 2 + [theme.TOKENS["surface"]] * 2


def test_las_pantallas_no_escriben_colores():
    found = [f"{p.name}: {m}" for p in UI.glob("*.py") if p.name != "theme.py"
             for m in re.findall(r"#[0-9a-fA-F]{6}\b", p.read_text(encoding="utf-8"))]
    assert found == []


def test_el_menu_abre_cada_seccion_con_sus_grupos(monkeypatch):
    from PySide6.QtWidgets import QApplication, QLabel
    from tapiceria.core import permissions
    from tapiceria.core.models import User
    from tapiceria.ui.main_window import MainWindow
    app = QApplication.instance() or QApplication([])
    real = MainWindow._sections
    monkeypatch.setattr(MainWindow, "_sections", lambda *a: [
        (title, permission, lambda title=title: QLabel(title)) for title, permission, _ in real(*a)])
    for role in permissions.ROLE_LABELS:
        win = MainWindow(None, User(1, "u", "U", role), None, SimpleNamespace(), 0)
        allowed = [t for t, permission, _ in win._sections(None, win.user, None, SimpleNamespace(), 0)
                   if permissions.can(role, permission)]
        assert win.stack.count() == len(allowed)
        assert win.stack.currentIndex() == 0 and win.menu.currentItem().text() == allowed[0]
        for title in allowed:
            win.open_section(title)
            assert win.title.text() == title == win.stack.currentWidget().text()
        win.deleteLater()
    app.processEvents()


def test_los_botones_de_qt_salen_en_espanol():
    from PySide6.QtWidgets import QApplication, QDialogButtonBox
    app = QApplication.instance() or QApplication([])
    assert theme.translate(app)
    b = QDialogButtonBox.StandardButton
    box = QDialogButtonBox(b.Save | b.Cancel | b.Yes)
    texts = [box.button(x).text().replace("&", "") for x in (b.Save, b.Cancel, b.Yes)]
    assert texts == ["Guardar", "Cancelar", "Sí"]


def test_la_franja_ofrece_el_paso_y_las_etiquetas_se_ven(app):
    from PySide6.QtWidgets import QTableWidget
    from tapiceria.ui.widgets import NextStep, allow_actions, chip, layout_columns, more_button
    theme.apply(app)
    done, strip = [], NextStep("Elija uno.")
    assert strip.text.text() == "Elija uno." and strip.button.isHidden()
    strip.show_step("PR-1, Ana", "Enviado.", "Aceptar", lambda: done.append(1))
    strip.button.click()
    assert done == [1] and not strip.button.isHidden()
    strip.show_step()
    assert strip.button.isHidden() and strip.title.isHidden()
    more = more_button([[("Anular", lambda: None, "anular"), ("Emitir", lambda: None, "emitir")], [("Otra", lambda: None)]])
    allow_actions(more, {"anular"})
    assert [a.isEnabled() for a in more.menu().actions() if a.text()] == [True, False, True]
    table = QTableWidget(1, 2)
    table.setHorizontalHeaderLabels(["Nombre", "Estado"])
    layout_columns(table, 0, chips=1)
    table.setItem(0, 0, QTableWidgetItem("Ana"))
    table.setItem(0, 1, chip("Anulado", "void"))
    table.resize(400, 200)
    table.show()
    r = table.visualItemRect(table.item(0, 1))
    seen = table.viewport().grab().toImage().pixelColor(r.left() + 9, r.center().y()).name()
    assert seen == theme.TOKENS["alert"]


def test_una_lista_vacia_dice_que_hacer(app):
    from PySide6.QtWidgets import QTableWidget
    from tapiceria.ui.widgets import EmptyTable
    done, table = [], QTableWidget(0, 1)
    empty = EmptyTable(table, "Cree el primero.", "Nuevo", lambda: done.append(1))
    empty.button.click()
    assert done == [1] and not empty.isHidden() and empty.label.text() == "Cree el primero."
    empty.explain(filtered=True)                        # buscar sin resultados no es estar vacía
    assert "Nada coincide" in empty.label.text() and empty.button.isHidden()
    table.setRowCount(1)
    empty.explain()
    assert empty.isHidden()
