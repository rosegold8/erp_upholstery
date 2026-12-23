"""FIS-01 a FIS-07: cálculos comparados con importes resueltos a mano."""
from datetime import date
from decimal import Decimal as D

import pytest

from tapiceria.core.errors import ValidationError
from tapiceria.domain.expenses import ExpenseLine, FixedAsset, SupplierInvoice
from tapiceria.domain.taxes import (Deadline, SalesEntry, TaxParameter, WithheldInvoice, alerts, clean_parameter,
                                    deadlines, irpf_figures, low_income_cut, model_130, model_303, next_carry,
                                    quarter_range, resolve, third_parties, vat_figures, withholding_models)
from tests.fakes import FakeTaxes

PARAMS = FakeTaxes().parameters()
P2026, P2027 = resolve(PARAMS, date(2026, 6, 30)), resolve(PARAMS, date(2027, 3, 31))
DAY = date(2026, 2, 10)


def sale(base, rate=21, kind="factura", day=DAY, tax_id="1", customer=1, delivered=None):
    base = D(base)
    return SalesEntry(1, kind, "F1", "F-1", day, delivered, customer, "Ana", tax_id, D(rate), base, base * rate / 100)


def bought(*lines, kind="factura", held=0, day=DAY, tax_id="9"):
    total = sum(ln.base + ln.line_vat for ln in lines)
    return (SupplierInvoice(1, kind=kind, posted_on=day, total=total, withholding_total=D(held),
                            supplier_name="Telas SA"), tax_id, list(lines))


def line(base, rate=21, **kw):
    base = D(base)
    return ExpenseLine(1, base, D(rate), vat=base * rate / 100, **kw)


def boxes(m, *codes):
    return [m.get(c) for c in codes]


# ---------------------------------------------------------------- parámetros (FIS-01)
def test_un_cambio_de_porcentaje_no_altera_los_periodos_anteriores():
    assert resolve(PARAMS, date(2026, 9, 30))["provisions_pct"] == 5
    assert resolve(PARAMS, date(2026, 12, 31))["provisions_pct"] == 10
    assert resolve(PARAMS, date(2026, 12, 31))["instalment_pct"] == 20
    assert resolve(PARAMS, date(2027, 3, 31))["instalment_pct"] == 19
    changed = [*PARAMS, TaxParameter("instalment_pct", date(2028, 1, 1), D(25))]
    assert resolve(changed, date(2027, 12, 31))["instalment_pct"] == 19
    assert resolve(changed, date(2028, 1, 1))["instalment_pct"] == 25


@pytest.mark.parametrize("name, value", [("instalment_pct", "101"), ("vat_annual", "2"), ("alert_days", "1.5"),
                                         ("instalment_pct", "abc"), ("otro", "1"), ("provisions_max", "-1")])
def test_parametros_no_validos(name, value):
    with pytest.raises(ValidationError):
        clean_parameter(TaxParameter(name, DAY, value))


# ---------------------------------------------------------------- 303 (FIS-02)
def test_303_resuelto_a_mano():
    f = vat_figures(
        [sale("1000"), sale("200", 10), sale("-100", kind="rectificativa"), sale("50", 0)],
        [bought(line("300"), line("100", vat_pct=D(50))), bought(line("4000", asset_start=DAY, asset_pct=D(10))),
         bought(line("500", asset_start=DAY, asset_pct=D(10))), bought(line("-40")), bought(line("80", 0), kind="recibo")], P2026)
    m = model_303(f, D("0.00"))
    assert boxes(m, "07", "09", "04", "06", "01", "03") == [1000, 210, 200, 20, 0, 0]
    assert boxes(m, "14", "15", "27") == [-100, -21, 209]
    # corrientes: 300 + la mitad de 100 + 500 (no llega a bien de inversión) -> 63 + 10,50 + 105
    assert boxes(m, "28", "29") == [850, D("178.50")]
    assert boxes(m, "30", "31", "40", "41") == [4000, 840, -40, D("-8.40")]
    assert boxes(m, "45", "46", "71") == [D("1010.10"), D("-801.10"), D("-801.10")]
    assert any("ventas sin IVA por 50" in n for n in m.notes)


