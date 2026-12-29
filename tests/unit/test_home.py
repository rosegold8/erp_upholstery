"""Inicio: saludo, frase principal y textos de «Último hoy»."""
from datetime import date, datetime, timedelta
from decimal import Decimal as D

import pytest

from tapiceria.domain.home import EVENTS, Event, day_text, greeting, headline
from tapiceria.domain.work import WorkOrder

TODAY = date(2026, 12, 29)
AT = datetime(2026, 12, 29, 10, 30)


def work(days, name="Sofá"):
    return WorkOrder(1, 1, promised_on=None if days is None else TODAY + timedelta(days=days), description=name)


@pytest.mark.parametrize("hour,text", [(5, "Buenas noches"), (6, "Buenos días"), (13, "Buenos días"),
                                       (14, "Buenas tardes"), (20, "Buenas tardes"), (21, "Buenas noches")])
def test_saludo(hour, text):
    assert greeting(datetime(2026, 1, 1, hour)) == text


def test_primero_se_dice_lo_atrasado():
    assert headline([work(-3), work(1)], TODAY) == ("hay un trabajo atrasado", "«Sofá» debía salir el 26 de diciembre.")
    assert headline([work(-3), work(-1, "Silla")], TODAY) == (
        "hay 2 trabajos atrasados", "«Sofá» debía salir el 26 de diciembre, y hay 1 más con retraso.")
    assert headline([work(0)], TODAY)[1] == "La próxima entrega es «Sofá», hoy."
    assert headline([work(7)], TODAY)[1] == "La próxima entrega es «Sofá», el 5 de enero."
    assert "No hay entregas" in headline([work(8), work(None)], TODAY)[1]
    assert headline([], TODAY)[0] == "no hay trabajos en el taller"


def test_entrega_proxima():
    assert [d for d in (-1, 0, 7, 8, None) if work(d).is_due_soon(TODAY)] == [0, 7]
    assert not WorkOrder(1, 1, status="entregada", promised_on=TODAY).is_due_soon(TODAY)


@pytest.mark.parametrize("event,text", [
    (Event(AT, "venta_emision", doc_type="factura", number="F-2026-0001", party="Ana", amount=D("459.80")),
     "Factura F-2026-0001 emitida, Ana, 459,80 €"),
    (Event(AT, "venta_emision", doc_type="pedido", number="PD-2026-0001", party="Ana", amount=D(1250)),
     "Pedido PD-2026-0001 emitido, Ana, 1.250,00 €"),
    (Event(AT, "cobro", party="Ana", amount=D(5)), "Cobro registrado, Ana, 5,00 €"),
    (Event(AT, "orden_fase", "OT0001 Tapizado", work="Sofá"), "Sofá: terminada la fase tapizado"),
    (Event(AT, "orden_material", "OT0001 Lino: crudo: 2.500", work="Sofá"), "Sofá: gastado Lino: crudo"),
    (Event(AT, "stock_entrada", "2.500", product="Lino", unit="m"), "Entrada en el almacén: Lino, 2,5 m"),
])
def test_textos_de_hoy(event, text):
    assert event.text() == text


def test_todo_lo_que_se_cuenta_tiene_su_texto():
    for action in EVENTS:
        assert Event(AT, action, "1").text() != "1"


def test_fecha_en_palabras():
    assert day_text(date(2027, 1, 3)) == "3 de enero"
