"""PRE-01 a PRE-05 sobre una base real, en el servicio y en la pantalla."""
import os
from decimal import Decimal as D

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6.QtWidgets")
from PySide6.QtWidgets import QDialog  # noqa: E402

from tapiceria.core.db import UnitOfWork
from tapiceria.domain.estimates import PieceType, clean_estimate
from tapiceria.domain.sales import DocLine, SalesDocument
from tapiceria.services.auth import AuthService
from tapiceria.services.catalog import CatalogService
from tapiceria.services.estimates import EstimatesService
from tapiceria.ui.estimate_dialog import EstimateDialog, MaterialDialog, PieceTypesDialog
from tapiceria.ui.main_window import MainWindow
from tapiceria.ui.sales_view import DocumentDialog, SalesView

from ..unit.test_estimates import chairs
from .test_sales_db import ADMIN, env  # noqa: F401
from .test_ui_invoicing_db import shot
from .test_ui_phase1_db import app, messages  # noqa: F401

pytestmark = pytest.mark.integration
OK = QDialog.DialogCode.Accepted


@pytest.fixture
def clean(database):
    """`env` no conoce estas tablas: se vacían antes y después."""
    def empty():
        conn = database.connect()
        with conn.cursor() as cur:
            cur.execute("SET FOREIGN_KEY_CHECKS=0")
            for t in ("estimate_components", "estimate_items", "piece_types"):
                cur.execute(f"TRUNCATE {t}")
        conn.close()
    empty()
    yield lambda sql: rows(database, sql)
    empty()


def rows(database, sql):
    with UnitOfWork(database) as uow, uow.conn.cursor() as cur:
        cur.execute(sql)
        return [tuple(r.values()) for r in cur.fetchall()]


def test_guardar_convertir_editar_y_borrar(clean, env):  # noqa: F811
    svc = EstimatesService(env.f)
    did = env.svc.save_draft(ADMIN, SalesDocument("presupuesto", env.cust, [DocLine(estimate=chairs())]))
    first = env.svc.get(ADMIN, did).lines[0].estimate_id
    saved, expected = svc.get(ADMIN, first), clean_estimate(chairs())
    assert saved.components == expected.components and saved.margin == D("88.02")
    env.svc.issue(ADMIN, did)
    oid = env.svc.convert(ADMIN, did)
    order = env.svc.get(ADMIN, oid)
    assert order.lines[0].estimate_id == first
    order.lines[0].estimate = chairs(quantity=4)
    env.svc.save_draft(ADMIN, order)
    assert len(clean("SELECT id FROM estimate_items")) == 2
    env.svc.delete_draft(ADMIN, oid)
    assert clean("SELECT id FROM estimate_items") == [(first,)]
    assert clean("SELECT COUNT(*) FROM estimate_components") == [(3,)]


def test_si_falla_no_queda_el_calculo_suelto(clean, env):  # noqa: F811
    bad = DocLine("X", estimate_id=999)
    with pytest.raises(Exception, match="no es de este documento"):
        env.svc.save_draft(ADMIN, SalesDocument("presupuesto", env.cust, [DocLine(estimate=chairs()), bad]))
    assert not clean("SELECT id FROM estimate_items")


