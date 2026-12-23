"""MUE-01 y MUE-02 en los servicios."""
import io
from dataclasses import replace
from decimal import Decimal as D

import pytest
from PIL import Image

from tapiceria.core import permissions
from tapiceria.core.errors import ConflictError, NotFoundError, PermissionDenied, ValidationError
from tapiceria.core.models import User
from tapiceria.domain.furniture import AFTER, BEFORE, Furniture
from tapiceria.domain.sales import DocLine, SalesDocument
from tapiceria.services.furniture import FurnitureService

from .test_company import image
from .test_estimates import chairs
from .test_sales import ADMIN, CONTA, VEND, env  # noqa: F401


@pytest.fixture
def e(env):  # noqa: F811
    env.fur = FurnitureService(env.uow)
    env.chair = env.fur.save(VEND, Furniture(env.cust, "  Butaca   orejera "))
    return env


def quote(e, furniture_id, customer=None, **line):
    return e.svc.save_draft(ADMIN, SalesDocument("presupuesto", customer or e.cust, [
        DocLine("Tapizar", D(1), D(100), furniture_id=furniture_id, **line)]))


def test_la_ficha_muestra_los_trabajos_de_principio_a_fin(e):
    did = quote(e, e.chair)
    e.svc.issue(ADMIN, did)
    oid = e.svc.convert(ADMIN, did)
    e.svc.issue(ADMIN, oid)
    e.svc.issue_advance(ADMIN, oid, 60)
    e.svc.issue(ADMIN, e.svc.convert(ADMIN, oid))
    item, jobs = e.fur.get(ADMIN, e.chair)
    assert (item.code, item.name, item.customer_name) == ("M0001", "Butaca orejera", "Ana")
    assert [(j.number, j.amount) for j in jobs] == [
        ("F-2026-0002", D("100.00")), ("PD-2026-0001", D("100.00")), ("PR-2026-0001", D("100.00"))]


def test_un_trabajo_calculado_conserva_su_mueble(e):
    did = quote(e, e.chair, estimate=chairs())
    d = e.svc.get(ADMIN, did)
    assert d.lines[0].furniture_id == e.chair
    other = e.fur.save(ADMIN, Furniture(e.cust, "Sillas"))
    d.lines[0].furniture_id = other                              # se cambia sin tocar el cálculo
    e.svc.save_draft(ADMIN, d)
    d = e.svc.get(ADMIN, did)
    assert d.lines[0].furniture_id == other and d.subtotal == D("490.02")


def test_el_mueble_es_de_un_solo_cliente(e):
    with pytest.raises(ConflictError, match="«Butaca orejera» es de Ana"):
        quote(e, e.chair, e.cust_notax)
    with pytest.raises(ValidationError, match="ya no existe"):
        quote(e, 99)
    f = e.fur.get(ADMIN, e.chair)[0]
    e.fur.save(ADMIN, replace(f, customer_id=e.cust_notax))      # sin trabajos se puede corregir
    quote(e, e.chair, e.cust_notax)
    with pytest.raises(ConflictError, match="cree una ficha nueva"):
        e.fur.save(ADMIN, replace(f, customer_id=e.cust))


def test_validaciones_y_baja(e):
    for bad, message in ((Furniture(0, "X"), "Elija el cliente"), (Furniture(e.cust, " "), "Describa el mueble")):
        with pytest.raises(ValidationError, match=message):
            e.fur.save(ADMIN, bad)
    e.fur.set_active(ADMIN, e.chair, False)
    assert not e.fur.search(ADMIN) and len(e.fur.search(ADMIN, include_inactive=True)) == 1


def test_fotos_reducidas_de_antes_y_despues(e):
    first = e.fur.add_photo(VEND, e.chair, BEFORE, "antes.png", image(size=(4000, 3000)))
    e.fur.add_photo(VEND, e.chair, AFTER, "despues.jpg", image("JPEG", (800, 600)))
    photos = e.fur.photos(VEND, e.chair)
    assert [(a.label, a.filename) for a in photos] == [("antes", "antes.jpg"), ("despues", "despues.jpg")]
    assert Image.open(io.BytesIO(photos[0].data)).size == (1600, 1200)
    e.fur.delete_photo(VEND, first)
    assert len(e.fur.photos(VEND, e.chair)) == 1
    with pytest.raises(NotFoundError):
        e.fur.delete_photo(VEND, first)
    for data, stage, message in ((b"%PDF-1.4", BEFORE, "solo se guardan fotos"), (b"hola", BEFORE, "PDF, JPG o PNG"),
                                 (image(), "durante", "antes o de después"),
                                 (b"\xff\xd8\xff rota", AFTER, "dañada")):
        with pytest.raises(ValidationError, match=message):
            e.fur.add_photo(ADMIN, e.chair, stage, "x", data)


def test_permisos(e):
    for action in (lambda: e.fur.search(CONTA), lambda: e.fur.save(CONTA, Furniture(e.cust, "X")),
                   lambda: e.fur.add_photo(CONTA, e.chair, BEFORE, "x", image()), lambda: e.fur.photos(CONTA, e.chair)):
        with pytest.raises(PermissionDenied):
            action()
    assert e.fur.search(User(9, "a", "A", permissions.ALMACEN))
