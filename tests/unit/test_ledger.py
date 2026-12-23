"""CON-02 y CON-03: asientos comparados con los resueltos a mano."""
from datetime import date
from decimal import Decimal as D

import pytest

from tapiceria.core import permissions
from tapiceria.core.errors import ConflictError, ValidationError
from tapiceria.core.models import User
from tapiceria.domain.accounting import Payment
from tapiceria.domain.expenses import ExpenseLine, FixedAsset, SupplierInvoice
from tapiceria.domain.ledger import (CLOSING, Account, JournalEntry, JournalLine, SalesPart, clean_account,
                                     clean_manual, closing_entry, depreciation_entry, expense_entry, in_order,
                                     next_closing_limit, payment_entry, sales_entry, trial_balance)
from tapiceria.services.accounting import AccountingService
from tests.fakes import FakeUow

DAY = date(2026, 3, 10)
ACCOUNTS = {c: Account(c, c) for c in ("102", "572", "550")} | {"999": Account("999", "x", False)}


def lines(e):
    assert e.balanced
    return {ln.account: (ln.debit, ln.credit) for ln in e.lines}


def test_factura_con_servicio_y_producto():
    e = sales_entry(1, "factura", "F-1", DAY, "Ana", [SalesPart("servicio", D(400), D(84)),
                                                      SalesPart("producto", D(100), D(21))])
    assert lines(e) == {"430": (605, 0), "705": (0, 400), "700": (0, 100), "477": (0, 105)}
    assert e.concept == "Factura F-1, Ana"


def test_adelanto_y_factura_final_suman_el_trabajo_entero():
    first = sales_entry(1, "factura", "F-1", DAY, "Ana", [SalesPart("adelanto", D(300), D(63))])
    assert lines(first) == {"430": (363, 0), "438": (0, 300), "477": (0, 63)}
    last = sales_entry(2, "factura", "F-2", DAY, "Ana", [SalesPart("servicio", D(500), D(105)),
                                                         SalesPart("adelanto", D(-300), D(-63))])
    assert lines(last) == {"430": (242, 0), "438": (300, 0), "705": (0, 500), "477": (0, 42)}


def test_rectificativas():
    e = sales_entry(3, "rectificativa", "R-1", DAY, "Ana", [SalesPart("servicio", D(100), D(21))])
    assert lines(e) == {"430": (0, 121), "708": (100, 0), "477": (21, 0)}
    e = sales_entry(4, "rectificativa", "R-2", DAY, "Ana", [SalesPart("adelanto", D(300), D(63))])
    assert lines(e) == {"430": (0, 363), "438": (300, 0), "477": (63, 0)}


def bought(ls, held=0, kind="factura"):
    total = sum(ln.base + ln.line_vat for ln in ls)
    return SupplierInvoice(1, ls, kind, "A-1", DAY, DAY, total=total, withholding_total=D(held),
                           supplier_name="Telas SA", id=7)


def test_gastos_con_retencion_iva_parcial_e_inversion():
    ls = [ExpenseLine(1, D(300), D(21), D(63))]
    assert lines(expense_entry(bought(ls, 57), ls, {1: "621"})) == {
        "621": (300, 0), "472": (63, 0), "400": (0, 306), "4751": (0, 57)}
    ls = [ExpenseLine(1, D(100), D(21), D(21), vat_pct=D(50)),
          ExpenseLine(1, D(1000), D(21), D(210), asset_start=DAY, asset_pct=D(10))]
    assert lines(expense_entry(bought(ls), ls, {1: "628"})) == {
        "628": (D("110.50"), 0), "213": (1000, 0), "472": (D("220.50"), 0), "400": (0, 1331)}
    ls = [ExpenseLine(1, D(-40), D(21), D("-8.40"))]                       # abono del proveedor
    assert lines(expense_entry(bought(ls), ls, {1: "601"})) == {
        "601": (0, 40), "472": (0, D("8.40")), "400": (D("48.40"), 0)}


@pytest.mark.parametrize("direction, method, expected", [
    ("cobro", "efectivo", {"570": (50, 0), "430": (0, 50)}), ("cobro", "tarjeta", {"572": (50, 0), "430": (0, 50)}),
    ("pago", "transferencia", {"400": (50, 0), "572": (0, 50)}), ("pago", "efectivo", {"400": (50, 0), "570": (0, 50)})])
