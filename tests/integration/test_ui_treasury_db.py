"""Pantalla de tesorería sobre una base real (sin ventana visible)."""
import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6.QtWidgets")
from PySide6.QtWidgets import QDialog, QFileDialog, QInputDialog  # noqa: E402

from tapiceria.services.auth import AuthService
from tapiceria.services.treasury import TreasuryService
from tapiceria.ui.main_window import MainWindow
from tapiceria.ui.treasury_view import PostDialog, TreasuryView

from ..unit.test_bank import n43
from .test_ledger_db import ADMIN, year  # noqa: F401
from .test_treasury_db import MOVES
from .test_ui_invoicing_db import shot
from .test_ui_ledger_db import text
from .test_ui_phase1_db import app, messages  # noqa: F401

pytestmark = pytest.mark.integration


def test_importar_conciliar_y_prever(app, year, messages, monkeypatch, tmp_path):  # noqa: F811
    win = MainWindow(AuthService(year.f), ADMIN, year.f, None, 0)
    view = win.findChild(TreasuryView)
    view._svc = TreasuryService(year.f, lambda: year.day)
    win.menu.setCurrentRow([win.menu.item(i).text() for i in range(win.menu.count())].index("Tesorería"))
    win.show()
    assert "Cuentas bancarias" in view.info.text() and not view.no_account.isHidden()
    view.import_file()
    assert "Cree antes su cuenta" in messages[-1][1]
    view.tabs.setCurrentIndex(3)
    view.acc_name.setText("Banco")
    view.acc_last4.setText("7890")
    view.save_account()
    assert text(view.acc_table) == [["Banco", "7890", "Sí"]]
    view.tabs.setCurrentIndex(0)
    path = tmp_path / "julio.n43"
    path.write_bytes(n43(MOVES))
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *a: (str(path), ""))
    view.import_file()
    assert "Movimientos nuevos: 4" in messages[-1][1] and view.table.rowCount() == 4

    def choose(concept):
        view.table.selectRow(next(i for i, r in enumerate(text(view.table)) if concept in r[1]))
    choose("TRANSFERENCIA")
    assert view.options.selectionModel().selectedRows()[0].row() == 0  # una sola coincidencia: queda marcada
    shot(win, "tesoreria_banco")
    view.confirm()
    assert view.table.rowCount() == 3
    choose("COMISION")

    def fill_post(dlg):
        assert dlg.account.currentData() == "626"
        shot(dlg, "tesoreria_cuenta")
        return QDialog.DialogCode.Accepted
    monkeypatch.setattr(PostDialog, "exec", fill_post)
    view.post()
    choose("CAJERO")
    monkeypatch.setattr(QInputDialog, "getText", lambda *a, **k: ("Personal", True))
    view.discard()
    view.pending_only.setChecked(False)
    assert sorted(r[4] for r in text(view.table)) == ["Anotado en cuenta", "Conciliado", "Descartado", "Pendiente"]
    choose("COMISION")
    assert "Cuenta 626" in view.info.text() and view.undo_btn.isEnabled() and not view.confirm_btn.isEnabled()
    view.undo()
    choose("COMISION")
    assert view.post_btn.isEnabled()
    shot(win, "tesoreria_todos")

    view.tabs.setCurrentIndex(1)
    assert text(view.forecast)[0][3] == "974,50 €"
    view.own_balance.setChecked(True)
    view.opening.setValue(1000)
    assert text(view.forecast)[0][3] == "1.000,00 €"
    shot(win, "tesoreria_prevision")
    out = tmp_path / "prevision.pdf"
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a: (str(out), ""))
    view.export("pdf")
    assert out.stat().st_size > 1000
    view.tabs.setCurrentIndex(2)
    assert "Locales SA" in text(view.missing)[0]
    shot(win, "tesoreria_sin_conciliar")
    assert not [m for m in messages if m[0] == "warning"]
    win.close()
