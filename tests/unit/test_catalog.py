from decimal import Decimal as D

import pytest

from tapiceria.core import permissions
from tapiceria.core.errors import (ConflictError, NotFoundError, PermissionDenied,
                                   ValidationError)
from tapiceria.core.models import User
from tapiceria.domain.product import Product, clean_product
from tapiceria.services.catalog import CatalogService
from tests.fakes import FakeUow

ADMIN = User(1, "a", "A", permissions.ADMIN)


@pytest.fixture
def env():
    uow = FakeUow()
    return CatalogService(uow), uow


def prod(**kw):
    base = dict(reference="TEL-001", name="Tela chenilla", sale_price=D("12.50"),
                cost_price=D("7"), vat_rate=D("21"), unit="m", min_stock=D("5"))
    base.update(kw)
    return Product(**base)


# ---- dominio ----
def test_clean_normaliza_y_redondea():
    p = clean_product(prod(reference=" tel-001 ", name="  X ", sale_price="12.345",
                           cost_price=D("0.004")))
    assert (p.reference, p.name) == ("TEL-001", "X")
    assert p.sale_price == D("12.35") and p.cost_price == D("0.00")  # ROUND_HALF_UP
    assert p.min_stock == D("5.000")


@pytest.mark.parametrize("kw,msg", [
    (dict(reference=""), "referencia"),
    (dict(reference="A B"), "espacios"),
    (dict(name=" "), "nombre"),
    (dict(kind="otro"), "tipo"),
    (dict(unit="cajas"), "Unidad"),
    (dict(vat_rate=D("7")), "IVA"),
    (dict(sale_price=D("-1")), "negativo"),
    (dict(cost_price="abc"), "número"),
    (dict(min_stock=D("-1")), "negativo"),
    (dict(sale_price=D("99999999")), "grande"),
])
def test_validaciones(env, kw, msg):
    svc, _ = env
    with pytest.raises(ValidationError, match=msg):
        svc.create(ADMIN, prod(**kw))


@pytest.mark.parametrize("rate", ["0", "4", "10", "21"])
def test_tipos_de_iva_validos(rate):
    assert clean_product(prod(vat_rate=D(rate))).vat_rate == D(rate)


def test_servicio_no_tiene_stock_minimo():
    assert clean_product(prod(kind="servicio", min_stock=D("9"))).min_stock == 0


def test_alerta_stock_bajo():
    assert prod(stock=D("5")).is_low_stock          # en el mínimo
    assert prod(stock=D("2")).is_low_stock
    assert not prod(stock=D("6")).is_low_stock
    assert not prod(stock=D("0"), min_stock=D("0")).is_low_stock   # sin mínimo definido
    assert not prod(kind="servicio", stock=D("0")).is_low_stock


# ---- servicio ----
def test_alta_y_duplicados(env):
    svc, uow = env
    pid = svc.create(ADMIN, prod(reference="tel-001"))
    assert svc.get(ADMIN, pid).reference == "TEL-001"
    with pytest.raises(ConflictError, match="ya pertenece"):
        svc.create(ADMIN, prod(reference="TEL-001", name="Otra"))


def test_edicion_no_toca_stock_ni_choca_consigo_misma(env):
    svc, uow = env
    pid = svc.create(ADMIN, prod())
    uow.products.rows[pid].stock = D("40")   # simula movimientos de inventario
    svc.update(ADMIN, prod(id=pid, name="Tela nueva", sale_price=D("15")))
    p = svc.get(ADMIN, pid)
    assert (p.name, p.sale_price, p.stock) == ("Tela nueva", D("15.00"), D("40"))


def test_no_convertir_en_servicio_con_existencias(env):
    svc, uow = env
    pid = svc.create(ADMIN, prod())
    uow.products.rows[pid].stock = D("3")
    with pytest.raises(ConflictError, match="existencias"):
        svc.update(ADMIN, prod(id=pid, kind="servicio"))


def test_categorias_y_filtros(env):
    svc, _ = env
    tela = svc.create_category(ADMIN, "Telas")
    svc.create_category(ADMIN, "Herrajes")
    with pytest.raises(ConflictError):
        svc.create_category(ADMIN, "Telas")
    svc.create(ADMIN, prod(category_id=tela))
    svc.create(ADMIN, prod(reference="H-1", name="Grapas", category_id=None))
    assert [p.reference for p in svc.search(ADMIN, category_id=tela)] == ["TEL-001"]
    assert svc.search(ADMIN, "grap")[0].reference == "H-1"
    assert svc.get(ADMIN, 1).category_name == "Telas"
    with pytest.raises(ValidationError, match="no existe"):
        svc.create(ADMIN, prod(reference="X", category_id=99))


def test_categoria_de_baja_no_se_puede_asignar(env):
    svc, _ = env
    cid = svc.create_category(ADMIN, "Vieja")
    svc.set_category_active(ADMIN, cid, False)
    with pytest.raises(ValidationError, match="baja"):
        svc.create(ADMIN, prod(category_id=cid))
    assert svc.list_categories(ADMIN) == []
    assert len(svc.list_categories(ADMIN, include_inactive=True)) == 1


def test_renombrar_categoria(env):
    svc, _ = env
    a = svc.create_category(ADMIN, "A")
    svc.create_category(ADMIN, "B")
    with pytest.raises(ConflictError):
        svc.rename_category(ADMIN, a, "B")
    svc.rename_category(ADMIN, a, "A2")
    with pytest.raises(NotFoundError):
        svc.rename_category(ADMIN, 99, "Z")


def test_baja_logica_y_alerta_en_busqueda(env):
    svc, uow = env
    pid = svc.create(ADMIN, prod())
    uow.products.rows[pid].stock = D("1")
    assert [p.id for p in svc.search(ADMIN, low_stock_only=True)] == [pid]
    svc.set_active(ADMIN, pid, False)
    assert svc.search(ADMIN) == []
    assert len(svc.search(ADMIN, include_inactive=True)) == 1


def test_permisos(env):
    svc, _ = env
    pid = svc.create(ADMIN, prod())
    vend, alm, conta = (User(2, "v", "V", permissions.VENDEDOR),
                        User(3, "al", "A", permissions.ALMACEN),
                        User(4, "c", "C", permissions.CONTABILIDAD))
    assert svc.get(vend, pid)                       # vendedor consulta
    with pytest.raises(PermissionDenied):
        svc.create(vend, prod(reference="X"))
    svc.create(alm, prod(reference="Y"))            # almacén edita
    with pytest.raises(PermissionDenied):
        svc.search(conta)                           # contabilidad no ve el catálogo
    with pytest.raises(PermissionDenied):
        svc.create_category(vend, "Z")
