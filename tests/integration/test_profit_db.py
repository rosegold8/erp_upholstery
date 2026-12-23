"""INF-01 sobre una base real: del pedido al informe, y la pantalla."""
import os
from dataclasses import replace
from datetime import date, datetime
from decimal import Decimal as D

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6.QtWidgets")

from tapiceria.domain.estimates import Component, Estimate, PerPiece, PieceType  # noqa: E402
from tapiceria.domain.furniture import Furniture
from tapiceria.domain.rolls import Cut
from tapiceria.domain.sales import DocLine, SalesDocument
from tapiceria.reports.excel_report import build_report_xlsx
from tapiceria.reports.pdf_report import build_report_pdf
from tapiceria.services.furniture import FurnitureService
from tapiceria.services.reports import ReportsService
from tapiceria.services.work_orders import WorkOrdersService
from tapiceria.ui.reports_view import REPORTS, ReportsView

from .test_rolls_db import ADMIN, e, env  # noqa: F401
from .test_ui_invoicing_db import shot
from .test_ui_ledger_db import text
from .test_ui_phase1_db import app, messages  # noqa: F401

pytestmark = pytest.mark.integration
TODAY = date(2026, 3, 10)


def deliver(work, order_id):
    while (stage := work.detail(ADMIN, order_id).order.stage):
        work.finish_stage(ADMIN, order_id, stage)


def test_del_pedido_al_informe(app, e, messages, tmp_path):  # noqa: F811
    e.cat.update(ADMIN, replace(e.cat.get(ADMIN, e.tela), cost_price=D(12)))
    with e.f() as uow, uow.conn.cursor() as cur:
        cur.execute("DELETE FROM piece_types")
        kind = uow.estimates.insert_type(PieceType("Butaca", D(80)))
    fid = FurnitureService(e.f).save(ADMIN, Furniture(e.cust, "Sofá"))
    work = WorkOrdersService(e.f, now=lambda: datetime(2026, 3, 10, 9, 0))
    # OT1: 3 m × 12 € con un 40 % de margen (60 €) y 80 € de mano de obra = 140 €
    # OT2: vende 4 m de tela a 20 € = 80 €, y cuestan 48 €
    did = e.svc.save_draft(ADMIN, SalesDocument("pedido", e.cust, [
        DocLine(estimate=Estimate("Tapizar butaca", 1, D(80), D(40), (Component("Tela", D(12), PerPiece(D(3)), e.tela),),
                                  piece_type_id=kind)),
        DocLine("Tela para sofá", D(4), D(20), furniture_id=fid)]))
    e.svc.issue(ADMIN, did)
    work.use_material(ADMIN, 1, e.tela, lot_id=1, cut=Cut(D("3.5")))        # 42 €
    work.use_material(ADMIN, 1, e.tela, lot_id=1, cut=Cut(D(1)))
    work.return_material(ADMIN, 2)                                          # lo devuelto no cuesta
    work.add_time(ADMIN, 1, "tapizado", TODAY, 120, "Prueba")
    other = e.svc.save_draft(ADMIN, SalesDocument("pedido", e.cust, [
        DocLine("Tela", D(4), D(20), product_id=e.tela, furniture_id=fid)]))
    e.svc.issue(ADMIN, other)
    work.use_material(ADMIN, 3, e.tela, lot_id=1, cut=Cut(D(1)))            # 12 € aquí y 36 € al facturar
    deliver(work, 1)
    deliver(work, 3)
    rep = ReportsService(e.f, today=lambda: TODAY)
    r = rep.profit_report(ADMIN, TODAY, TODAY)
    assert [(row[1], *row[4:]) for row in r.rows] == [
        ("OT0001", D("140.00"), D("42.00"), D("98.00"), D("70.00"), D("2.00"), D("49.00")),
        ("OT0003", D("80.00"), D("48.00"), D("32.00"), D("40.00"), D("0.00"), None)]
    assert r.totals[4:] == (D(220), D(90), D(130), D("59.09"), D(2), D("49.00"))    # por hora, solo OT0001
    assert [row[:2] for row in rep.profit_report(ADMIN, TODAY, TODAY, "tipo").rows] == [("Butaca", 1), ("Otros trabajos", 1)]
    assert len(rep.profit_report(ADMIN, TODAY, TODAY, include_open=True).rows) == 3
    assert rep.profit_report(ADMIN, date(2026, 1, 1), date(2026, 1, 31)).rows == []

    # adelanto y factura final suman el pedido: sin aviso. Al rectificar, avisa
    e.svc.issue_advance(ADMIN, did, 60)
    inv = e.svc.issue(ADMIN, e.svc.convert(ADMIN, did))
    assert not any("distinto" in a for a, _ in rep.profit_report(ADMIN, TODAY, TODAY).summary)
    line = next(ln for ln in inv.lines if ln.description == "Tela para sofá")
    e.svc.rectify(ADMIN, inv.id, "Error", {line.id: D(1)})
    assert "PD-2026-0001 (pedido 220,00 €, facturado 200,00 €)" in rep.profit_report(ADMIN, TODAY, TODAY).summary[-1][1]
    build_report_pdf(r, rep.company_info(ADMIN), tmp_path / "r.pdf")
    build_report_xlsx(r, rep.company_info(ADMIN), tmp_path / "r.xlsx")

    view = ReportsView(rep, ADMIN)
    view.resize(1100, 600)
    view.menu.setCurrentRow([k for k, _ in REPORTS].index("profit"))
    view.date_from.setDate(TODAY)
    view.date_to.setDate(TODAY)
    view.show()
    view.generate()
    app.processEvents()
    assert text(view.table)[0][1] == "OT0001" and "Sin tiempo anotado" in view.summary.text() and not messages
    shot(view, "rentabilidad")
    view.profit_group.setCurrentIndex(1)
    view.generate()
    assert text(view.table)[0][0] == "Butaca"
