"""El texto se lee en claro y en oscuro (WCAG AA: 4,5 a 1) y ninguna pantalla escribe colores fijos."""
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
          ("on_notice", "notice")]


def luminance(color: str) -> float:
    parts = [int(color[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    r, g, b = (c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in parts)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast(a: str, b: str) -> float:
    hi, lo = sorted((luminance(a), luminance(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


@pytest.mark.parametrize("tokens", [theme.LIGHT, theme.DARK], ids=["claro", "oscuro"])
@pytest.mark.parametrize("fg,bg", PAIRS)
def test_contraste_suficiente(tokens, fg, bg):
    assert contrast(tokens[fg], tokens[bg]) >= 4.5


def test_un_resalte_cambia_fondo_y_texto():
    item = QTableWidgetItem("Lino")
    theme.mark(item, "alert")
    assert item.background().color() == theme.color("alert")
    assert item.foreground().color() == theme.color("on_alert")


def test_las_pantallas_no_escriben_colores():
    found = [f"{p.name}: {m}" for p in UI.glob("*.py") if p.name != "theme.py"
             for m in re.findall(r"#[0-9a-fA-F]{6}\b", p.read_text(encoding="utf-8"))]
    assert found == []


def test_el_menu_abre_cada_seccion_con_sus_grupos():
    from PySide6.QtWidgets import QApplication
    from tapiceria.core import permissions
    from tapiceria.core.models import User
    from tapiceria.ui.main_window import MainWindow
    app = QApplication.instance() or QApplication([])
    for role in permissions.ROLE_LABELS:
        first = next(t for t, perm in MainWindow.SECTIONS if permissions.can(role, perm))
        win = MainWindow(SimpleNamespace(list_users=lambda actor: []), User(1, "u", "U", role))
        titles = [t for t, perm in win.SECTIONS if permissions.can(role, perm) and t != "Usuarios"]
        assert win.stack.currentIndex() == 0 and win.menu.currentItem().text() == first
        for title in titles:
            win.open_section(title)
            assert f"«{title}»" in win.stack.currentWidget().layout().itemAt(0).widget().text()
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
