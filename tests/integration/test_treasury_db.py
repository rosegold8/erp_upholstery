"""TES-01 y TES-02 contra MariaDB."""
import threading
from datetime import date
from decimal import Decimal as D

import pytest

from tapiceria.core.errors import AppError, ConflictError, NotFoundError, PermissionDenied, ValidationError
from tapiceria.domain.bank import BankAccount
from tapiceria.services.treasury import TreasuryService

from ..unit.test_bank import n43
from .test_ledger_db import ADMIN, SELLER, Y26, trial, year  # noqa: F401

pytestmark = pytest.mark.integration
MOVES = [("260410", -30600, "RECIBO LOCALES SA"), ("260705", 48400, "TRANSFERENCIA ANA F-2026-0003"),
         ("260706", -350, "COMISION"), ("260707", -20000, "CAJERO")]


@pytest.fixture
def bank(year):  # noqa: F811
    """Del año de ejemplo queda el pago del alquiler (306 €), 484 € por cobrar de la F-2026-0003 y 4.840 € por pagar."""
    year.tre = TreasuryService(year.f, lambda: year.day)
    year.bid = year.tre.save_account(ADMIN, BankAccount("Banco", "7890"))
    assert year.tre.import_statement(ADMIN, year.bid, n43(MOVES)) == (4, 0)
    year.tx = {t.concept.split()[0]: t.id for t in year.tre.transactions(ADMIN, year.bid)}
    return year


def status(e, key):
    return next(t.status for t in e.tre.transactions(ADMIN, e.bid) if t.id == e.tx[key])


def test_importar_dos_veces_no_repite(bank):
    assert bank.tre.import_statement(ADMIN, bank.bid, n43(MOVES)) == (0, 4)
    more = MOVES + [("260708", 100, "INTERESES")]
    assert bank.tre.import_statement(ADMIN, bank.bid, n43(more)) == (1, 4)
    with pytest.raises(ConflictError, match="acabada en 9999"):
        bank.tre.import_statement(ADMIN, bank.bid, n43(MOVES, account="0000009999"))
    with pytest.raises(NotFoundError):
        bank.tre.import_statement(ADMIN, 999, n43(MOVES))
    with pytest.raises(ValidationError, match="futura"):
        bank.tre.import_statement(ADMIN, bank.bid, n43([("280101", 100, "X")]))


def test_conciliar_un_pago_ya_registrado(bank):
    before = trial(bank)
    got = bank.tre.proposals(ADMIN, bank.tx["RECIBO"])
    assert (got[0].kind, got[0].ref_id, got[0].suggested) == ("registrado", bank.paid, True)
    assert status(bank, "RECIBO") == "pendiente"                       # nada se concilia solo
    bank.tre.confirm(ADMIN, bank.tx["RECIBO"], [("registrado", bank.paid)])
    assert status(bank, "RECIBO") == "conciliado" and trial(bank) == before
    assert bank.tre.detail(ADMIN, bank.tx["RECIBO"]) == "pago L1, Locales SA"
    assert bank.tre.not_in_bank(ADMIN).rows == []
    with pytest.raises(ConflictError, match="Deshaga antes la conciliación"):
        bank.acc.void_payment(ADMIN, bank.paid, "Error")
    with pytest.raises(ConflictError, match="ya no está pendiente"):
        bank.tre.confirm(ADMIN, bank.tx["RECIBO"], [("registrado", bank.paid)])
    bank.tre.undo(ADMIN, bank.tx["RECIBO"])
    assert status(bank, "RECIBO") == "pendiente" and len(bank.tre.not_in_bank(ADMIN).rows) == 1


def test_registrar_el_cobro_desde_el_banco(bank):
    got = bank.tre.proposals(ADMIN, bank.tx["TRANSFERENCIA"])
    assert [(c.kind, c.amount, c.suggested) for c in got] == [("factura", 484, True)]
    bank.tre.confirm(ADMIN, bank.tx["TRANSFERENCIA"], [(got[0].kind, got[0].ref_id)])
    assert bank.acc.open_invoices(ADMIN) == []
    pay = bank.acc.payments(ADMIN, "cobro")[0]
    assert (pay.amount, pay.paid_on, pay.method) == (484, date(2026, 7, 5), "transferencia")
    assert trial(bank)["430"] == 0 and trial(bank)["572"] == 178
    bank.tre.undo(ADMIN, bank.tx["TRANSFERENCIA"])                     # el cobro se conserva y se vuelve a proponer
    assert bank.tre.proposals(ADMIN, bank.tx["TRANSFERENCIA"])[0].kind == "registrado"


