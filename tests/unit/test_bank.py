"""TES-01 y TES-02: lectura de extractos, propuestas y previsión."""
import io
from datetime import date, datetime
from decimal import Decimal as D

import pytest
from openpyxl import Workbook

from tapiceria.core.errors import ValidationError
from tapiceria.domain.accounting import OpenItem, Payment
from tapiceria.domain.bank import (BankAccount, BankTransaction, allocate, bucket, candidates, clean_bank_account,
                                   forecast, parse_amount_text, parse_norma43)
from tapiceria.services.treasury import read_statement

DAY = date(2026, 7, 10)


def n43(moves, opening=100000, final=None, account="1234567890", currency="978"):
    """Norma 43 de ejemplo. `moves`: (fecha AAMMDD, céntimos con signo, concepto)."""
    def side(v):
        return ("1" if v < 0 else "2") + f"{abs(v):014d}"
    head = "2100" + "0001" + account
    out = [f"11{head}260701260731{side(opening)}{currency}3TALLER DE EJEMPLO".ljust(80)]
    for day, cents, concept in moves:
        out += [f"22    0001{day}{day}02000{side(cents)}{'0' * 10}{'0' * 12}".ljust(80), f"2301{concept}".ljust(80)]
    debit, credit = [-c for _, c, _ in moves if c < 0], [c for _, c, _ in moves if c > 0]
    total = opening + sum(c for _, c, _ in moves) if final is None else final
    out.append(f"33{head}{len(debit):05d}{sum(debit):014d}{len(credit):05d}{sum(credit):014d}{side(total)}{currency}".ljust(80))
    out.append(f"88{'9' * 18}{len(out):06d}".ljust(80))
    return "\r\n".join(out).encode("latin-1")


MOVES = [("260702", 36300, "TRANSFERENCIA DE ANA F-2026-0002"), ("260705", -30600, "RECIBO ALQUILER"),
         ("260705", -350, "COMISIÓN")]


def test_norma_43():
    s = read_statement(n43(MOVES))
    assert s.last4 == "7890"
    assert [(t.booked_on, t.amount, t.concept, t.balance) for t in s.transactions] == [
        (date(2026, 7, 2), D("363.00"), "TRANSFERENCIA DE ANA F-2026-0002", D("1363.00")),
        (date(2026, 7, 5), D("-306.00"), "RECIBO ALQUILER", D("1057.00")),
        (date(2026, 7, 5), D("-3.50"), "COMISIÓN", D("1053.50"))]
    assert read_statement(n43([("260702", 100, "X")], opening=-50000)).transactions[0].balance == D("-499.00")


@pytest.mark.parametrize("data, error", [
    (n43(MOVES, final=1), "incompleto"), (n43(MOVES, currency="840"), "euros"),
    (n43(MOVES)[:-80] + n43(MOVES, account="9999999999"), "varias cuentas"), (n43([]), "ningún movimiento")])
def test_norma_43_no_valida(data, error):
    with pytest.raises(ValidationError, match=error):
        read_statement(data)


def test_norma_43_danada():
    text = n43(MOVES).decode("latin-1").replace("260702", "269902")
    with pytest.raises(ValidationError, match="dañado"):
        parse_norma43(text)


def test_csv_con_cabecera_mas_abajo_y_orden_inverso():
    text = ("Titular;TALLER\r\nDesde;01/07/2026\r\n\r\nFecha operación;Fecha valor;Concepto;Importe;Saldo\r\n"
            "05/07/2026;05/07/2026;Comisión;-3,50;1.053,50\r\n02/07/2026;02/07/2026;Ana;1.363,00 €;1.057,00\r\n;;;;\r\n")
    for encoding in ("utf-8-sig", "cp1252"):
        got = read_statement(text.encode(encoding)).transactions
        assert [(t.booked_on.day, t.amount, t.concept, t.balance) for t in got] == [
            (2, D("1363.00"), "Ana", D("1057.00")), (5, D("-3.50"), "Comisión", D("1053.50"))]


def test_csv_con_cargos_y_abonos():
    got = read_statement(b"Fecha,Descripcion,Cargo,Abono\n2026-07-02,Ana,,363.00\n2026-07-05,Luz,80.10,\n").transactions
    assert [t.amount for t in got] == [D("363.00"), D("-80.10")]


def test_excel():
    book = Workbook()
    for row in (["Cuenta", "x"], ["FECHA", "CONCEPTO", "IMPORTE"], [datetime(2026, 7, 2), "Ana", 363.1], [None, None, None],
                ["05/07/2026", "Luz", -80.1]):
        book.active.append(row)
    out = io.BytesIO()
    book.save(out)
    assert [(t.booked_on.day, t.amount) for t in read_statement(out.getvalue()).transactions] == [
        (2, D("363.10")), (5, D("-80.10"))]