def test_303_compensa_lo_pendiente_sin_pasar_de_cero():
    q = model_303(vat_figures([sale("1000")], [], P2026), D("300.00"))
    assert boxes(q, "46", "110", "78", "87", "71") == [210, 300, 210, 90, 0]
    assert next_carry({c: q.get(c) for c in ("71", "87")}, False) == 90
    assert next_carry({"71": D(-50), "87": D(0)}, False) == 50
    assert next_carry({"71": D(-50), "87": D(0)}, True) == 0           # pidió la devolución


# ---------------------------------------------------------------- 130 (FIS-03)
def test_130_acumula_y_descuenta_lo_pagado():
    a = model_130(D(10000), D(4000), [], D(20000), P2026)              # difícil justificación: 300
    assert boxes(a, "01", "02", "03", "04", "07", "19") == [10000, 4300, 5700, 1140, 1140, 1140]
    b = model_130(D(15000), D(12000), [{c: a.get(c) for c in ("07", "15", "19")}], D(20000), P2026)
    # 3.000 - 150 = 2.850; el 20 % son 570; ya se pagaron 1.140. El exceso no se devuelve ni se arrastra:
    # la casilla 12 no baja de cero y la 05 solo suma los pagos positivos
    assert boxes(b, "03", "05", "07", "12", "15", "19") == [2850, 1140, -570, 0, 0, 0]
    c = model_130(D(30000), D(14000), [{k: m.get(k) for k in ("07", "15", "19")} for m in (a, b)], D(20000), P2026)
    # 16.000 - 800 = 15.200 -> 3.040 - 1.140 = 1.900: entre los tres trimestres se pagan 3.040
    assert boxes(c, "04", "07", "15", "19") == [3040, 1900, 0, 1900]


def test_130_la_reduccion_no_aplicada_pasa_al_trimestre_siguiente():
    a = model_130(D(200), D(0), [], D(8000), {**P2026, "irpf_simplified": D(0)})
    assert boxes(a, "12", "13", "14", "19") == [40, 100, -60, -60]
    b = model_130(D(2000), D(0), [{c: a.get(c) for c in ("07", "15", "19")}], D(8000), {**P2026, "irpf_simplified": D(0)})
    assert boxes(b, "12", "14", "15", "19") == [360, 260, 60, 200]


def test_130_tope_de_gastos_y_porcentaje_nuevo():
    assert model_130(D(100000), D(0), [], D(20000), P2026).get("02") == 2000
    m = model_130(D(100000), D(0), [], D(20000), P2027)
    assert boxes(m, "02", "04") == [3000, D("18430.00")]               # 19 % de 97.000
    normal = model_130(D(1000), D(0), [], D(20000), {**P2026, "irpf_simplified": D(0)})
    assert normal.get("03") == 1000
    loss = model_130(D(100), D(400), [], D(20000), P2026)
    assert boxes(loss, "02", "03", "04", "19") == [400, -300, 0, 0]


@pytest.mark.parametrize("net, cut", [("9000", 100), ("9000.01", 75), ("11000", 50), ("12000", 25), ("12000.01", 0),
                                      (None, 0)])
def test_reduccion_por_rendimientos_bajos(net, cut):
    assert low_income_cut(D(net) if net else None, P2026) == cut


def test_gastos_del_irpf_con_amortizacion():
    asset = FixedAsset("Máquina", "Telas SA", "1", date(2026, 1, 1), D(10), D(3650), D(50))
    income, expenses = irpf_figures([sale("1000")], [bought(line("100"), line("3650", asset_start=DAY, asset_pct=D(10)))], [asset],
                                    date(2026, 1, 1), date(2026, 3, 31))
    assert (income, expenses) == (1000, 145)                           # 100 + la mitad de 90 días a 1 €


