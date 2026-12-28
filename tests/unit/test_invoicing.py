"""FAC-01 a FAC-07 en los servicios. Importes resueltos a mano."""
from dataclasses import replace
from datetime import date
from decimal import Decimal as D

import pytest

from tapiceria.core import permissions
from tapiceria.core.errors import ConflictError, PermissionDenied, ValidationError
from tapiceria.domain.party import Party
from tapiceria.domain.sales import DocLine, SalesDocument
from tapiceria.reports.document_pdf import build_document_pdf
from tapiceria.services.accounting import AccountingService
from tapiceria.services.billing import BillingService
from tapiceria.services.company import CompanyService
from tapiceria.services.parties import PartiesService
from tests.fakes import ADDRESS
from tests.pdf import pdf_text

from .test_sales import ADMIN, VEND, env, new_invoice  # noqa: F401


def chairs(e, qty="3", price="100", product=True, doc_type="factura", customer=None):
    return e.svc.save_draft(ADMIN, SalesDocument(doc_type, customer or e.cust, [
        DocLine("Tapizar silla", D(qty), D(price), product_id=e.tela if product else None)]))


def order(e, lines=None):
    did = e.svc.save_draft(ADMIN, SalesDocument("pedido", e.cust, lines or [
        DocLine("Tapizar sofá", D(1), D(500))]))
    return e.svc.issue(ADMIN, did).id


def pending(e):
    return {i.doc_id: i.pending for i in e.uow.payments.open_invoices()}


# ---------------- FAC-01 y FAC-02 ----------------
def test_el_pdf_lleva_todo_lo_que_exige_una_factura_y_no_cambia(env, tmp_path):  # noqa: F811
    did = env.svc.save_draft(ADMIN, SalesDocument("factura", env.cust, [
        DocLine("Silla", D(3), D(100)), DocLine("Libro", D(1), D(10), vat_rate=D(4))]))
    env.svc.issue(ADMIN, did)
    parties, company = PartiesService(env.uow, "customer"), CompanyService(env.uow)
    parties.update(ADMIN, replace(parties.get(ADMIN, env.cust), name="Otra", tax_id="B82846825",
                                  address="Calle Cambiada 8"))
    company.save(ADMIN, replace(company.get(ADMIN), name="Taller Cambiado", address="Calle Nueva 9"))
    pdf = pdf_text(build_document_pdf(*env.svc.for_pdf(ADMIN, did), tmp_path / "f.pdf"))
    for text in ("FACTURA", "F-2026-0001", "10/03/2026", "EJEMPLO", "87654321X", "CALLE MAYOR 1", "07001 PALMA",
                 "Ana", "12345678Z", "Calle Luna 3", "07002 Palma", "300,00", "21 %", "63,00", "10,00", "4 %",
                 "0,40", "373,40"):
        assert text in pdf, text
    assert "CAMBIAD" not in pdf.upper() and "B82846825" not in pdf and "CALLE NUEVA" not in pdf
    assert env.svc.get(ADMIN, did).customer_name == "Ana"


# ---------------- FAC-03 ----------------
def test_sin_datos_de_la_empresa_no_se_emite(env):  # noqa: F811
    env.uow.settings.set("company_tax_id", "")
    env.uow.settings.set("company_city", "")
    did = new_invoice(env)
    with pytest.raises(ConflictError, match="NIF, población.*Datos de la empresa"):
        env.svc.issue(ADMIN, did)
    assert env.svc.get(ADMIN, did).status == "borrador" and env.stock() == D("100")


def test_importe_pequeno_sin_datos_sale_simplificada_en_su_serie(env):  # noqa: F811
    did = new_invoice(env, customer=env.cust_notax)
    assert "SIMPLIFICADA" in env.svc.simplified_notice(ADMIN, did)
    small = env.svc.issue(ADMIN, did)
    assert (small.full_number, small.fiscal_type, small.label) == \
        ("FS-2026-0001", "F2", "Factura simplificada")
    full = new_invoice(env)
    assert env.svc.simplified_notice(ADMIN, full) == ""
    assert env.svc.issue(ADMIN, full).full_number == "F-2026-0001"
    r = env.svc.get(ADMIN, env.svc.rectify(ADMIN, small.id, "x"))
    assert (r.full_number, r.fiscal_type) == ("RS-2026-0001", "R5")