def test_pago_parcial_y_eleccion_que_no_suma(bank):
    tx = bank.tx["CAJERO"]
    got = {c.kind: c for c in bank.tre.proposals(ADMIN, tx)}
    with pytest.raises(ValidationError, match="Lo elegido suma 306.00 €"):
        bank.tre.confirm(ADMIN, tx, [("registrado", bank.paid)])
    with pytest.raises(ConflictError, match="Actualice la pantalla"):
        bank.tre.confirm(ADMIN, tx, [("factura", 9999)])
    assert status(bank, "CAJERO") == "pendiente"
    bank.tre.confirm(ADMIN, tx, [("factura", got["factura"].ref_id)], "tarjeta")
    assert bank.acc.open_purchases(ADMIN)[0].pending == 4640


def test_anotar_en_una_cuenta_y_deshacer(bank):
    bank.tre.post_to_account(ADMIN, bank.tx["COMISION"], "626", "Comisión de julio")
    bank.tre.post_to_account(ADMIN, bank.tx["CAJERO"], "550", "Retirada")
    after = trial(bank)
    assert (after["626"], after["550"], after["572"]) == (D("3.50"), 200, D("-509.50"))
    entry = bank.led.manual_entries(ADMIN)[0]
    with pytest.raises(ConflictError, match="Deshágalo en Tesorería"):
        bank.led.delete_manual(ADMIN, entry.id)
    bank.tre.undo(ADMIN, bank.tx["CAJERO"])
    assert "550" not in trial(bank)
    bank.led.close(ADMIN, date(2026, 7, 31))
    with pytest.raises(ConflictError, match="periodo contable cerrado"):
        bank.tre.undo(ADMIN, bank.tx["COMISION"])
    with pytest.raises(ConflictError, match="periodo contable cerrado"):
        bank.tre.post_to_account(ADMIN, bank.tx["CAJERO"], "550", "Retirada")
    assert (status(bank, "COMISION"), status(bank, "CAJERO")) == ("anotado", "pendiente")
    with pytest.raises(ValidationError):
        bank.tre.discard(ADMIN, bank.tx["CAJERO"], " ")
    bank.tre.discard(ADMIN, bank.tx["CAJERO"], "Gasto personal")
    assert [t.concept for t in bank.tre.transactions(ADMIN, bank.bid, True)] == [
        "TRANSFERENCIA ANA F-2026-0003", "RECIBO LOCALES SA"]


def test_dos_personas_no_concilian_el_mismo_cobro(bank):
    bank.tre.import_statement(ADMIN, bank.bid, n43([("260411", -30600, "OTRO")]))
    other = next(t.id for t in bank.tre.transactions(ADMIN, bank.bid) if t.concept == "OTRO")
    errors, barrier = [], threading.Barrier(2)

    def run(tx):
        barrier.wait()
        try:
            bank.tre.confirm(ADMIN, tx, [("registrado", bank.paid)])
        except AppError as exc:
            errors.append(exc)
    threads = [threading.Thread(target=run, args=(tx,)) for tx in (bank.tx["RECIBO"], other)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(15)
    assert len(errors) == 1


def test_prevision(bank):
    bank.day = date(2026, 8, 5)                                        # la F-2026-0003 vence el 2 de julio
    rep = bank.tre.forecast_report(ADMIN)
    assert rep.rows[0][3] == D("974.50")                               # último saldo del extracto
    assert rep.totals[1:3] == (484, 4840)
    assert rep.rows[-1][3] == D("974.50") + 484 - 4840
    assert bank.tre.forecast_report(ADMIN, D(0)).rows[-1][3] == -4356


def test_permisos(bank):
    for call in (lambda: bank.tre.accounts(SELLER), lambda: bank.tre.forecast_report(SELLER),
                 lambda: bank.tre.import_statement(SELLER, bank.bid, n43(MOVES)),
                 lambda: bank.tre.confirm(SELLER, bank.tx["RECIBO"], []), lambda: bank.tre.undo(SELLER, 1),
                 lambda: bank.tre.post_to_account(SELLER, 1, "626", "x"), lambda: bank.tre.discard(SELLER, 1, "x"),
                 lambda: bank.tre.save_account(SELLER, BankAccount("Otra"))):
        with pytest.raises(PermissionDenied):
            call()
    with pytest.raises(ConflictError, match="Ya existe"):
        bank.tre.save_account(ADMIN, BankAccount("banco"))
