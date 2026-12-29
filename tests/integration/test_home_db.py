"""Inicio sobre una base real: cada cifra coincide con la lista que abre y cada rol ve solo lo suyo."""
import os
from datetime import date, datetime, timedelta
from decimal import Decimal as D

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6.QtWidgets")
from PySide6.QtWidgets import QApplication  # noqa: E402

from tapiceria.core import permissions
from tapiceria.core.config import DbConfig
from tapiceria.core.models import User
from tapiceria.domain.reports import money
from tapiceria.domain.sales import DocLine, SalesDocument
from tapiceria.services.accounting import AccountingService
from tapiceria.services.auth import AuthService
from tapiceria.services.backup import BackupService
from tapiceria.services.home import HomeService
from tapiceria.services.sales import SalesService
from tapiceria.services.work_orders import WorkOrdersService
from tapiceria.ui import theme
from tapiceria.ui.main_window import MainWindow
from tapiceria.ui.work_view import WorkView

from .test_rolls_db import ADMIN, e, env, order  # noqa: F401
from .test_ui_invoicing_db import shot
from .test_ui_phase1_db import app, messages  # noqa: F401

pytestmark = pytest.mark.integration


@pytest.fixture
def shop(e):  # noqa: F811
    """Tres pedidos (uno atrasado, uno para dentro de 2 días y uno para dentro de 20), dos facturas, una cobrada en
    parte, y un presupuesto de hace 40 días."""
    today, work = date.today(), WorkOrdersService(e.f)
    for _ in range(3):
        order(e, "1")
    for w, days in zip(sorted(work.search(ADMIN), key=lambda w: w.id), (-3, 2, 20)):
        work.update(ADMIN, w.id, today + timedelta(days=days), "")
    old = SalesService(e.f, today=lambda: today - timedelta(days=40))
    old.issue(ADMIN, old.save_draft(ADMIN, SalesDocument("presupuesto", e.cust, [DocLine("Butaca", D(1), D(100))])))
    ids = [e.svc.save_draft(ADMIN, SalesDocument("factura", e.cust, [DocLine("Silla", D(1), D(price))]))
           for price in (100, 200)]
    for i in ids:
        e.svc.issue(ADMIN, i)
    AccountingService(e.f).register_collection(ADMIN, e.cust, D(21), "efectivo", sales_document_id=ids[0])
    with e.f() as uow, uow.conn.cursor() as cur:
        cur.execute("UPDATE products SET min_stock=100000 WHERE id=%s", (e.tela,))
    return e


def window(e, role=permissions.ADMIN, backups=None):  # noqa: F811
    theme.apply(QApplication.instance())
    win = MainWindow(AuthService(e.f), User(1, "u", "U", role), e.f, backups, 0)
    win._scheduler = None
    win.resize(1100, 700)
    win.show()
    QApplication.processEvents()
    QApplication.processEvents()
    return win


def number(home, place):
    return home.figures[place].findChildren(type(home.title))[0].text()


def test_cada_cifra_coincide_con_su_pantalla(app, shop, messages):  # noqa: F811
    win = window(shop)
    home = win.stack.currentWidget()
    assert win.menu.currentItem().text() == "Inicio" and "un trabajo atrasado" in home.title.text()
    assert home.sun.number == "3" and home.sun.extra == "1 con retraso" and len(home.cards) == 3
    seen = {place: number(home, place) for place in home.figures}
    # a mano: 121 + 242 de las facturas menos los 21 cobrados
    assert seen == {"cobros": money(D(342)), "stock_bajo": "1", "sin_respuesta": "1", "entregas": "1"}

    # las pantallas pueden tener ya un filtro puesto: la lista que se abre es la de la cifra
    win.go("inventario")
    win.stack.currentWidget().search.setText("nada")
    win.go("taller")
    win.stack.currentWidget().search.setText("nada")
    home.figures["cobros"].click()
    tab = win.stack.currentWidget().customers
    assert win.title.text() == "Cobros y pagos" and sum(i.pending for i in tab._items) == D(342)
    home.figures["stock_bajo"].click()
    assert win.title.text() == "Inventario" and win.stack.currentWidget().stock_table.rowCount() == 1
    home.figures["sin_respuesta"].click()
    assert [d.doc_type for d in win.stack.currentWidget()._docs] == ["presupuesto"]
    home.figures["entregas"].click()
    assert sum(x.count() for x in win.stack.currentWidget().lists.values()) == 1
    win.go("taller")
    assert sum(x.count() for x in win.stack.currentWidget().lists.values()) == 3
    win.go("presupuestos")
    assert len(win.stack.currentWidget()._docs) == 1
    assert not messages


