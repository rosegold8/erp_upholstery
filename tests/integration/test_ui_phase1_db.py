"""Pantallas de la fase 1 sobre una base real (sin ventana visible)."""
import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6.QtWidgets")
from PySide6.QtWidgets import QApplication, QDialog, QMessageBox  # noqa: E402

from tapiceria import main as app_main
from tapiceria.core import permissions
from tapiceria.core.db import UnitOfWork
from tapiceria.core.models import User
from tapiceria.services.auth import AuthService
from tapiceria.services.backup import BackupService
from tapiceria.tools import migrations as mg
from tapiceria.ui.backup_view import BackupsView, RecoveryKeyDialog
from tapiceria.ui.company_view import CompanyView
from tapiceria.ui.main_window import MainWindow
from tests.unit.test_company import VALID, image

from .test_migrations_db import old, state  # noqa: F401

pytestmark = pytest.mark.integration
ADMIN = User(1, "admin", "Admin", permissions.ADMIN)


@pytest.fixture(scope="module")
def app():
    yield QApplication.instance() or QApplication([])


@pytest.fixture
def messages(monkeypatch):
    seen = []
    for kind in ("warning", "information", "critical"):
        monkeypatch.setattr(QMessageBox, kind, lambda *a, k=kind: seen.append((k, a[2])))
    monkeypatch.setattr(QMessageBox, "question",
                        lambda *a, **k: seen.append(("question", a[2])) or QMessageBox.StandardButton.Yes)
    return seen


def test_actualizar_desde_la_aplicacion_y_usar_las_pantallas(app, old, messages, monkeypatch, tmp_path):  # noqa: F811
    seller = User(2, "v", "V", permissions.VENDEDOR)
    assert not app_main._update_database(old, old.backups, seller)
    assert messages[-1][0] == "warning" and state(old) == mg.OLD
    assert app_main._update_database(old, old.backups, ADMIN)
    assert messages[-1][0] == "information" and app_main._schema_state(old) == mg.CURRENT

    factory = lambda: UnitOfWork(old)
    win = MainWindow(AuthService(factory), ADMIN, factory, old.backups, 0)
    company, backups = win.findChild(CompanyView), win.findChild(BackupsView)
    assert company.inputs["name"].text() == "Tapicería Vieja"
    for f in company.inputs:
        company.inputs[f].setText(getattr(VALID, f))
    company._show_logo(image())
    company.save()
    assert messages[-1] == ("information", "Datos guardados.")
    assert company.inputs["tax_id"].text() == "12345678Z"

    assert "DESACTIVADO" in backups.info.text()
    answers = iter(["mal", None])

    def fake_exec(dlg):
        dlg.typed.setText(next(answers) or dlg._key[-9:])
        return QDialog.DialogCode.Accepted
    monkeypatch.setattr(RecoveryKeyDialog, "exec", fake_exec)
    backups.encryption()
    assert [m[0] for m in messages[-2:]] == ["warning", "information"]
    assert "Cifrado: activado" in backups.info.text()
    made = old.backups.create_backup(ADMIN)
    backups.refresh()
    # por nombre: dos copias del mismo segundo no tienen un orden fijo
    shown = {backups.table.item(r, 4).text(): backups.table.item(r, 3).text()
             for r in range(backups.table.rowCount())}
    assert shown.pop(made.name) == "Sí" and list(shown.values()) == ["No"]
    if os.environ.get("CAPTURAS"):
        win.show()
        for row in range(win.menu.count()):
            if win.menu.item(row).text() in ("Datos de la empresa", "Copias de seguridad"):
                win.menu.setCurrentRow(row)
                app.processEvents()
                win.grab().save(f"{os.environ['CAPTURAS']}/v{row}.png")
        RecoveryKeyDialog("ABCD-" * 8 + "ABCD", True, win).grab().save(f"{os.environ['CAPTURAS']}/clave.png")
    win.deleteLater()


def test_vendedor_no_ve_los_datos_de_la_empresa(app, database):
    factory = lambda: UnitOfWork(database)
    win = MainWindow(AuthService(factory), User(2, "v", "V", permissions.VENDEDOR), factory, None, 0)
    assert win.findChild(CompanyView) is None
    win.deleteLater()