# ---------------- FAC-04 y FAC-05 ----------------
def test_rectificar_una_silla_de_tres(env):  # noqa: F811
    inv = env.svc.issue(ADMIN, chairs(env))                      # 300 + 63 = 363
    line = inv.lines[0].id
    r1 = env.svc.get(ADMIN, env.svc.rectify(ADMIN, inv.id, "Devuelve una", {line: 1}))
    assert (r1.subtotal, r1.vat_total, r1.total) == (D("100.00"), D("21.00"), D("121.00"))
    assert env.svc.get(ADMIN, inv.id).status == "emitido" and env.stock() == D("98")
    assert pending(env) == {inv.id: D("242.00")}
    with pytest.raises(ConflictError, match="solo quedan 2"):
        env.svc.rectify(ADMIN, inv.id, "x", {line: 3})
    env.svc.rectify(ADMIN, inv.id, "El resto")
    assert env.svc.get(ADMIN, inv.id).status == "anulado" and env.stock() == D("100")
    with pytest.raises(ConflictError):
        env.svc.rectify(ADMIN, inv.id, "otra")


def test_la_suma_de_parciales_cuadra_al_centimo(env):  # noqa: F811
    # 3 × 0,35 con 10 % de descuento = 0,945 → 0,95. Por separado: 0,32 + 0,31 + 0,32
    did = env.svc.save_draft(ADMIN, SalesDocument("factura", env.cust, [
        DocLine("Botón", D(3), D("0.35"), D(10))]))
    inv = env.svc.issue(ADMIN, did)
    line = inv.lines[0].id
    parts = [env.svc.get(ADMIN, env.svc.rectify(ADMIN, inv.id, "x", {line: 1})) for _ in range(3)]
    assert [p.subtotal for p in parts] == [D("0.32"), D("0.31"), D("0.32")]
    assert inv.subtotal == D("0.95") and sum(p.total for p in parts) == inv.total


def test_rectificar_sin_devolver_material_y_entradas_no_validas(env):  # noqa: F811
    inv = env.svc.issue(ADMIN, chairs(env))
    for bad in ({inv.lines[0].id: 0}, {999: 1}, {inv.lines[0].id: -1}):
        with pytest.raises(ValidationError):
            env.svc.rectify(ADMIN, inv.id, "x", bad)
    env.svc.rectify(ADMIN, inv.id, "Descuento por retraso", restock=False)
    assert env.stock() == D("97")


def test_cobro_limitado_por_lo_rectificado(env):  # noqa: F811
    inv = env.svc.issue(ADMIN, chairs(env))
    env.svc.rectify(ADMIN, inv.id, "x", {inv.lines[0].id: 1})
    acc = AccountingService(env.uow, today=lambda: env.today[0])
    with pytest.raises(ConflictError, match="242,00"):
        acc.register_collection(ADMIN, env.cust, "363", "efectivo", sales_document_id=inv.id)
    acc.register_collection(ADMIN, env.cust, "242", "efectivo", sales_document_id=inv.id)
    assert pending(env) == {}


