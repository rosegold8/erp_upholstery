"""PRE-01 a PRE-05. Importes resueltos a mano; los ejemplos A, B y C son los de REQUISITOS.md."""
from dataclasses import replace
from datetime import date
from decimal import Decimal as D

import pytest

from tapiceria.core import permissions
from tapiceria.core.errors import ConflictError, PermissionDenied, ValidationError
from tapiceria.core.models import User
from tapiceria.domain.estimates import (CALCS, Component, Estimate, Fabric, FoamKg, FoamSheet, PerPiece, Piece,
                                        PieceType, calc_from_json, clean_estimate, fabric_length, foam_cost,
                                        per_sheet, price_from_margin)
from tapiceria.domain.sales import DocLine, SalesDocument
from tapiceria.reports.document_pdf import build_document_pdf
from tapiceria.services.estimates import EstimateDefaults, EstimatesService
from tests.pdf import pdf_text

from .test_sales import ADMIN, CONTA, VEND, env  # noqa: F401

STORE = User(5, "a", "Almacén", permissions.ALMACEN)
CHAIR = (Piece(D(65), D(60), 2, "Asiento"),)


def chairs(**kw):
    """6 sillas: 3,84 m a 25 € = 96,00; 3,6 kg a 9 € = 32,40; 24 tachuelas a 0,15 € = 3,60. Total, 132,00 €.
    Con un 40 % de margen, 220,00 €. Entre 6, 36,67 €, más 45 € de mano de obra: 81,67 € por silla."""
    data = dict(description="Tapizar silla", quantity=6, labour_price=D(45), margin_pct=D(40), components=(
        Component("Tela flores", D(25), Fabric(CHAIR, D(140), D(32))),
        Component("Espuma 30 kg", D(9), FoamKg(D(50), D(50), D(8), D(30))),
        Component("Tachuela", D("0.15"), PerPiece(D(4)))))
    return Estimate(**{**data, **kw})


# ---------------- PRE-01 ----------------
def test_ejemplo_a_tela_con_y_sin_dibujo():
    pieces = [Piece(D(65), D(60), 12)]
    assert fabric_length(pieces, D(140), D(32)) == D("3.840")
    assert fabric_length(pieces, D(140)) == D("3.600")


def test_piezas_distintas_comparten_fila():
    # Fila 1: 80 + 50 = 130 cm, alto 70. Fila 2: 50 cm, alto 40. Total, 110 cm.
    assert fabric_length([Piece(D(50), D(40), 2), Piece(D(80), D(70))], D(140)) == D("1.100")


def test_pieza_mas_ancha_que_la_tela():
    with pytest.raises(ValidationError, match="«Respaldo» mide 150,5 cm de ancho y la tela solo 140 cm. Divídala"):
        fabric_length([Piece(D("150.5"), D(60), 1, "Respaldo")], D(140))


# ---------------- PRE-02 ----------------
def test_ejemplo_b_espuma_por_kilo():
    assert foam_cost(D(50), D(50), D(8), D(30), D(9)) == D("5.40")
    c = clean_estimate(chairs()).components[1]
    assert (c.quantity, c.cost) == (D("3.600"), D("32.40"))


def test_espuma_por_plancha_cuenta_la_parte_gastada():
    assert per_sheet(D(50), D(50), D(200), D(100)) == 8
    assert per_sheet(D(60), D(100), D(200), D(120)) == 4       # girada: 200/100 × 120/60
    e = clean_estimate(chairs(components=(
        Component("Espuma", D(40), FoamSheet(D(50), D(50), D(200), D(100))),)))
    assert (e.components[0].quantity, e.materials_cost) == (D("0.750"), D("30.00"))    # 6 de 8
    with pytest.raises(ValidationError, match="no cabe en la plancha"):
        clean_estimate(chairs(components=(Component("E", D(40), FoamSheet(D(300), D(50), D(200), D(100))),)))