@pytest.mark.parametrize("data, error", [
    (b"hola", "Norma 43"), (b"%PDF-1.4", "Norma 43"), (b"PK\x03\x04roto", "Norma 43"),
    (b"\xd0\xcf\x11\xe0\xa1", ".xlsx"), (b"Fecha;Concepto;Importe\n32/07/2026;x;1", "Fila 2: no se entiende la fecha"),
    (b"Fecha;Concepto;Importe\n01/07/2026;x;", "Fila 2: falta el importe")])
def test_ficheros_no_validos(data, error):
    with pytest.raises(ValidationError, match=error):
        read_statement(data)


@pytest.mark.parametrize("text, value", [
    ("1.234,56 €", "1234.56"), ("1,234.56", "1234.56"), ("-12.5", "-12.50"), ("1.234", "1234.00"), ("12,3-", "-12.30"),
    ("+5", "5.00"), (7, "7.00"), (0.1, "0.10"), ("", None), (None, None)])
def test_importes(text, value):
    assert parse_amount_text(text) == (None if value is None else D(value))


def test_dos_movimientos_identicos_son_distintos():
    data = b"Fecha;Concepto;Importe\n01/07/2026;Tarjeta;-5\n01/07/2026;Tarjeta;-5"
    prints = [t.fingerprint for t in read_statement(data).transactions]
    assert len(set(prints)) == 2 and prints == [t.fingerprint for t in read_statement(data).transactions]


def paid(pid, amount, day, direction="cobro"):
    return Payment(direction, D(amount), "transferencia", day, customer_id=1, party_name="Ana", id=pid)


def item(doc_id, amount, due=DAY, issued=date(2026, 7, 1), number=None, kind="factura"):
    return OpenItem(doc_id, number or f"F-2026-000{doc_id}", 1, "Ana", issued, due, D(amount), D(0), kind)


def test_propone_lo_que_coincide_en_importe_y_fecha():
    t = BankTransaction(DAY, D(363), "TRANSF F 2026 0004")
    got = candidates(t, [paid(1, 363, date(2026, 6, 1)), paid(2, 363, date(2026, 7, 8)), paid(3, 50, DAY)],
                     [item(1, 363), item(4, 900), item(5, 363, issued=date(2026, 7, 11))])
    assert [(c.kind, c.ref_id, c.suggested) for c in got[:2]] == [("registrado", 2, True), ("factura", 1, True)]
    assert not any(c.suggested for c in got[2:])
    assert ("factura", 5) not in [(c.kind, c.ref_id) for c in got]     # se emitió después del movimiento
    assert got.index(next(c for c in got if c.ref_id == 4)) < got.index(next(c for c in got if c.ref_id == 3))


def test_repartir_un_movimiento():
    t = BankTransaction(DAY, D(500), "x")
    reg, a, b = candidates(t, [paid(1, 100, DAY)], [])[0], *candidates(t, [], [item(1, 300), item(2, 200)])
    a, b = sorted((a, b), key=lambda c: c.ref_id)
    assert allocate(t, [reg, a, b]) == [100, 300, 100]                 # la última queda cobrada en parte
    assert allocate(BankTransaction(DAY, D(-50), "x"), [a]) == [50]
    for chosen in ([], [a], [reg], [a, b, reg, reg, reg]):
        with pytest.raises(ValidationError):
            allocate(t, chosen)


def test_prevision_a_30_60_y_90_dias():
    assert [bucket(d, DAY) for d in (date(2026, 7, 9), DAY, None, date(2026, 8, 9), date(2026, 8, 10), date(2026, 9, 8),
                                     date(2026, 9, 9), date(2026, 10, 8), date(2026, 10, 9))] == [0, 1, 1, 1, 2, 2, 3, 3, 4]
    rows = forecast([item(1, 300, date(2026, 7, 1)), item(2, 200, date(2026, 8, 20))], [item(3, 450, DAY)], D(100), DAY)
    assert [r[1:] for r in rows] == [(300, 0, 400), (0, 450, -50), (200, 0, 150), (0, 0, 150), (0, 0, 150)]


def test_cuentas():
    assert clean_bank_account(BankAccount(" Banco ", "7890")).name == "Banco"
    for bad in (BankAccount(" "), BankAccount("Banco", "ES12"), BankAccount("Banco", "123")):
        with pytest.raises(ValidationError):
            clean_bank_account(bad)