# ---------------- FAC-06: ejemplo D ----------------
def test_adelanto_del_60_y_factura_final(env):  # noqa: F811
    oid = order(env)
    _, pct, done = env.svc.advance_info(ADMIN, oid)
    assert (pct, done) == (D(60), 0)
    adv = env.svc.issue_advance(ADMIN, oid, pct, "transferencia")
    assert (adv.full_number, adv.subtotal, adv.vat_total, adv.total) == \
        ("F-2026-0001", D("300.00"), D("63.00"), D("363.00"))
    assert env.uow.payments.paid_for_document(adv.id) == D("363.00")
    assert env.svc.get(ADMIN, oid).status == "emitido"

    fid = env.svc.convert(ADMIN, oid)
    draft = env.svc.get(ADMIN, fid)
    # aunque alguien altere el descuento del adelanto en el borrador, se vuelve a calcular
    tampered = [replace(ln, line_subtotal=D(0), unit_price=D(0)) if ln.advance_id else ln
                for ln in draft.lines]
    env.svc.save_draft(ADMIN, replace(draft, lines=tampered))
    final = env.svc.issue(ADMIN, fid)
    assert (final.subtotal, final.vat_total, final.total) == (D("200.00"), D("42.00"), D("242.00"))
    assert "F-2026-0001" in final.lines[1].description
    assert env.svc.get(ADMIN, oid).status == "facturado"
    assert adv.total + final.total == D("605.00")
    assert env.uow.sales.vat_breakdown(date(2026, 1, 1), date(2026, 12, 31)) == \
        [(D("21.00"), D("500.00"), D("105.00"))]
    with pytest.raises(ConflictError, match="ya se descontó"):
        env.svc.rectify(ADMIN, adv.id, "x")
    env.svc.rectify(ADMIN, final.id, "Se cancela")
    env.svc.rectify(ADMIN, adv.id, "Se cancela")
    assert env.uow.sales.vat_breakdown(date(2026, 1, 1), date(2026, 12, 31))[0][1:] == (0, 0)


def test_adelanto_con_varios_tipos_y_limites(env):  # noqa: F811
    oid = order(env, [DocLine("Sofá", D(1), D(500)), DocLine("Otro", D(1), D(100), vat_rate=D(10))])
    with pytest.raises(PermissionDenied):
        env.svc.issue_advance(VEND, oid, 60, "efectivo")          # cobrar es de contabilidad
    adv = env.svc.issue_advance(VEND, oid, 60)
    assert [(ln.vat_rate, ln.line_subtotal, ln.line_vat) for ln in adv.lines] == \
        [(D(10), D("60.00"), D("6.00")), (D(21), D("300.00"), D("63.00"))]
    assert env.uow.payments.rows == {}
    with pytest.raises(ConflictError, match="superarían"):
        env.svc.issue_advance(ADMIN, oid, 41)
    env.svc.issue_advance(ADMIN, oid, 40)
    fid = env.svc.convert(ADMIN, oid)
    assert env.svc.issue(ADMIN, fid).total == 0                    # todo estaba adelantado
    for bad in (0, -5, 101, "x"):
        with pytest.raises(ValidationError):
            env.svc.issue_advance(ADMIN, oid, bad)


def test_adelanto_rectificado_no_se_descuenta(env):  # noqa: F811
    oid = order(env)
    adv = env.svc.issue_advance(ADMIN, oid, 60)
    fid = env.svc.convert(ADMIN, oid)
    assert env.svc.get(ADMIN, fid).total == D("242.00")
    with pytest.raises(ConflictError, match="final"):
        env.svc.issue_advance(ADMIN, oid, 10)
    env.svc.rectify(ADMIN, adv.id, "Era otro importe")
    assert env.svc.issue(ADMIN, fid).total == D("605.00")


def test_final_menor_que_el_adelanto_no_se_emite(env):  # noqa: F811
    oid = order(env)
    env.svc.issue_advance(ADMIN, oid, 60)
    fid = env.svc.convert(ADMIN, oid)
    d = env.svc.get(ADMIN, fid)
    env.svc.save_draft(ADMIN, replace(d, lines=[replace(d.lines[0], unit_price=D(200)), d.lines[1]]))
    with pytest.raises(ConflictError, match="superan"):
        env.svc.issue(ADMIN, fid)


def test_el_limite_de_simplificada_mira_el_encargo_entero(env):  # noqa: F811
    did = env.svc.save_draft(ADMIN, SalesDocument("pedido", env.cust_notax, [DocLine("Sofá", D(1), D(500))]))
    oid = env.svc.issue(ADMIN, did).id
    with pytest.raises(ValidationError, match="400 €"):
        env.svc.issue_advance(ADMIN, oid, 60)                      # 363 €, pero de un encargo de 605 €