# ---------------- PRE-03 y PRE-04 ----------------
def test_ejemplo_c_margen_sobre_el_precio():
    assert price_from_margin(D(300), D(40)) == D("500.00")
    e = clean_estimate(Estimate("Sofá", 1, D(0), D(40), (Component("Materiales", D(300), PerPiece(D(1))),)))
    assert (e.materials_cost, e.margin, e.unit_price) == (D("300.00"), D("200.00"), D("500.00"))
    assert (e.real_margin_pct, e.markup_pct) == (D("40.00"), D("66.67"))


def test_trabajo_completo_la_mano_de_obra_se_suma_sin_margen():
    e = clean_estimate(chairs())
    assert [c.cost for c in e.components] == [D("96.00"), D("32.40"), D("3.60")]
    assert (e.materials_cost, e.labour_total, e.unit_price, e.total) == \
        (D("132.00"), D("270.00"), D("81.67"), D("490.02"))
    assert e.margin == D("88.02")


def test_precio_puesto_a_mano_muestra_lo_que_se_gana_o_se_pierde():
    e = clean_estimate(chairs(fixed_price=D(70)))              # 420 − 270 − 132 = 18
    assert (e.unit_price, e.margin, e.real_margin_pct) == (D("70.00"), D("18.00"), D("12.00"))
    assert clean_estimate(chairs(fixed_price=D(60))).margin == D("-42.00")


@pytest.mark.parametrize("change, message", [
    (dict(description=" "), "Describa el trabajo"), (dict(quantity="1.5"), "número entero"),
    (dict(quantity=0), "mayor que cero"), (dict(margin_pct=D(100)), "demasiado grande"),
    (dict(components=(Component("Tela", D(1), Fabric((), D(140))),)), "al menos una pieza"),
    (dict(components=(Component("Tela", D(1), Fabric(CHAIR, D(0))),)), "Ancho útil"),
    (dict(components=(Component("", D(1), PerPiece()),)), "descripción"),
    (dict(quantity=999, components=(Component("T", D(1), Fabric((Piece(D(5), D(5), 99),), D(140))),)), "5000"),
])
def test_datos_que_no_valen(change, message):
    with pytest.raises(ValidationError, match=message):
        clean_estimate(chairs(**change))


def test_el_calculo_se_guarda_y_se_recupera_igual():
    sheet = Component("P", D(40), FoamSheet(D(50), D(50), D(200), D(100)))
    parts = clean_estimate(chairs(components=chairs().components + (sheet,))).components
    assert {c.calc.kind for c in parts} == set(CALCS)
    for c in parts:
        assert calc_from_json(c.calc.kind, c.calc.to_json()) == c.calc


# ---------------- dentro del documento ----------------
def quote(e, estimate=None, actor=ADMIN, **line):
    return e.svc.save_draft(actor, SalesDocument("presupuesto", e.cust, [
        DocLine(estimate=estimate or chairs(), **line)]))


def test_la_linea_sale_del_calculo_y_no_de_lo_que_llegue(env):  # noqa: F811
    did = quote(env, description="Otra", unit_price=D(1), quantity=D(9))
    d = env.svc.get(ADMIN, did)
    ln = d.lines[0]
    assert (ln.description, ln.quantity, ln.unit_price, d.subtotal) == \
        ("Tapizar silla", D(6), D("81.67"), D("490.02"))
    ln.unit_price = D(1)                                        # sin tocar el cálculo no se cambia el precio
    env.svc.save_draft(ADMIN, d)
    assert env.svc.get(ADMIN, did).subtotal == D("490.02")
    assert EstimatesService(env.uow).get(VEND, ln.estimate_id).margin == D("88.02")


def test_editar_no_cambia_el_calculo_que_comparte_el_presupuesto(env):  # noqa: F811
    did = quote(env)
    first = env.svc.get(ADMIN, did).lines[0].estimate_id
    env.svc.issue(ADMIN, did)
    oid = env.svc.convert(ADMIN, did)
    order = env.svc.get(ADMIN, oid)
    assert order.lines[0].estimate_id == first
    order.lines[0].estimate = chairs(quantity=4)
    env.svc.save_draft(ADMIN, order)
    second = env.svc.get(ADMIN, oid).lines[0].estimate_id
    assert set(env.uow.estimates.rows) == {first, second}
    assert env.uow.estimates.rows[first].quantity == 6
    order = env.svc.get(ADMIN, oid)
    order.lines[0].estimate = chairs(quantity=2)
    env.svc.save_draft(ADMIN, order)
    assert len(env.uow.estimates.rows) == 2                     # el sustituido ya no lo usaba nadie
    env.svc.delete_draft(ADMIN, oid)
    assert set(env.uow.estimates.rows) == {first}


