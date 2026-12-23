"""INV-01 a INV-03 sobre una base real, en el servicio y en la pantalla."""
import os
import threading
from dataclasses import replace
from decimal import Decimal as D

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6.QtWidgets")
from PySide6.QtWidgets import QDialog  # noqa: E402

from tapiceria.core.errors import ConflictError
from tapiceria.domain.estimates import Component, Estimate, PerPiece
from tapiceria.domain.rolls import Cut
from tapiceria.domain.sales import DocLine, SalesDocument
from tapiceria.services.auth import AuthService
from tapiceria.services.catalog import CatalogService
from tapiceria.services.work_orders import WorkOrdersService
from tapiceria.ui.inventory_view import InventoryView, MovementDialog
from tapiceria.ui.main_window import MainWindow
from tapiceria.ui.rolls_view import CutDialog, LengthDialog, LotDialog

from .conftest import ROOT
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
            for t in ("stock_reservations", "stock_lots", "estimate_components", "estimate_items"):
                cur.execute(f"TRUNCATE {t}")
        conn.close()
    empty()
    cat = CatalogService(env.f)
    cat.update(ADMIN, replace(cat.get(ADMIN, env.tela), by_roll=True, usable_width_cm=D(140)))
    env.cat = cat

    def check():
        with env.f() as uow, uow.conn.cursor() as cur:
            cur.execute("SELECT p.stock, (SELECT SUM(quantity) FROM stock_lots) AS lots,"
                        " (SELECT SUM(quantity) FROM stock_movements) AS moves FROM products p WHERE p.id=%s", (env.tela,))
            r = cur.fetchone()
        assert r["stock"] == r["lots"] == r["moves"]
        return r["stock"]
    env.check = check
    yield env
    empty()


def order(e, metres):
    parts = (Component("Tela", D(10), PerPiece(D(metres)), e.tela),)
    did = e.svc.save_draft(ADMIN, SalesDocument("pedido", e.cust, [
        DocLine(estimate=Estimate("Tapizar butaca", 1, D(80), components=parts))]))
    return e.svc.issue(ADMIN, did).id


def test_recorrido_completo(e):
    did = order(e, "3")
    assert e.cat.get(ADMIN, e.tela).available == D(97)
    WorkOrdersService(e.f).use_material(ADMIN, 1, e.tela, lot_id=1, cut=Cut(D(4), D(70), D(1), D("0.5"), "Cajón"))
    assert e.check() == D("96.5")
    assert not e.inv.reservations(ADMIN)                         # 3 gastados + 0,5 de merma cubren los 3
    e.svc.issue(ADMIN, e.svc.convert(ADMIN, did))
    sale = e.svc.save_draft(ADMIN, SalesDocument("factura", e.cust, [DocLine("Tela", D(96), D(10), product_id=e.tela)]))
    e.svc.issue(ADMIN, sale)
    assert e.check() == D("0.5")
    e.svc.rectify(ADMIN, sale, "Error")
    assert e.check() == D("96.5")


def test_dos_cortes_a_la_vez_no_gastan_dos_veces(e):
    errors = []

    def cut():
        try:
            e.inv.cut(ADMIN, 1, Cut(D(60)))
        except ConflictError as exc:
            errors.append(str(exc))
    threads = [threading.Thread(target=cut) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(errors) == 1 and "solo quedan 40 m" in errors[0] and e.check() == D(40)


def test_pantalla(app, e, messages, monkeypatch):  # noqa: F811
    order(e, "95")
    win = MainWindow(AuthService(e.f), ADMIN, e.f, None, 0)
    view = win.findChild(InventoryView)
    win.menu.setCurrentRow([win.menu.item(i).text() for i in range(win.menu.count())].index("Inventario"))
    win.show()
    assert text(view.stock_table)[0][4:7] == ["100", "95", "5"]

    def entry(dlg):
        dlg.qty.setValue(20)
        dlg.lot.supplier_lot.setText("L-88")
        dlg.lot.location.setText("Estante 2")
        shot(dlg, "entrada_rollo")
        return OK
    monkeypatch.setattr(MovementDialog, "exec", entry)
    view.stock_table.selectRow(0)
    view.move("entrada")
    assert e.check() == D(120)
    view.stock_table.selectRow(0)
    view.move("ajuste")
    assert "por rollos" in messages[-1][1] and view.tabs.currentWidget() is view.rolls
    rolls = view.rolls
    assert [r[3] for r in text(rolls.table)] == ["", "L-88"]

    def cut(dlg):
        dlg.length.setValue(26)
        dlg.keep.setChecked(True)
        dlg.rem_width.setValue(70)
        dlg.rem_length.setValue(1)
        dlg.show()
        assert "Se gastan 25,5 m y el retal cuenta como 0,5 m" in dlg.result.text()
        shot(dlg, "corte")
        return OK
    monkeypatch.setattr(CutDialog, "exec", cut)
    rolls.table.selectRow(0)
    rolls.cut()
    assert messages[-1][0] == "question" and "reservada para PD-2026-0001. Libres quedan 25 m" in messages[-1][1]
    assert e.check() == D("94.5")

    def length(value, words):
        def fake(dlg):
            dlg.length.setValue(value)
            dlg.text.setText(words)
            return OK
        monkeypatch.setattr(LengthDialog, "exec", fake)
    rolls.table.selectRow(1)
    length(8, "Altillo")
    rolls.split()
    rolls.table.selectRow(1)
    length(11, "Recuento")
    rolls.count()
    assert e.check() == D("93.5")
    monkeypatch.setattr(LotDialog, "exec", lambda dlg: dlg.fields.location.setText("Sótano") or OK)
    rolls.table.selectRow(0)
    rolls.edit()
    assert text(rolls.table)[0][7] == "Sótano" and rolls.table.rowCount() == 4
    shot(win, "rollos")
    view.tabs.setCurrentWidget(view.reservations)
    assert text(view.reservations.table)[0][5] == "1,5 m"
    shot(win, "reservas")
    view.tabs.setCurrentIndex(0)
    assert text(view.stock_table)[0][-1] == "FALTA COMPRAR"
    shot(win, "existencias")
    win.close()


def test_la_migracion_reserva_lo_mismo_que_emitir_el_pedido(e):
    order(e, "3")
    direct = e.svc.save_draft(ADMIN, SalesDocument("pedido", e.cust, [DocLine("Tela", D(4), D(10), product_id=e.tela)]))
    e.svc.issue(ADMIN, direct)
    expected = e.inv.reservations(ADMIN)
    assert [r.quantity for r in expected] == [D(3), D(4)]
    sql = (ROOT / "db" / "migrations" / "0009_rollos.sql").read_text(encoding="utf-8")
    with e.f() as uow, uow.conn.cursor() as cur:
        cur.execute("DELETE FROM stock_reservations")
        for part in sql[sql.index("INSERT INTO stock_reservations"):].split(";")[:2]:
            cur.execute(part)
    assert e.inv.reservations(ADMIN) == expected