def test_cobros_y_pagos(direction, method, expected):
    assert lines(payment_entry(Payment(direction, D(50), method, DAY, party_name="Ana", id=1))) == expected


def test_amortizacion_del_ano_y_de_un_bien_registrado_tarde():
    asset = FixedAsset("Máquina", "", None, date(2025, 1, 1), D(10), D(3650))
    assert lines(depreciation_entry(2026, [(date(2025, 1, 1), asset)])) == {"681": (365, 0), "281": (0, 365)}
    assert lines(depreciation_entry(2026, [(DAY, asset)])) == {"681": (730, 0), "281": (0, 730)}
    assert depreciation_entry(2025, [(DAY, asset)]).lines == []


def year():
    return [sales_entry(1, "factura", "F-1", DAY, "Ana", [SalesPart("servicio", D(500), D(105))]),
            payment_entry(Payment("cobro", D(605), "efectivo", DAY, party_name="Ana", id=1)),
            sales_entry(2, "factura", "F-2", date(2027, 1, 5), "Ana", [SalesPart("servicio", D(100), D(21))])]


def test_regularizacion_y_saldos_iniciales():
    entries = in_order(year())
    assert [(e.entry_date.year, e.number) for e in entries] == [(2026, 1), (2026, 2), (2027, 1)]
    closing = closing_entry(2026, entries)
    assert closing.source == CLOSING and lines(closing) == {"705": (500, 0), "129": (0, 500)}
    for some in (entries, [*entries, closing]):                            # da igual si el año está cerrado
        rows = {r.account: (r.opening, r.debit, r.credit) for r in
                trial_balance(some, date(2027, 1, 1), date(2027, 12, 31))}
        assert rows == {"129": (-500, 0, 0), "430": (0, 121, 0), "477": (-105, 0, 21), "570": (605, 0, 0),
                        "705": (0, 0, 100)}
        assert sum(o + d - c for o, d, c in rows.values()) == 0


@pytest.mark.parametrize("ls, error", [
    ([("572", 100, 0), ("102", 0, 90)], "no cuadra"), ([("572", 100, 0)], "dos líneas"),
    ([("572", 100, 100), ("102", 0, 100)], "debe o en el haber"), ([("572", 0, 0), ("102", 0, 1)], "debe o en el haber"),
    ([("123", 1, 0), ("102", 0, 1)], "plan de cuentas"), ([("999", 1, 0), ("102", 0, 1)], "plan de cuentas"),
    ([("572", -5, 0), ("102", 0, -5)], "mayor que cero")])
def test_asientos_manuales_no_validos(ls, error):
    e = JournalEntry(DAY, "Prueba", [JournalLine(a, D(d), D(c)) for a, d, c in ls])
    with pytest.raises(ValidationError, match=error):
        clean_manual(e, ACCOUNTS, DAY)


def test_asiento_manual_fecha_y_concepto():
    ok = [JournalLine("572", D(100)), JournalLine("102", D(0), D(100))]
    assert clean_manual(JournalEntry(DAY, " Aportación ", ok), ACCOUNTS, DAY).concept == "Aportación"
    for e in (JournalEntry(DAY, " ", ok), JournalEntry(date(2026, 3, 11), "x", ok)):
        with pytest.raises(ValidationError):
            clean_manual(e, ACCOUNTS, DAY)


def test_cuentas_y_limite_del_cierre():
    assert clean_account(Account(" 6281 ", " Luz ")) == Account("6281", "Luz")
    for bad in (Account("62", "x"), Account("9000", "x"), Account("62a", "x"), Account("628", " ")):
        with pytest.raises(ValidationError):
            clean_account(bad)
    assert next_closing_limit(None, None) is None
    assert next_closing_limit(None, DAY) == next_closing_limit(date(2026, 3, 31), DAY) == date(2026, 12, 31)
    assert next_closing_limit(date(2026, 12, 31), DAY) == date(2027, 12, 31)


def test_un_cobro_en_periodo_cerrado_no_se_registra():
    uow = FakeUow()
    uow.ledger.closed = date(2026, 3, 31)
    svc = AccountingService(uow, lambda: date(2026, 4, 5))
    with pytest.raises(ConflictError, match="periodo contable cerrado"):
        svc.register_collection(User(1, "a", "A", permissions.ADMIN), 1, "10", "efectivo", DAY)