def test_al_volver_a_inicio_las_cifras_estan_al_dia(app, shop, monkeypatch, messages):  # noqa: F811
    win = window(shop)
    home = win.stack.currentWidget()
    opened = []
    monkeypatch.setattr(WorkView, "show_order", lambda self, order_id: opened.append(order_id))
    home.cards[0].click()                                        # la primera tarjeta es la más atrasada
    assert opened == [1] and win.title.text() == "Órdenes de trabajo"
    accounts = AccountingService(shop.f)
    accounts.register_collection(ADMIN, shop.cust, D(42), "efectivo",
                                 sales_document_id=accounts.open_invoices(ADMIN)[0].doc_id)
    win.open_section("Inicio")
    assert number(home, "cobros") == money(D(300))
    assert home.events[0].text().startswith("Cobro registrado") and "42,00 €" in home.events[0].text()


@pytest.mark.parametrize("role,places,shortcuts", [
    (permissions.ADMIN, {"cobros", "stock_bajo", "sin_respuesta", "entregas"}, 6),
    (permissions.VENDEDOR, {"stock_bajo", "sin_respuesta", "entregas"}, 3),
    (permissions.ALMACEN, {"stock_bajo", "entregas"}, 3),
    (permissions.CONTABILIDAD, {"cobros", "sin_respuesta"}, 4),
])
def test_cada_rol_ve_lo_suyo_y_cabe_en_la_ventana(app, shop, messages, role, places, shortcuts):  # noqa: F811
    win = window(shop, role)
    home = win.stack.currentWidget()
    assert set(home.figures) == places and len(home.sun.buttons) == shortcuts
    assert home.verticalScrollBar().maximum() == home.horizontalScrollBar().maximum() == 0
    assert (win.width(), win.height()) == (1100, 700)
    for b in home.sun.buttons:                                   # enteros, sin montarse, y abren algo suyo
        assert home.sun.rect().contains(b.geometry())
        assert not any(b.geometry().intersects(x.geometry()) for x in home.sun.buttons if x is not b)
        win.open_section("Inicio")
        b.click()
        assert win.title.text() != "Inicio"
    events = " ".join(x.text() for x in home.events)
    assert ("Cobro" in events) == permissions.can(role, "contabilidad.ver")
    assert ("emitid" in events) == permissions.can(role, "ventas.ver")
    assert not messages
    shot(win, f"inicio-{role}")


def test_avisa_si_no_hay_ninguna_copia(app, shop, messages, tmp_path):  # noqa: F811
    backups = BackupService(DbConfig(), tmp_path, uow_factory=shop.f)
    home = window(shop, backups=backups).stack.currentWidget()
    assert home.no_backup.isVisible() and home.verticalScrollBar().maximum() == 0
    assert not window(shop).stack.currentWidget().no_backup.isVisible()
    home = window(shop, permissions.VENDEDOR, backups).stack.currentWidget()
    assert not home.no_backup.isVisible()


def test_ultimo_hoy_no_cuenta_lo_de_ayer(app, shop):  # noqa: F811
    tomorrow = HomeService(shop.f, now=lambda: datetime.now() + timedelta(days=1))
    assert HomeService(shop.f).overview(ADMIN).events and tomorrow.overview(ADMIN).events == []
