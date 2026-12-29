"""Con una base recién creada, ninguna lista principal aparece en blanco sin explicación."""
import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6.QtWidgets")
from PySide6.QtWidgets import QTableWidget, QTabWidget  # noqa: E402

from tapiceria.core import permissions
from tapiceria.core.config import DbConfig
from tapiceria.core.db import UnitOfWork
from tapiceria.core.models import User
from tapiceria.services.auth import AuthService
from tapiceria.services.backup import BackupService
from tapiceria.ui.main_window import MainWindow
from tapiceria.ui.widgets import EmptyState, EmptyTable

from .conftest import rebuild
from .test_ui_phase1_db import app, messages  # noqa: F401

pytestmark = pytest.mark.integration
# estas explican lo que falta en un texto al lado: propuestas del banco e informes sin generar
EXPLAINED_BESIDE = {"TreasuryView.options", "ReportsView.table"}


@pytest.mark.parametrize("role", permissions.ROLE_LABELS)
def test_ninguna_lista_vacia_sin_explicar(app, database, messages, tmp_path, role):  # noqa: F811
    rebuild(database)
    factory = lambda: UnitOfWork(database)
    conn = database.connect()                       # el primer administrador se crea al instalar
    with conn.cursor() as cur:
        cur.execute("INSERT INTO users (id, username, full_name, password_hash, role)"
                    " VALUES (1,'admin','Admin','x','administrador')")
    conn.commit()
    conn.close()
    backups = BackupService(DbConfig(), tmp_path / "copias", uow_factory=factory)
    win = MainWindow(AuthService(factory), User(1, "u", "U", role), factory, backups, 24)
    win._scheduler = None                           # la prueba no hace copias
    win.show()
    blank, seen = [], 0
    for i in range(win.menu.count()):
        title = win.menu.item(i).text()
        if win.menu.item(i).data(256) is None:
            continue
        win.menu.setCurrentRow(i)
        view = win.stack.currentWidget()
        names = {id(w): f"{type(view).__name__}.{n}" for n, w in vars(view).items() if isinstance(w, QTableWidget)}
        tabs = view.findChild(QTabWidget)
        for t in range(tabs.count() if tabs else 1):
            if tabs:
                tabs.setCurrentIndex(t)
            app.processEvents()
            for table in view.findChildren(QTableWidget):
                if table.isVisible() and table.rowCount() == 0 and names.get(id(table)) not in EXPLAINED_BESIDE:
                    seen += 1
                    hint = table.findChild(EmptyTable)
                    if hint is None or not hint.isVisible() or not hint.label.text():
                        blank.append((title, t, names.get(id(table))))
        if title == "Órdenes de trabajo":
            assert isinstance(view.pages.currentWidget(), EmptyState)
    win.close()
    assert blank == [] and seen >= 3
    assert not messages
