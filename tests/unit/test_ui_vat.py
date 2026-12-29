"""El IVA guardado (21.00 en la base) debe aparecer seleccionado al abrir cada formulario."""
import os
from decimal import Decimal as D

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6.QtWidgets")
from PySide6.QtWidgets import QApplication  # noqa: E402

from tapiceria.domain.product import Product
from tapiceria.domain.purchases import PurchaseLine
from tapiceria.domain.sales import DocLine
from tapiceria.ui.products_view import ProductDialog
from tapiceria.ui.purchases_view import PurchaseLineDialog
from tapiceria.ui.sales_view import LineDialog


@pytest.fixture(scope="module")
def app():
    yield QApplication.instance() or QApplication([])


@pytest.mark.parametrize("rate", [D("0.00"), D("4.00"), D("10.00"), D("21.00")])
def test_los_formularios_conservan_el_iva(app, rate):
    p = Product(id=1, reference="T1", name="Tela", vat_rate=rate, sale_price=D("10"))
    assert ProductDialog([], p).vat.currentData() == rate
    assert LineDialog([p], DocLine("Tela", D(1), D(10), vat_rate=rate)).vat.currentData() == rate
    assert PurchaseLineDialog([p], PurchaseLine(1, D(1), D(1), rate)).vat.currentData() == rate
    new = PurchaseLineDialog([p])
    new.product.setCurrentIndex(0)
    assert new.vat.currentData() == rate                                # lo toma del producto


def test_los_nuevos_proponen_el_21(app):
    assert ProductDialog([]).vat.currentData() == D(21)
    assert LineDialog([]).vat.currentData() == D(21)
