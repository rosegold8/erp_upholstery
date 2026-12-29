"""Pantalla de ventas de la fase 2 sobre una base real (sin ventana visible)."""
import os
import sys
from decimal import Decimal as D

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6.QtWidgets")
from PySide6.QtWidgets import QDialog, QFileDialog, QInputDialog, QTableWidget  # noqa: E402

from tapiceria.core.config import DbConfig
from tapiceria.domain.sales import DocLine, SalesDocument
from tapiceria.services.auth import AuthService
from tapiceria.services.backup import BackupService
from tapiceria.ui.accounting_view import MovementsTab
from tapiceria.ui.main_window import MainWindow
from tapiceria.ui.sales_view import AdvanceDialog, DocumentDialog, RectifyDialog, SalesView

from .test_sales_db import ADMIN, env  # noqa: F401
from .test_ui_phase1_db import app, messages  # noqa: F401

pytestmark = pytest.mark.integration


def shot(widget, name):
    if os.environ.get("CAPTURAS"):
        widget.grab().save(f"{os.environ['CAPTURAS']}/{name}.png")


def test_adelanto_factura_final_pdf_y_rectificativa(app, env, messages, monkeypatch, tmp_path):  # noqa: F811
    did = env.svc.save_draft(ADMIN, SalesDocument("pedido", env.cust, [
        DocLine("Tapizar silla", D(4), D(125), product_id=env.tela)]))
    env.svc.issue(ADMIN, did)
    win = MainWindow(AuthService(env.f), ADMIN, env.f, None, 0)
    view = win.findChild(SalesView)

    def select(number):
        view.refresh()
        view.table.setCurrentCell([d.full_number for d in view._docs].index(number), 0)

    def accept(dlg):
        shot(dlg, type(dlg).__name__)
        dlg.show()
        return QDialog.DialogCode.Accepted
    monkeypatch.setattr(AdvanceDialog, "exec", accept)
    select("PD-2026-0001")
    view.advance()
    assert messages[-1] == ("information", "Factura del adelanto emitida.")
    select("PD-2026-0001")
    view.convert()
    view.table.setCurrentCell([d.status for d in view._docs].index("borrador"), 0)
    dlg = DocumentDialog(env.svc.get(ADMIN, view._selected().id), [], [], parent=view)
    assert "TOTAL 242,00 €" in dlg.totals.text()
    dlg.table.setCurrentCell(1, 0)
    dlg.remove_line()
    assert len(dlg.lines) == 2 and "adelanto" in messages[-1][1]
    shot(dlg, "documento")
    view.issue()
    assert "242,00" in messages[-1][1]
    path = tmp_path / "f.pdf"
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a: (str(path), ""))
    select("F-2026-0002")
    view.export_pdf()
    assert path.read_bytes().startswith(b"%PDF")

    def accept_one(dlg):
        dlg.reason.setText("Devuelve una silla")
        for i, w in enumerate(dlg.inputs.values()):
            w.setValue(1 if i == 0 else 0)
        return accept(dlg)
    monkeypatch.setattr(RectifyDialog, "exec", accept_one)
    select("F-2026-0002")
    view.rectify()
    assert messages[-1] == ("information", "Rectificativa emitida.")
    assert view._docs[0].total == D("151.25") and env.stock() == D("97")
    select("R-2026-0001")
    view.export_pdf()
    view.check_records()
    assert "3 registros" in messages[-1][1]
    if os.environ.get("CAPTURAS"):
        from tapiceria.reports.document_pdf import build_document_pdf
        for d in view._docs:
            if d.doc_type in ("factura", "rectificativa"):
                build_document_pdf(*env.svc.for_pdf(ADMIN, d.id), f"{os.environ['CAPTURAS']}/{d.full_number}.pdf")
        win.open_section("Ventas y facturación")
        win.show()
        shot(win, "ventas")
    win.deleteLater()


