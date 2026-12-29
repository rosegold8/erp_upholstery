"""Campos comunes de los formularios: lo que se escribe es lo que se guarda."""
import os
from decimal import Decimal as D

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6.QtWidgets")
from PySide6.QtCore import QLocale, QPoint, QPointF, Qt  # noqa: E402
from PySide6.QtGui import QWheelEvent  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QLineEdit, QVBoxLayout  # noqa: E402

from tapiceria.domain.party import Party
from tapiceria.ui.widgets import FormDialog, SearchCombo, TotalBox, buttons, dec, party_labels, spin


@pytest.fixture
def app():
    app, before = QApplication.instance() or QApplication([]), QLocale()
    QLocale.setDefault(QLocale("es_ES"))
    yield app
    QLocale.setDefault(before)


@pytest.mark.parametrize("typed,value", [("12.50", "12.50"), ("12,50", "12.50"), ("1250.5", "1250.50"), ("0.15", "0.15"),
                                         ("1250", "1250.00")])
def test_el_punto_y_la_coma_son_decimales(app, typed, value):
    field = spin(7)
    field.show()
    field.selectAll()
    QTest.keyClicks(field, typed)
    field.interpretText()
    assert dec(field) == D(value)


def test_la_rueda_no_cambia_un_importe(app):
    field = spin(10)
    field.show()
    field.setFocus()
    app.sendEvent(field, QWheelEvent(QPointF(5, 5), QPointF(5, 5), QPoint(), QPoint(0, 120), Qt.MouseButton.NoButton,
                                     Qt.KeyboardModifier.NoModifier, Qt.ScrollPhase.NoScrollPhase, False))
    assert dec(field) == D(10)


@pytest.fixture
def people(app):
    combo = SearchCombo("Cliente")
    for i, name in enumerate(("Ana Pérez", "Bar Ana", "Hotel de Muestra"), start=1):
        combo.addItem(name, i)
    combo.setCurrentIndex(0)
    combo.show()
    return combo


@pytest.mark.parametrize("text,found", [("hotel", 3), ("Ana Pérez", 1), ("bar ana", 2), ("ana", None), ("Nadie", None),
                                        ("", None)])
def test_lo_escrito_a_medias_no_deja_al_cliente_de_antes(people, text, found):
    people.lineEdit().selectAll()
    people.lineEdit().insert(text) if text else people.lineEdit().clear()
    assert people.currentData() == found                     # sin salir del campo, como al pulsar Ctrl+S
    people.lineEdit().editingFinished.emit()
    assert people.currentData() == found and bool(people.currentText()) == (found is not None)


def test_dos_con_el_mismo_nombre_se_distinguen():
    who = [Party(name="Luis", code="C1"), Party(name="Luis", code="C2"), Party(name="Luis", tax_id="12345678Z")]
    assert party_labels(who) == ["Luis  [C1]", "Luis  [C2]", "Luis  (12345678Z)"]


def test_intro_pasa_al_campo_siguiente_y_no_guarda(app):
    dlg = FormDialog()
    first, second = QLineEdit(), QLineEdit()
    lay = QVBoxLayout(dlg)
    lay.addWidget(first)
    lay.addWidget(second)
    lay.addWidget(buttons(dlg, "Guardar", dlg.accept, "Ctrl+S"))
    dlg.show()
    dlg.activateWindow()
    QTest.qWaitForWindowActive(dlg)
    first.setFocus()
    QTest.keyClick(first, Qt.Key.Key_Return)
    assert dlg.isVisible() and dlg.focusWidget() is second
    QTest.keyClick(second, Qt.Key.Key_S, Qt.KeyboardModifier.ControlModifier)
    assert dlg.result() == FormDialog.DialogCode.Accepted
    QTest.keyClick(dlg, Qt.Key.Key_F24)                  # suelta Ctrl para las pruebas siguientes


def test_el_total_se_lee_entero(app):
    box = TotalBox()
    box.show_total([("Base", "200,00 €"), ("IVA 21 %", "42,00 €")], "TOTAL", "242,00 €")
    assert box.text() == "Base 200,00 €   IVA 21 % 42,00 €   TOTAL 242,00 €" and box.note.isHidden()