def test_no_se_usa_el_calculo_de_otro_documento(env):  # noqa: F811
    quote(env)
    with pytest.raises(ValidationError, match="no es de este documento"):
        env.svc.save_draft(ADMIN, SalesDocument("presupuesto", env.cust, [DocLine("X", estimate_id=1)]))


def test_un_adelanto_y_la_factura_final_salen_del_calculo(env):  # noqa: F811
    did = quote(env)
    env.svc.issue(ADMIN, did)
    oid = env.svc.convert(ADMIN, did)
    env.svc.issue(ADMIN, oid)
    assert env.svc.issue_advance(ADMIN, oid, 60).subtotal == D("294.01")
    fid = env.svc.convert(ADMIN, oid)
    env.svc.save_draft(ADMIN, env.svc.get(ADMIN, fid))
    assert env.svc.issue(ADMIN, fid).subtotal == D("196.01")
    env.svc.rectify(ADMIN, fid, "Error")
    assert env.stock() == D(100)


def test_el_pdf_no_ensena_coste_ni_margen(env, tmp_path):  # noqa: F811
    did = quote(env)
    env.svc.issue(ADMIN, did)
    pdf = pdf_text(build_document_pdf(*env.svc.for_pdf(ADMIN, did), tmp_path / "p.pdf"))
    assert "81,67" in pdf and "490,02" in pdf
    for secret in ("132,00", "88,02", "270,00", "45,00", "Tachuela", "Espuma", "argen", "oste"):
        assert secret not in pdf


# ---------------- tipos de pieza, valores propuestos y permisos ----------------
def test_tipos_de_pieza(env):  # noqa: F811
    svc = EstimatesService(env.uow)
    pid = svc.save_piece_type(ADMIN, PieceType(" Silla  comedor ", D("45")))
    with pytest.raises(ConflictError, match="Ya existe"):
        svc.save_piece_type(ADMIN, PieceType("silla comedor", D(1)))
    t = svc.piece_types(VEND)[0]
    assert (t.id, t.name, t.labour_price) == (pid, "Silla comedor", D("45.00"))
    svc.save_piece_type(ADMIN, replace(t, active=False))
    assert not svc.piece_types(VEND) and len(svc.piece_types(VEND, True)) == 1


def test_presupuestos_sin_respuesta(env):  # noqa: F811
    old, other, limit = quote(env), quote(env), quote(env)
    env.svc.issue(ADMIN, old, date(2026, 2, 22))                # 16 días antes del 10 de marzo
    env.svc.issue(ADMIN, other, date(2026, 2, 1))
    env.svc.issue(ADMIN, limit, date(2026, 2, 23))              # 15 días justos: todavía no
    quote(env)
    days, docs = env.svc.unanswered_quotes(VEND)
    assert (days, [d.id for d in docs]) == (15, [other, old])
    env.svc.accept_quote(ADMIN, other)
    assert [d.id for d in env.svc.unanswered_quotes(VEND)[1]] == [old]
    EstimatesService(env.uow).set_defaults(ADMIN, EstimateDefaults(D(35), 30))
    assert env.svc.unanswered_quotes(VEND) == (30, [])
    assert EstimatesService(env.uow).defaults(VEND).margin_pct == D("35.00")


def test_permisos(env):  # noqa: F811
    svc, did = EstimatesService(env.uow), quote(env, actor=VEND)
    eid = env.svc.get(ADMIN, did).lines[0].estimate_id
    assert svc.get(CONTA, eid).quantity == 6
    for action in (lambda: svc.get(STORE, eid), lambda: svc.piece_types(STORE),
                   lambda: svc.save_piece_type(VEND, PieceType("A", D(1))),
                   lambda: svc.set_defaults(VEND, EstimateDefaults(D(1), 1)), lambda: quote(env, actor=CONTA)):
        with pytest.raises(PermissionDenied):
            action()
