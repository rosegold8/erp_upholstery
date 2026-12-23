"""OT-01 a OT-04 sobre una base real: servicio, concurrencia, migración y pantalla."""
import os
import threading
from datetime import date, datetime, timedelta
from decimal import Decimal as D

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6.QtWidgets")
from PySide6.QtWidgets import QDialog, QInputDialog  # noqa: E402

from tapiceria.core.errors import AppError
from tapiceria.domain.rolls import Cut
from tapiceria.domain.sales import DocLine, SalesDocument
from tapiceria.services.auth import AuthService
from tapiceria.services.work_orders import WorkOrdersService
from tapiceria.ui.main_window import MainWindow
from tapiceria.ui.rolls_view import CutDialog
from tapiceria.ui.work_view import MaterialDialog, TimeDialog, WorkDialog, WorkView

from .conftest import ROOT
from .test_rolls_db import ADMIN, e, env, order  # noqa: F401
from .test_ui_invoicing_db import shot
from .test_ui_ledger_db import text
from .test_ui_phase1_db import app, messages  # noqa: F401

pytestmark = pytest.mark.integration
OK = QDialog.DialogCode.Accepted


def test_recorrido_en_la_base(e):
    did = order(e, "3")
    now = [datetime(2026, 3, 10, 9, 0)]
    work = WorkOrdersService(e.f, now=lambda: now[0])
    work.update(ADMIN, 1, date(2026, 3, 9), "Con cuidado")
    work.finish_stage(ADMIN, 1, "recepcion")
    work.finish_stage(ADMIN, 1, "desmontaje", "Viene desmontado")
    work.start_timer(ADMIN, 1, "estructura")
    now[0] += timedelta(minutes=50)
    work.stop_timer(ADMIN)
    work.correct_time(ADMIN, 1, 45, "Una llamada")
    work.add_time(ADMIN, 1, "recepcion", date(2026, 3, 9), 15, "Sin ordenador")
    work.use_material(ADMIN, 1, e.tela, lot_id=1, cut=Cut(D("3.2"), waste=D("0.2")))
    work.use_material(ADMIN, 1, e.tela, lot_id=1, cut=Cut(D(1)))
    work.return_material(ADMIN, 2)
    d = work.detail(ADMIN, 1)
    assert (d.order.stage, d.order.minutes, d.order.notes, d.order.customer_name) == ("estructura", 60, "Con cuidado", "Ana")
    assert d.order.marks["desmontaje"].reason == "Viene desmontado"
    assert [(m.quantity, m.waste, m.returned) for m in d.materials] == [(D("3.200"), D("0.200"), False), (D(1), D(0), True)]
    assert [w.id for w in work.board(ADMIN, "butaca", late_only=True)["estructura"]] == [1]
    e.svc.issue(ADMIN, e.svc.convert(ADMIN, did))
    assert e.check() == D("96.8")


def test_facturar_y_gastar_a_la_vez_no_descuenta_dos_veces(e):
    """La línea vende 4 m. Gane quien gane, salen 4 m."""
    with e.f() as uow, uow.conn.cursor() as cur:
        cur.execute("INSERT INTO furniture_items (customer_id, name) VALUES (%s,'Butaca')", (e.cust,))
        fid = cur.lastrowid
    for turn in range(4):
        did = e.svc.save_draft(ADMIN, SalesDocument("pedido", e.cust, [
            DocLine("Tela", D(4), D(10), product_id=e.tela, furniture_id=fid)]))
        e.svc.issue(ADMIN, did)
        with e.f() as uow:
            wid = uow.work.of_document(did)[0].id
        inv, before, errors = e.svc.convert(ADMIN, did), e.check(), []
        work = WorkOrdersService(e.f)

        def run(action):
            try:
                action()
            except AppError as exc:
                errors.append(str(exc))
        threads = [threading.Thread(target=run, args=(a,)) for a in (
            lambda: e.svc.issue(ADMIN, inv),
            lambda: work.use_material(ADMIN, wid, e.tela, lot_id=1, cut=Cut(D(4))))]
        for t in threads if turn % 2 else reversed(threads):
            t.start()
        for t in threads:
            t.join()
        assert e.check() == before - 4
        assert all("ya salió del almacén" in x for x in errors) and len(errors) <= 1