def test_porcentaje_por_defecto(env):  # noqa: F811
    oid = order(env)
    with pytest.raises(PermissionDenied):
        env.svc.issue_advance(VEND, oid, 50, remember=True)
    env.svc.issue_advance(ADMIN, oid, "50", remember=True)
    assert env.svc.advance_info(ADMIN, oid)[1] == 50


# ---------------- FAC-07 ----------------
def test_cada_factura_deja_su_registro_encadenado(env):  # noqa: F811
    a = env.svc.issue(ADMIN, new_invoice(env))
    env.svc.rectify(ADMIN, a.id, "x")
    env.svc.issue(ADMIN, env.svc.save_draft(ADMIN, env.doc(doc_type="presupuesto")))
    rows = env.uow.billing.rows
    assert [(r.full_number, r.fiscal_type, r.total) for r in rows] == \
        [("F-2026-0001", "F1", D("24.20")), ("R-2026-0001", "R1", D("-24.20"))]
    assert rows[0].prev_hash == "" and rows[1].prev_hash == rows[0].hash
    svc = BillingService(env.uow)
    assert svc.verify(VEND) == (2, [])
    rows[0].total = D("1")
    assert "modificado" in svc.verify(VEND)[1][0]
    with pytest.raises(ConflictError):
        env.svc.issue(ADMIN, new_invoice(env, qty="1000"))         # si falla, no deja registro
    assert len(env.uow.billing.rows) == 2


def test_cliente_nuevo_con_datos_completos(env):  # noqa: F811
    cid = PartiesService(env.uow, "customer").create(ADMIN, Party(name="Bo", tax_id="B82846825", **ADDRESS))
    assert env.svc.issue(ADMIN, new_invoice(env, customer=cid)).fiscal_type == "F1"


# ---------------- PDF ----------------
def test_el_pdf_de_una_factura_dice_de_que_pedido_sale(env, tmp_path):  # noqa: F811
    oid = order(env)
    number = env.svc.get(ADMIN, oid).full_number
    did = env.svc.save_draft(ADMIN, SalesDocument("factura", env.cust, [DocLine("Tapizar sofá", D(1), D(500))]))
    assert "PEDIDO:" not in pdf_text(build_document_pdf(*env.svc.for_pdf(ADMIN, did), tmp_path / "a.pdf"))
    final = env.svc.convert(ADMIN, oid)
    text = pdf_text(build_document_pdf(*env.svc.for_pdf(ADMIN, final), tmp_path / "b.pdf"))
    assert "PEDIDO:" in text and number in text


# ---------------- FAC-09 ----------------
def test_los_datos_de_pago_quedan_fijos_al_emitir(env, tmp_path):  # noqa: F811
    company = CompanyService(env.uow)
    company.save(ADMIN, replace(company.get(ADMIN), iban="es91 2100 0418 4502 0005 1332", website="www.ejemplo.es",
                                payment_terms="Al contado"))
    did = new_invoice(env)
    env.svc.issue(ADMIN, did)
    company.save(ADMIN, replace(company.get(ADMIN), iban="", website="www.otra.es", payment_terms="A 30 días"))
    text = pdf_text(build_document_pdf(*env.svc.for_pdf(ADMIN, did), tmp_path / "f.pdf"))
    assert "ES91 2100 0418 4502 0005 1332" in text and "WWW.EJEMPLO.ES" in text and "Al contado" in text


def test_fecha_de_entrega(env):  # noqa: F811
    def draft(when, kind="factura"):
        return env.svc.save_draft(ADMIN, SalesDocument(kind, env.cust, [DocLine("Silla", D(1), D(75))],
                                                       operation_date=when))
    did = draft(date(2026, 3, 8))
    assert env.svc.issue(ADMIN, did).operation_date == date(2026, 3, 8)
    late = draft(date(2026, 3, 11))                           # la factura se emite el 10/03/2026
    with pytest.raises(ValidationError, match="posterior"):
        env.svc.issue(ADMIN, late)
    env.svc.save_draft(ADMIN, replace(env.svc.get(ADMIN, late), operation_date=None))
    assert env.svc.issue(ADMIN, late).operation_date is None
    with pytest.raises(ValidationError, match="solo se indica en las facturas"):
        draft(date(2026, 3, 8), "pedido")
