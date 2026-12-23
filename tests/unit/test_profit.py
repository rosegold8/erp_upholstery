"""INF-01. Importes resueltos a mano."""
from datetime import date
from decimal import Decimal as D

import pytest

from tapiceria.core import permissions
from tapiceria.core.errors import PermissionDenied, ValidationError
from tapiceria.core.models import User
from tapiceria.domain.profit import JobProfit
from tapiceria.services.reports import ReportsService
from tests.fakes import FakeUow

CONTA = User(4, "c", "Conta", permissions.CONTABILIDAD)
START, END = date(2026, 3, 1), date(2026, 3, 31)


def job(code, income, material, minutes, kind="Silla", day=10, **kw):
    return JobProfit(D(income), D(material), minutes, code, "Ana", "Tapizar", kind, day and date(2026, 3, day),
                     has_estimate=True, has_material=bool(D(material)), **kw)


@pytest.fixture
def rep():
    uow = FakeUow()
    uow.work.jobs = [job("OT0001", "490.02", "132", 540), job("OT0002", "100", "120", 60),
                     job("OT0003", "300", "90", 100, "Butaca", 31), job("OT0004", "50", "0", 0, day=None)]
    return ReportsService(uow, today=lambda: END)


def test_por_encargo(rep):
    r = rep.profit_report(CONTA, START, END)
    assert [row[4:] for row in r.rows] == [
        (D("490.02"), D(132), D("358.02"), D("73.06"), D("9.00"), D("39.78")),   # 358,02 / 9 h
        (D(100), D(120), D(-20), D("-20.00"), D("1.00"), D("-20.00")),           # se pierde dinero
        (D(300), D(90), D(210), D("70.00"), D("1.67"), D("126.00"))]             # 210 / (100/60), sin redondear antes
    assert r.totals[4:] == (D("890.02"), D(342), D("548.02"), D("61.57"), D("11.67"), D("46.97"))
    assert r.summary == []


def test_por_tipo_primero_lo_que_mas_deja(rep):
    r = rep.profit_report(CONTA, START, END, "tipo")
    assert [row[:5] for row in r.rows] == [("Silla", 2, D("590.02"), D(252), D("338.02")),
                                           ("Butaca", 1, D(300), D(90), D(210))]
    assert r.totals[:2] == ("TOTAL", 3)


def test_avisa_de_lo_que_falta(rep):
    rep._uow.work.jobs.append(job("OT0005", "10", "1", 5, order_number="PD-1", order_total=D(10), invoiced=D(8)))
    r = rep.profit_report(CONTA, START, END, include_open=True)
    assert r.rows[3][0] == "En el taller" and r.rows[3][-1] is None
    assert [(a.split(";")[0], b) for a, b in r.summary] == [
        ("Sin material anotado", "OT0004"), ("Sin tiempo anotado", "OT0004"),
        ("Facturados por un importe distinto del pedido", "PD-1 (pedido 10,00 €, facturado 8,00 €)")]


def test_vacio_permisos_y_parametros(rep):
    r = rep.profit_report(CONTA, date(2026, 1, 1), date(2026, 1, 2))
    assert r.rows == [] and r.totals[4:] == (D(0), D(0), D(0), None, D(0), None)
    for role in (permissions.VENDEDOR, permissions.ALMACEN):
        with pytest.raises(PermissionDenied):
            rep.profit_report(User(9, "x", "X", role), START, END)
    with pytest.raises(ValidationError):
        rep.profit_report(CONTA, END, START)
    with pytest.raises(ValidationError):
        rep.profit_report(CONTA, START, END, "mes")
