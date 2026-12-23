"""Pantalla de libros contables sobre una base real (sin ventana visible)."""
import os
from datetime import date

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6.QtWidgets")
from PySide6.QtCore import QDate  # noqa: E402
from PySide6.QtWidgets import QDialog, QFileDialog, QInputDialog  # noqa: E402

from tapiceria.services.auth import AuthService
from tapiceria.services.ledger import LedgerService
from tapiceria.ui.expenses_view import CategoriesDialog
from tapiceria.ui.ledger_view import VIEWS, EntryDialog, LedgerView
from tapiceria.ui.main_window import MainWindow

from .test_ledger_db import ADMIN, SELLER, Y26, year  # noqa: F401
from .test_ui_invoicing_db import shot
from .test_ui_phase1_db import app, messages  # noqa: F401

pytestmark = pytest.mark.integration


def text(table):
    return [[table.item(r, c).text() if table.item(r, c) else "" for c in range(table.columnCount())]
            for r in range(table.rowCount())]


def test_consultar_asientos_y_cierre(app, year, messages, monkeypatch, tmp_path):  # noqa: F811
    win = MainWindow(AuthService(year.f), ADMIN, year.f, None, 0)
    view = win.findChild(LedgerView)
    view._svc = LedgerService(year.f, lambda: date(2027, 1, 10))
    win.menu.setCurrentRow([win.menu.item(i).text() for i in range(win.menu.count())].index("Libros contables"))
    win.show()
    view.date_from.setDate(QDate(Y26[0]))
    view.date_to.setDate(QDate(Y26[1]))
    for key in VIEWS:
        view.what.setCurrentIndex(view.what.findData(key))
        assert view.title.text() and view.table.rowCount() > 1, key
        assert view.account.isVisible() == (key == "ledger")
        shot(win, f"libros_{key}")
    for fmt in ("pdf", "xlsx"):
        path = tmp_path / f"libro.{fmt}"
        monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a, p=path: (str(p), ""))
        view.export(fmt)
        assert path.stat().st_size > 1000

    tries = []

    def fill_entry(dlg):
        dlg.when.setDate(QDate(2026, 1, 2))
        dlg.concept.setText("Aportación")
        dlg.set_line(0, "572", debit=1000)
        dlg.set_line(1, "550", credit=1000 if tries else 900)
        tries.append(dlg.totals.text())
        shot(dlg, "libros_asiento")
        return QDialog.DialogCode.Accepted
    monkeypatch.setattr(EntryDialog, "exec", fill_entry)
    view.tabs.setCurrentIndex(1)
    view.new_entry()
    assert "Falta por cuadrar" in tries[0] and "Falta" not in tries[1]
    assert any("no cuadra" in m[1] for m in messages)
    assert text(view.manual_table)[0][1] == "Aportación"
    shot(win, "libros_manuales")

    view.tabs.setCurrentIndex(2)
    view.close_date.setDate(QDate(2026, 12, 31))
    view.close_period()
    assert "31/12/2026" in view.closed.text() and view.reopen_btn.isEnabled()
    shot(win, "libros_cierre")
    view.tabs.setCurrentIndex(1)
    view.manual_table.setCurrentCell(0, 0)
    view.delete_entry()
    assert "periodo contable cerrado" in messages[-1][1]
    view.tabs.setCurrentIndex(2)
    monkeypatch.setattr(QInputDialog, "getText", lambda *a, **k: ("Falta una factura", True))
    view.reopen()
    assert view.closed.text() == "No hay ningún periodo cerrado."

    view.tabs.setCurrentIndex(3)
    view.acc_code.setText("6211")
    view.acc_name.setText("Alquiler del local")
    view.save_account()
    assert ["6211", "Alquiler del local", "Sí"] in text(view.acc_table)
    shot(win, "libros_cuentas")
    dlg = CategoriesDialog(year.exp, ADMIN)
    dlg.table.setCurrentCell([r[0] for r in text(dlg.table)].index("Alquiler"), 0)
    assert dlg.account.currentData() == "621"
    dlg.account.setCurrentIndex(dlg.account.findData("6211"))
    shot(dlg, "libros_categorias")
    dlg.save()
    assert next(c for c in year.exp.categories(ADMIN) if c.name == "Alquiler").account == "6211"
    win.close()


def test_quien_vende_no_ve_los_libros(app, year):  # noqa: F811
    assert MainWindow(AuthService(year.f), SELLER, year.f, None, 0).findChild(LedgerView) is None
