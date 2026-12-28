"""Pantallas de gastos, pagos y comparación de precios sobre una base real (sin ventana visible)."""
import os
from decimal import Decimal as D

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6.QtWidgets")
from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtGui import QDesktopServices  # noqa: E402
from PySide6.QtWidgets import QDialog, QFileDialog, QInputDialog  # noqa: E402

from tapiceria.core import permissions
from tapiceria.core.models import User
from tapiceria.services.auth import AuthService
from tapiceria.ui.accounting_view import AccountingView, PaymentDialog
from tapiceria.ui.expenses_view import CategoriesDialog, ExpenseDialog, ExpenseLineDialog, ExpensesView
from tapiceria.ui.main_window import MainWindow
from tapiceria.ui.purchases_view import PricesDialog, PurchasesView
from tapiceria.ui.reports_view import REPORTS, ReportsView

from .test_expenses_db import ADMIN, PDF, env  # noqa: F401
from .test_purchases_db import env as purchases_env  # noqa: F401
from .test_ui_invoicing_db import shot
from .test_ui_phase1_db import app, messages  # noqa: F401

pytestmark = pytest.mark.integration


def test_registrar_pagar_y_consultar(app, env, messages, monkeypatch, tmp_path):  # noqa: F811
    env.received()
    win = MainWindow(AuthService(env.f), ADMIN, env.f, None, 0)
    view = win.findChild(ExpensesView)
    pdf = tmp_path / "factura.pdf"
    pdf.write_bytes(PDF)
    monkeypatch.setattr(QFileDialog, "getOpenFileNames", lambda *a: ([str(pdf)], ""))

    def fill_line(dlg):
        dlg.category.setCurrentText("Herramientas y maquinaria")
        dlg.base.setValue(100)
        dlg.asset.setChecked(True)
        dlg.asset_pct.setValue(10)
        assert dlg.vat.value() == 21
        shot(dlg, "gasto_linea")
        return QDialog.DialogCode.Accepted

    def fill_invoice(dlg):
        if dlg.lines:                                          # segundo intento, tras el aviso
            dlg.number.setText("TS-1")
            return QDialog.DialogCode.Accepted
        dlg.supplier.setCurrentText("Telas SA")
        dlg.orders.setCurrentRow(0)
        dlg.use_order()
        dlg.add_line()
        dlg.attach()
        shot(dlg, "gasto_ficha")
        return QDialog.DialogCode.Accepted
    monkeypatch.setattr(ExpenseLineDialog, "exec", fill_line)
    monkeypatch.setattr(ExpenseDialog, "exec", fill_invoice)
    view.new()
    assert messages[-1][0] == "warning" and "número de la factura" in messages[-1][1]
    [inv] = env.exp.search(ADMIN)
    assert (inv.number, inv.total, inv.attachments) == ("TS-1", D("605.00"), 1)
    assert len(env.exp.get(ADMIN, inv.id).order_ids) == 1

    # abrir la ficha y su documento
    opened = []
    monkeypatch.setattr(QDesktopServices, "openUrl", lambda url: opened.append(url.toLocalFile()) or True)

    def open_doc(dlg):
        assert dlg.orders.item(0).checkState() == Qt.CheckState.Checked
        dlg.open_document(dlg.documents.item(0))
        return QDialog.DialogCode.Rejected
    monkeypatch.setattr(ExpenseDialog, "exec", open_doc)
    view.table.setCurrentCell(0, 0)
    view.open()
    assert open(opened[0], "rb").read() == PDF

    # pagar una parte desde Contabilidad
    acc = win.findChild(AccountingView)
    acc.refresh_all()

    def pay(dlg):
        assert "TS-1" in dlg.target.currentText() and dlg.amount.value() == 605
        dlg.amount.setValue(105)
        return QDialog.DialogCode.Accepted
    monkeypatch.setattr(PaymentDialog, "exec", pay)
    acc.suppliers.item_table.setCurrentCell(0, 0)
    acc.suppliers.register(from_item=True)
    assert env.exp.get(ADMIN, inv.id).pending == D("500.00")
    view.refresh()
    win.menu.setCurrentRow(win.menu.row(win.menu.findItems("Gastos", Qt.MatchFlag.MatchExactly)[0]))
    shot(win, "gastos")
    view.table.setCurrentCell(0, 0)
    monkeypatch.setattr(QInputDialog, "getText", lambda *a: ("Error", True))
    view.void()
    assert "tiene pagos" in messages[-1][1]

    reports = win.findChild(ReportsView)
    for key in ("expenses", "assets"):
        reports.menu.setCurrentRow([k for k, _ in REPORTS].index(key))
        assert len(reports.generate().rows) == 1
    purchases = win.findChild(PurchasesView)
    purchases.refresh()
    assert purchases.table.item(0, 6).text() == "TS-1"

    def prices(dlg):
        dlg.product.setCurrentIndex(dlg.product.findData(env.tela))
        assert dlg.table.item(0, 1).text() == "4,00 €" and dlg.empty.isHidden()
        shot(dlg, "precios")
    monkeypatch.setattr(PricesDialog, "exec", prices)
    purchases.compare_prices()


def test_categorias(app, env, messages):  # noqa: F811
    dlg = CategoriesDialog(env.exp, ADMIN)
    dlg.name.setText("Vehículo")
    dlg.vat_pct.setValue(50)
    dlg.save()
    row = [c.name for c in dlg._rows].index("Vehículo")
    dlg.table.setCurrentCell(row, 0)
    dlg.expense_pct.setValue(0)
    dlg.save()
    c = next(c for c in env.exp.categories(ADMIN) if c.name == "Vehículo")
    assert (c.vat_pct, c.expense_pct) == (D(50), D(0)) and messages == []


@pytest.mark.parametrize("role, visible", [(permissions.CONTABILIDAD, True), (permissions.ALMACEN, False)])
def test_cada_rol_ve_lo_suyo(app, env, messages, role, visible):  # noqa: F811
    win = MainWindow(AuthService(env.f), User(1, "u", "U", role), env.f, None, 0)
    assert (win.findChild(ExpensesView) is not None) == visible
    assert messages == []
