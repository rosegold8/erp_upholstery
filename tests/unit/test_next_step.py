"""Paso siguiente y acciones de cada documento: lo que la pantalla ofrece es lo que el servicio deja hacer."""
from decimal import Decimal as D

import pytest

from tapiceria.core.errors import ConflictError
from tapiceria.domain.purchases import PurchaseOrder
from tapiceria.domain.purchases import allowed_actions as purchase_actions
from tapiceria.domain.purchases import next_step as purchase_step
from tests.unit.test_purchases import env as purchases_env  # noqa: F401
from tests.unit.test_purchases import line_ids
from tests.unit.test_sales import ADMIN, CONTA, env  # noqa: F401


def draft(e, kind):
    return e.svc.save_draft(ADMIN, e.doc(kind))


def issued(e, kind):
    did = draft(e, kind)
    e.svc.issue(ADMIN, did)
    return did


def accepted(e, then=None):
    did = issued(e, "presupuesto")
    e.svc.accept_quote(ADMIN, did)
    if then:
        then(e.svc.convert(ADMIN, did))
    return did


def order(e, advance=False, final=None):
    did = issued(e, "pedido")
    if advance:
        e.svc.issue_advance(ADMIN, did, D(60))
    if final:
        final(e.svc.convert(ADMIN, did))
    return did


def cancelled(e, kind):
    did = issued(e, kind)
    if kind == "factura":
        e.svc.rectify(ADMIN, did, "Prueba")
    else:
        e.svc.cancel(ADMIN, did)
    return did


def advance_invoice(e, final=False):
    did = issued(e, "pedido")
    inv = e.svc.issue_advance(ADMIN, did, D(60)).id
    if final:
        e.svc.issue(ADMIN, e.svc.convert(ADMIN, did))
    return inv


def rectification(e):
    return e.svc.rectify(ADMIN, issued(e, "factura"), "Prueba")


CASES = {
    "borrador de presupuesto": (lambda e: draft(e, "presupuesto"), "emitir"),
    "borrador de pedido": (lambda e: draft(e, "pedido"), "emitir"),
    "borrador de factura": (lambda e: draft(e, "factura"), "emitir"),
    "presupuesto emitido": (lambda e: issued(e, "presupuesto"), "aceptar"),
    "presupuesto aceptado": (accepted, "convertir"),
    "presupuesto con pedido": (lambda e: accepted(e, lambda new: None), None),
    "presupuesto con el pedido anulado": (lambda e: accepted(e, lambda new: e.svc.cancel(ADMIN, new)), "convertir"),
    "pedido sin adelanto": (order, "adelanto"),
    "pedido con adelanto": (lambda e: order(e, True), "convertir"),
    "pedido con borrador de factura": (lambda e: order(e, True, lambda new: None), None),
    "pedido facturado": (lambda e: order(e, False, lambda new: e.svc.issue(ADMIN, new)), None),
    "factura emitida": (lambda e: issued(e, "factura"), "pdf"),
    "adelanto sin descontar": (advance_invoice, "pdf"),
    "adelanto descontado": (lambda e: advance_invoice(e, True), "pdf"),
    "rectificativa": (rectification, "pdf"),
    "presupuesto anulado": (lambda e: cancelled(e, "presupuesto"), None),
    "pedido anulado": (lambda e: cancelled(e, "pedido"), None),
    "factura rectificada entera": (lambda e: cancelled(e, "factura"), None),
}
ACTIONS = {
    "emitir": lambda s, i: s.issue(ADMIN, i), "aceptar": lambda s, i: s.accept_quote(ADMIN, i),
    "convertir": lambda s, i: s.convert(ADMIN, i), "adelanto": lambda s, i: s.issue_advance(ADMIN, i, D(10)),
    "rectificar": lambda s, i: s.rectify(ADMIN, i, "Prueba"), "anular": lambda s, i: s.cancel(ADMIN, i),
    "eliminar": lambda s, i: s.delete_draft(ADMIN, i),
}


@pytest.mark.parametrize("case", CASES)
def test_paso_siguiente_de_cada_documento(env, case):  # noqa: F811
    make, step = CASES[case]
    assert env.svc.options(ADMIN, make(env))[1] == step


@pytest.mark.parametrize("action", ACTIONS)
@pytest.mark.parametrize("case", CASES)
def test_solo_se_ofrece_lo_que_el_servicio_deja_hacer(env, case, action):  # noqa: F811
    did = CASES[case][0](env)
    offered = action in env.svc.options(ADMIN, did)[0]
    try:
        ACTIONS[action](env.svc, did)
        done = True
    except ConflictError:
        done = False
    assert offered == done


def test_solo_se_ofrece_lo_que_permite_el_rol(env):  # noqa: F811
    assert env.svc.options(CONTA, draft(env, "presupuesto")) == (frozenset(), None)
    assert env.svc.options(CONTA, issued(env, "factura")) == ({"rectificar"}, "pdf")


# ---------------- compras ----------------
def _sent(e, received=None):
    oid = e.sent().id
    if received:
        ids = line_ids(e, oid)
        e.svc.receive(ADMIN, oid, {ids[e.tela]: D(received), **({ids[e.espuma]: D(20)} if received == "100" else {})})
    return oid


def _cancelled(e):
    oid = e.sent().id
    e.svc.cancel(ADMIN, oid)
    return oid


PURCHASES = {
    "borrador": (lambda e: e.svc.save_draft(ADMIN, e.order()), "enviar"),
    "enviado": (_sent, "recibir"),
    "parcial": (lambda e: _sent(e, "40"), "recibir"),
    "recibido": (lambda e: _sent(e, "100"), "factura"),
    "cancelado": (_cancelled, None),
}
PURCHASE_ACTIONS = {
    "enviar": lambda e, i: e.svc.send(ADMIN, i), "eliminar": lambda e, i: e.svc.delete_draft(ADMIN, i),
    "recibir": lambda e, i: e.svc.receive(ADMIN, i, {line_ids(e, i)[e.tela]: D(1)}),
    "cancelar": lambda e, i: e.svc.cancel(ADMIN, i), "cerrar": lambda e, i: e.svc.close_partial(ADMIN, i),
    "factura": lambda e, i: e.svc.set_supplier_invoice(ADMIN, i, "A-1"),
}


@pytest.mark.parametrize("action", PURCHASE_ACTIONS)
@pytest.mark.parametrize("status", PURCHASES)
def test_compras_ofrece_lo_que_el_servicio_deja_hacer(purchases_env, status, action):  # noqa: F811
    e = purchases_env
    make, step = PURCHASES[status]
    oid = make(e)
    o = e.svc.get(ADMIN, oid)
    assert o.status == status and purchase_step(o) == step
    offered = action in purchase_actions(o)
    try:
        PURCHASE_ACTIONS[action](e, oid)
        done = True
    except ConflictError:
        done = False
    assert offered == done


def test_un_pedido_recibido_con_factura_no_pide_nada_mas():
    assert purchase_step(PurchaseOrder(status="recibido", supplier_invoice_ref="A-1")) is None
    assert purchase_step(PurchaseOrder(status="recibido", invoices="A-1")) is None