def test_la_migracion_abre_las_ordenes_de_los_pedidos_en_curso(e):
    order(e, "3")
    order(e, "2")
    work = WorkOrdersService(e.f)
    expected = work.search(ADMIN)
    assert len(expected) == 2
    sql = (ROOT / "db" / "migrations" / "0011_ordenes_de_trabajo.sql").read_text(encoding="utf-8")
    with e.f() as uow, uow.conn.cursor() as cur:
        cur.execute("DELETE FROM work_orders")
        cur.execute("ALTER TABLE work_orders AUTO_INCREMENT=1")
        cur.execute(sql[sql.index("INSERT INTO work_orders"):].split(";")[0])
    assert work.search(ADMIN) == expected


def test_pantalla(app, e, messages, monkeypatch):  # noqa: F811
    order(e, "3")
    order(e, "2")
    work = WorkOrdersService(e.f)
    work.update(ADMIN, 1, date.today() - timedelta(days=3), "")
    win = MainWindow(AuthService(e.f), ADMIN, e.f, None, 0)
    view = win.findChild(WorkView)
    win.menu.setCurrentRow([win.menu.item(i).text() for i in range(win.menu.count())].index("Órdenes de trabajo"))
    win.show()
    first = view.lists["recepcion"]
    assert first.count() == 2 and first.item(0).text().startswith("OT0001") and not view.stop_b.isVisible()

    def cut(dlg):
        dlg.length.setValue(3)
        return OK

    def material(dlg):
        assert dlg.item.currentText().startswith("★ Tela. R0001")
        dlg.show()
        shot(dlg, "gastar_material")
        return OK

    def time(dlg):
        dlg.hours.setValue(1)
        dlg.minutes.setValue(15)
        if dlg.reason.text():                                      # segundo intento, ya con motivo
            return OK
        dlg.reason.setText("" if not messages or "mano" not in messages[-1][1] else "Sin ordenador")
        return OK

    def card(dlg):
        dlg.finish()
        monkeypatch.setattr(QInputDialog, "getText", lambda *a, **k: ("Viene desmontada", True))
        dlg.skip()
        dlg.start()
        assert dlg.stop_b.isEnabled()
        dlg.use()
        dlg.add_time()
        assert [r[1:4] for r in text(dlg.used)] == [["Tela", "3 m", ""]]
        assert text(dlg.stages)[1][3] == "Viene desmontada" and text(dlg.stages)[2][1] == "En curso"
        dlg.notes.setPlainText("Hilo doble")
        dlg.show()
        shot(dlg, "orden")
        dlg.tabs.setCurrentIndex(1)
        shot(dlg, "orden_material")
        return OK
    monkeypatch.setattr(CutDialog, "exec", cut)
    monkeypatch.setattr(MaterialDialog, "exec", material)
    monkeypatch.setattr(TimeDialog, "exec", time)
    monkeypatch.setattr(WorkDialog, "exec", card)
    view.show_order(1)
    w = work.detail(ADMIN, 1).order
    assert (w.stage, w.minutes, w.running, w.notes) == ("estructura", 75, True, "Hilo doble") and e.check() == D(97)
    assert view.lists["estructura"].count() == 1 and view.stop_b.isVisible()
    shot(win, "tablero")
    view.stop()
    assert not view.stop_b.isVisible()
    view.late.setChecked(True)
    assert [v.count() for v in view.lists.values()] == [0, 0, 1, 0, 0, 0, 0]
    while work.detail(ADMIN, 1).order.stage:
        work.finish_stage(ADMIN, 1, work.detail(ADMIN, 1).order.stage)
    view.status.setCurrentIndex(1)
    assert text(view.table)[0][:3] == ["OT0001", "Ana", "Tapizar butaca"]
    win.close()
