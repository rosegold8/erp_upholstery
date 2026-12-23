"""MUE-01 y MUE-02 sobre una base real: servicio, pantalla y copia de seguridad."""
import os
from decimal import Decimal as D

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6.QtWidgets")
from PySide6.QtWidgets import QDialog, QFileDialog, QInputDialog  # noqa: E402

from tapiceria.core.db import UnitOfWork
from tapiceria.core.errors import AppError
from tapiceria.domain.furniture import AFTER, BEFORE, Furniture
from tapiceria.domain.sales import DocLine, SalesDocument
from tapiceria.services.auth import AuthService
from tapiceria.services.backup import BackupService, find_tool
from tapiceria.services.furniture import FurnitureService
from tapiceria.ui.furniture_view import FurnitureDialog, FurnitureView, NewFurnitureDialog
from tapiceria.ui.main_window import MainWindow
from tapiceria.ui.sales_view import DocumentDialog, SalesView

from ..unit.test_company import image
from .test_sales_db import ADMIN, env  # noqa: F401
from .test_ui_invoicing_db import shot
from .test_ui_ledger_db import text
from .test_ui_phase1_db import app, messages  # noqa: F401

pytestmark = pytest.mark.integration
OK = QDialog.DialogCode.Accepted


@pytest.fixture
def e(database, env):  # noqa: F811
    def empty():
        conn = database.connect()
        with conn.cursor() as cur:
            cur.execute("SET FOREIGN_KEY_CHECKS=0")
            for t in ("furniture_items", "attachments"):
                cur.execute(f"TRUNCATE {t}")
        conn.close()
    empty()
    env.db, env.fur = database, FurnitureService(env.f)
    yield env
    empty()


def test_las_fotos_vuelven_con_la_copia(e, tmp_path):
    try:
        find_tool(("mariadb-dump", "mysqldump"))
        find_tool(("mariadb", "mysql"))
    except AppError:
        pytest.skip("herramientas de MariaDB no disponibles")
    fid = e.fur.save(ADMIN, Furniture(e.cust, "Butaca", "Patas de haya"))
    e.fur.add_photo(ADMIN, fid, BEFORE, "a.png", image())
    before = e.fur.photos(ADMIN, fid)
    svc = BackupService(e.db.cfg, tmp_path / "bk", uow_factory=lambda: UnitOfWork(e.db))
    info = svc.create_backup(ADMIN)
    e.fur.delete_photo(ADMIN, before[0].id)
    svc.restore_backup(ADMIN, info.path)
    assert e.fur.photos(ADMIN, fid) == before and before[0].label == BEFORE
    assert e.fur.get(ADMIN, fid)[0].notes == "Patas de haya"


def test_pantalla(app, e, messages, monkeypatch, tmp_path):  # noqa: F811
    win = MainWindow(AuthService(e.f), ADMIN, e.f, None, 0)
    view, sales = win.findChild(FurnitureView), win.findChild(SalesView)
    win.menu.setCurrentRow([win.menu.item(i).text() for i in range(win.menu.count())].index("Muebles"))
    win.show()

    # desde un presupuesto: crear el mueble en la línea
    did = e.svc.save_draft(ADMIN, SalesDocument("presupuesto", e.cust, [DocLine("Tapizar butaca", D(1), D(180))]))
    monkeypatch.setattr(QInputDialog, "getItem", lambda *a, **k: (a[3][-1], True))
    monkeypatch.setattr(NewFurnitureDialog, "exec", lambda dlg: dlg.name.setText("Butaca orejera") or OK)

    def document(dlg):
        dlg.table.selectRow(0)
        dlg.pick_furniture()
        assert text(dlg.table)[0][1] == "Butaca orejera"
        dlg.show()
        shot(dlg, "documento_mueble")
        return OK
    monkeypatch.setattr(DocumentDialog, "exec", document)
    sales.refresh()
    sales.table.selectRow(0)
    sales.open()
    assert e.svc.get(ADMIN, did).lines[0].furniture_name == "Butaca orejera"
    e.svc.issue(ADMIN, did)

    paths = []
    for name, color_size in (("antes.png", (900, 700)), ("despues.png", (700, 900))):
        (tmp_path / name).write_bytes(image(size=color_size))
        paths.append(str(tmp_path / name))
    (tmp_path / "mala.jpg").write_bytes(b"nada")

    def card(dlg):
        monkeypatch.setattr(QFileDialog, "getOpenFileNames", lambda *a: ([paths[0], str(tmp_path / "mala.jpg")], ""))
        dlg.add_photos(BEFORE)
        assert "mala.jpg" in messages[-1][1]
        monkeypatch.setattr(QFileDialog, "getOpenFileNames", lambda *a: ([paths[1], paths[1]], ""))
        dlg.add_photos(AFTER)
        dlg.lists[AFTER].setCurrentRow(1)
        dlg.remove_photo(AFTER)
        assert [dlg.lists[s].count() for s in (BEFORE, AFTER)] == [1, 1]
        assert text(dlg.jobs)[0][1:4] == ["Presupuesto PR-2026-0001", "Tapizar butaca", "180,00 €"]
        dlg.notes.setPlainText("Cambiar cinchas")
        dlg.show()
        shot(dlg, "mueble")
        return OK
    monkeypatch.setattr(FurnitureDialog, "exec", card)
    view.refresh()
    view.table.selectRow(0)
    view.open()
    row = text(view.table)[0]
    assert row[1:3] == ["Ana", "Butaca orejera"] and row[4:] == ["2", "Activo"]
    assert e.fur.get(ADMIN, 1)[0].notes == "Cambiar cinchas"
    shot(win, "muebles")
    win.close()
