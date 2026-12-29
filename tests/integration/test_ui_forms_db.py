"""INT-01: un presupuesto de 5 líneas se crea sin tocar el ratón, sobre una base real."""
import os
from decimal import Decimal as D

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6.QtWidgets")
from PySide6.QtCore import Qt, QTimer  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from tapiceria.services.auth import AuthService
from tapiceria.ui import theme
from tapiceria.ui.main_window import MainWindow
from tapiceria.ui.purchases_view import PurchaseDialog, PurchaseLineDialog
from tapiceria.ui.sales_view import DocumentDialog

from .test_sales_db import ADMIN, env  # noqa: F401
from .test_ui_phase1_db import app, messages  # noqa: F401

pytestmark = pytest.mark.integration
K, M = Qt.Key, Qt.KeyboardModifier


def play(keys, done):
    """Pulsa las teclas una a una en lo que tenga el foco, también dentro de los formularios que se van abriendo.
    Un texto se escribe tal cual."""
    keys = iter(keys)

    def step():
        modal = QApplication.activeModalWidget()
        if modal and QApplication.activeWindow() is not modal:
            modal.activateWindow()                  # sin escritorio, nadie lo hace al cerrarse el de encima
            QTimer.singleShot(5, step)
            return
        key = next(keys, None)
        if key is None:
            done.append(True)
            return
        QTimer.singleShot(15, step)                 # antes de pulsar: la tecla puede abrir otro formulario
        target = QApplication.activePopupWidget() or QApplication.focusWidget() or QApplication.activeWindow()
        if isinstance(key, str):
            QTest.keyClicks(target, key)
        else:
            QTest.keyClick(target, *(key if isinstance(key, tuple) else (key,)))
    QTimer.singleShot(0, step)


def line(text, quantity, price):
    """Ins; el producto se deja en «línea libre»."""
    return [K.Key_Insert, K.Key_Tab, text, K.Key_Tab, quantity, K.Key_Tab, price, K.Key_Return]


def test_presupuesto_de_cinco_lineas_sin_raton(app, env, messages):  # noqa: F811
    theme.apply(QApplication.instance())
    win = MainWindow(AuthService(env.f), ADMIN, env.f, None, 0)
    win.show()
    win.activateWindow()
    assert QTest.qWaitForWindowActive(win)
    win.open_section("Ventas y facturación")
    view = win.stack.currentWidget()
    view.table.setFocus()
    name, done = view._customers.search(ADMIN)[0].name, []
    late = QTimer(singleShot=True, interval=20000)           # si algo se atasca, la prueba falla en vez de colgarse
    late.timeout.connect(lambda: [w.reject() for w in QApplication.topLevelWidgets() if isinstance(w, DocumentDialog)])
    late.start()
    play([(K.Key_N, M.ControlModifier | M.ShiftModifier), name, K.Key_Tab,
          *line("Tapizar silla de comedor", "4", "95.50"),
          *line("Tapizar butaca", "1", "310,25"),
          *line("Cojines a medida", "6", "45"),
          *line("Retirar tapizado viejo", "2.5", "20"),
          *line("Transporte", "1", "60"),
          (K.Key_S, M.ControlModifier)], done)
    while not done:
        QTest.qWait(20)
    QTest.keyClick(win, K.Key_F24)                           # suelta Ctrl y Mayús para las pruebas siguientes
    assert late.isActive() and not messages
    [d] = view._docs
    full = env.svc.get(ADMIN, d.id)
    # a mano: 382 + 310,25 + 270 + 50 + 60 = 1.072,25; el 21 % son 225,17
    assert [ln.line_subtotal for ln in full.lines] == [D("382.00"), D("310.25"), D("270.00"), D("50.00"), D("60.00")]
    assert (full.doc_type, full.customer_name, full.subtotal, full.vat_total, full.total) == (
        "presupuesto", name, D("1072.25"), D("225.17"), D("1297.42"))
    win.close()


def test_uno_nuevo_no_trae_cliente_ni_proveedor_puestos(app, env, messages):  # noqa: F811
    win = MainWindow(AuthService(env.f), ADMIN, env.f, None, 0)
    sales, buys = (win.stack.widget(i) for i in range(win.stack.count())
           if type(win.stack.widget(i)).__name__ in ("SalesView", "PurchasesView"))
    from tapiceria.domain.purchases import PurchaseOrder
    from tapiceria.domain.sales import SalesDocument
    products = sales._catalog.search(ADMIN)
    assert DocumentDialog(SalesDocument("presupuesto"), sales._customers.search(ADMIN), products).value().customer_id == 0
    assert PurchaseDialog(PurchaseOrder(), buys._suppliers.search(ADMIN), products).value().supplier_id == 0
    dlg = PurchaseLineDialog(products)
    dlg.accept()
    assert dlg.result() == 0 and messages[-1][1] == "Seleccione un producto."