def test_presupuestar_en_pantalla(app, clean, env, messages, monkeypatch):  # noqa: F811
    cat = CatalogService(env.f)
    tela = cat.get(ADMIN, env.tela)
    tela.cost_price, tela.usable_width_cm, tela.pattern_repeat_cm = D(25), D(140), D(32)
    cat.update(ADMIN, tela)
    win = MainWindow(AuthService(env.f), ADMIN, env.f, None, 0)
    view = win.findChild(SalesView)
    win.menu.setCurrentRow([win.menu.item(i).text() for i in range(win.menu.count())].index("Ventas y facturación"))
    win.show()

    types = PieceTypesDialog(view._estimates, ADMIN, view)
    types.name.setText("Silla de comedor")
    types.labour.setValue(45)
    types.add()
    types.add()
    assert "Ya existe" in messages[-1][1] and types.table.rowCount() == 1
    types.days.setValue(20)
    types.save_defaults()
    types.show()
    shot(types, "tipos_de_pieza")
    types.accept()
    assert view._estimates.piece_types(ADMIN) == [PieceType("Silla de comedor", D("45.00"), True, 1)]

    def material(dlg):
        dlg.show()
        if dlg._kind == "tela":
            dlg.product.setCurrentIndex(dlg.product.findData(env.tela))
            assert (dlg.width_cm.value(), dlg.repeat.value(), dlg.cost.value()) == (140, 32, 25)
            for j, v in ((1, 65), (2, 60), (3, 2)):
                dlg.pieces.cellWidget(0, j).setValue(v)
            assert "Para 6 muebles: 3,84 m, 96,00 €" in dlg.result.text()
        elif dlg._kind == "espuma":
            dlg.description.setText("Espuma de asiento")
            for w, v in zip(dlg.kg, (50, 50, 8, 30, 1)):
                w.setValue(v)
            dlg.cost.setValue(9)
            assert "3,6 kg, 32,40 €" in dlg.result.text()
        else:
            dlg.each.setValue(4)
            dlg.cost.setValue(0.15)
            dlg._accept()
            assert "descripción" in messages[-1][1]
            dlg.description.setText("Tachuelas")
        shot(dlg, f"material_{dlg._kind}")
        dlg._accept()
        return OK
    monkeypatch.setattr(MaterialDialog, "exec", material)

    def work(dlg):
        dlg.show()
        dlg.type.setCurrentIndex(1)
        assert dlg.description.text() == "Tapizar silla de comedor" and dlg.labour.value() == 45
        dlg.quantity.setValue(6)
        for kind in ("tela", "espuma", "otro"):
            dlg.add(kind)
        assert "81,67 €" in dlg.summary.text() and "490,02 €" in dlg.summary.text()
        shot(dlg, "trabajo")
        dlg._accept()
        return OK
    monkeypatch.setattr(EstimateDialog, "exec", work)

    def document(dlg):
        dlg.customer.setCurrentIndex(0)                      # uno nuevo no trae cliente puesto
        dlg.add_work()
        dlg.show()
        shot(dlg, "presupuesto_con_trabajo")
        return OK
    monkeypatch.setattr(DocumentDialog, "exec", document)
    view.new("presupuesto")
    assert view._docs[0].subtotal == D("490.02")
    did = view._docs[0].id

    full = env.svc.get(ADMIN, did)
    monkeypatch.setattr(EstimateDialog, "exec", lambda dlg: dlg.fixed.setChecked(True) or dlg.price.setValue(60)
                        or shot(dlg, "trabajo_perdida") or OK)
    dlg = DocumentDialog(full, view._customers.search(ADMIN), cat.search(ADMIN), False, view, view._estimates, ADMIN)
    dlg.table.selectRow(0)
    dlg.edit_line()
    assert dlg.lines[0].unit_price == D("60.00") and dlg.lines[0].estimate.margin == D("-42.00")

    env.svc.issue(ADMIN, did)
    seen = []
    monkeypatch.setattr(EstimateDialog, "exec", lambda dlg: seen.append(dlg) or 0)
    ro = DocumentDialog(env.svc.get(ADMIN, did), [], [], True, view, view._estimates, ADMIN)
    ro.table.selectRow(0)
    ro.show_work()
    assert "88,02 €" in seen[0].summary.text() and not seen[0].labour.isEnabled()
    MaterialDialog("tela", [], 6, seen[0].components[0], True, view)

    view.status.setCurrentIndex(view.status.findData(view.UNANSWERED))
    assert "más de 20 días" in view.info.text()
    shot(win, "ventas")
    win.close()