def test_la_fecha_de_entrega_y_los_datos_de_pago_se_guardan(app, env, messages):  # noqa: F811
    from datetime import date
    from dataclasses import replace
    from tapiceria.services.company import CompanyService
    company = CompanyService(env.f)
    company.save(ADMIN, replace(company.get(ADMIN), iban="ES9121000418450200051332", payment_terms="Al contado"))
    did = env.svc.save_draft(ADMIN, SalesDocument("factura", env.cust, [DocLine("Silla", D(1), D(75))]))
    customers = [type("C", (), dict(id=env.cust, name="Ana", tax_id=None))]
    dlg = DocumentDialog(env.svc.get(ADMIN, did), customers, [])
    assert not dlg.delivery.isEnabled() and dlg.value().operation_date is None
    dlg.delivered.setChecked(True)
    dlg.delivery.setDate(date(2026, 1, 2))
    shot(dlg, "entrega")
    env.svc.save_draft(ADMIN, dlg.value())
    doc = env.svc.get(ADMIN, env.svc.issue(ADMIN, did).id)
    assert doc.operation_date == date(2026, 1, 2)
    assert (doc.issuer.iban, doc.issuer.payment_terms) == ("ES9121000418450200051332", "Al contado")
    assert doc.recipient.iban == ""
    closed = DocumentDialog(doc, [], [], readonly=True)
    assert closed.delivered.isChecked() and not closed.delivery.isEnabled()
    assert DocumentDialog(SalesDocument("pedido"), [], []).value().operation_date is None


def test_la_franja_lleva_el_encargo_de_presupuesto_a_factura(app, env, messages, monkeypatch, tmp_path):  # noqa: F811
    """La franja de Ventas basta para llegar del presupuesto a la factura, y sigue al documento."""
    did = env.svc.save_draft(ADMIN, SalesDocument("presupuesto", env.cust, [DocLine("Tapizar silla", D(4), D(125))]))
    win = MainWindow(AuthService(env.f), ADMIN, env.f, None, 0)
    win.open_section("Ventas y facturación")
    view = win.findChild(SalesView)
    assert view.next.button.isHidden() and not any(b.isEnabled() for b in view.on_document)
    monkeypatch.setattr(AdvanceDialog, "exec", lambda dlg: QDialog.DialogCode.Accepted)
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a: (str(tmp_path / "f.pdf"), ""))
    view._select(did)
    seen = []
    for _ in range(7):
        seen.append(view.next.button.text())
        view.next.button.click()
    assert seen == ["Emitir (Ctrl+Enter)", "Aceptar presupuesto", "Convertir en pedido", "Emitir (Ctrl+Enter)",
                    "Facturar adelanto…", "Convertir en factura", "Emitir (Ctrl+Enter)"]
    assert view.next.button.text() == "Guardar PDF (Ctrl+P)" and view.next.title.text().startswith("F-2026-0002")
    assert not any(kind in ("warning", "critical") for kind, _ in messages)
    enabled = {a.text() for a in view.more.menu().actions() if a.data() and a.isEnabled()}
    assert enabled == {"Rectificar factura…"}
    assert win.header.summary.text() == "4 documentos, 242,00 € pendientes de cobro"      # 605 menos el adelanto del 60 %, ya cobrado


def test_los_movimientos_salen_en_la_lista_y_se_anulan(app, env, messages, monkeypatch):  # noqa: F811
    """Cobros y pagos > Movimientos enseña lo registrado, y lo anulado sale de la lista."""
    did = env.svc.save_draft(ADMIN, SalesDocument("pedido", env.cust, [DocLine("Tapizar silla", D(4), D(125))]))
    env.svc.issue(ADMIN, did)
    env.svc.issue_advance(ADMIN, did, D(60), "efectivo")
    win = MainWindow(AuthService(env.f), ADMIN, env.f, None, 0)
    tab = win.findChild(MovementsTab)
    shown = tab.findChild(QTableWidget)
    assert shown is tab.table and shown.rowCount() == 1 and shown.item(0, 5).text() == "363,00 €"
    shown.setCurrentCell(0, 0)
    monkeypatch.setattr(QInputDialog, "getText", lambda *a: ("Error", True))
    tab.void()
    assert tab.findChild(QTableWidget).rowCount() == 0
    tab.show_void.setChecked(True)
    assert "ANULADO: Error" in tab.table.item(0, 8).text()


def test_todas_las_secciones_se_abren_sin_errores(app, env, messages, monkeypatch, tmp_path):  # noqa: F811
    errors = []
    monkeypatch.setattr(sys, "excepthook", lambda kind, exc, tb: errors.append(exc))
    backups = BackupService(DbConfig(), tmp_path / "copias", uow_factory=env.f)
    win = MainWindow(AuthService(env.f), ADMIN, env.f, backups, 0)
    win.show()
    titles = [win.menu.item(i).text() for i in range(win.menu.count()) if win.menu.item(i).data(256) is not None]
    for title in titles:
        win.open_section(title)
        app.processEvents()
        assert errors == [], title
        assert win.title.text() == title
    assert len(titles) == 16 and not messages