# ---------------------------------------------------------------- retenciones (FIS-07)
def test_se_retiene_al_pagar_y_en_proporcion():
    inv = WithheldInvoice("115", 1, D(300), D(57), D(306), [(date(2026, 3, 1), D(102)), (date(2026, 4, 5), D(204))])
    q1, q2 = (withholding_models([inv], *quarter_range(2026, q)) for q in (1, 2))
    assert boxes(q1[0], "01", "02", "03", "05") == [1, 100, 19, 19]
    assert boxes(q2[0], "02", "03") == [200, 38]
    assert withholding_models([inv], *quarter_range(2026, 3)) == []


# ---------------------------------------------------------------- 347 (FIS-05)
def test_347_supera_el_limite_por_nif_y_con_iva():
    s = [sale("2483.52"), sale("1000", tax_id="2", customer=2), sale("3000", tax_id="3", customer=3, delivered=DAY,
                                                                      day=date(2026, 4, 2))]
    p = [bought(line("2500")), bought(line("100"), day=date(2026, 5, 1)), bought(line("9000"), held=1),
         bought(line("9000"), kind="recibo")]
    exact = D("3005.06")
    assert sum(e.base + e.vat for e in s[:1]).quantize(D("0.01")) == exact
    s[0].vat = exact - s[0].base                                       # justo el límite: no se declara
    got = third_parties(s, p, {3: D("6000.01")}, P2026)
    assert [(t.kind, t.tax_id, t.total) for t in got] == [("venta", "3", 3630), ("compra", "9", 3146)]
    assert got[0].quarters == [3630, 0, 0, 0] and got[0].cash == D("6000.01")
    assert got[1].quarters == [3025, 121, 0, 0]
    assert third_parties(s, [], {3: D(6000)}, P2026)[0].cash == 0


# ---------------------------------------------------------------- calendario (FIS-06)
def test_plazos_y_fines_de_semana():
    got = {(d.model, d.quarter): d.due for d in deadlines(
        2026, annual_vat=False, instalments=True, withholdings={("115", 4)}, has_347=True)}
    assert got == {("303", 1): date(2026, 4, 20), ("130", 1): date(2026, 4, 20),
                   ("303", 2): date(2026, 7, 20), ("130", 2): date(2026, 7, 20),
                   ("303", 3): date(2026, 10, 20), ("130", 3): date(2026, 10, 20),
                   ("115", 4): date(2027, 1, 20),
                   ("303", 4): date(2027, 2, 1), ("130", 4): date(2027, 2, 1), ("390", 0): date(2027, 2, 1),
                   ("347", 0): date(2027, 3, 1)}                       # 30 de enero y 28 de febrero, en domingo o sábado


def test_iva_anual():
    got = [(d.model, d.quarter, d.can_file) for d in deadlines(2027, annual_vat=True, instalments=False,
                                                               withholdings=set(), has_347=False)]
    assert got == [("303", 1, False), ("303", 2, False), ("303", 3, False), ("303", 0, True)]


def test_avisa_quince_dias_antes_y_recuerda_lo_vencido():
    d = Deadline("303", "IVA", 2026, 1, date(2026, 4, 1), date(2026, 4, 20))
    assert [bool(alerts([d], day, 15)) for day in
            (date(2026, 4, 4), date(2026, 4, 5), date(2026, 5, 20), date(2026, 5, 21))] == [False, True, True, False]
    d.filed_on = date(2026, 4, 6)
    assert alerts([d], date(2026, 4, 10), 15) == []


def test_trimestres():
    assert quarter_range(2028, 1) == (date(2028, 1, 1), date(2028, 3, 31))
    assert quarter_range(2026, 4) == (date(2026, 10, 1), date(2026, 12, 31))
