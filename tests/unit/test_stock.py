from decimal import Decimal as D

import pytest

from tapiceria.core import permissions
from tapiceria.core.errors import (ConflictError, NotFoundError, PermissionDenied,
                                   ValidationError)
from tapiceria.core.models import User
from tapiceria.domain.product import Product
from tapiceria.domain.stock import check_resulting_stock, movement_delta
from tapiceria.services.catalog import CatalogService
from tapiceria.services.inventory import InventoryService, apply_movement
from tests.fakes import FakeUow

ALM = User(3, "al", "Almacén", permissions.ALMACEN)


@pytest.fixture
def env():
    uow = FakeUow()
    uow.users.rows[3] = ALM
    admin = User(1, "a", "A", permissions.ADMIN)
    catalog, inv = CatalogService(uow), InventoryService(uow)
    pid = catalog.create(admin, Product(reference="T1", name="Tela", unit="m",
                                        sale_price=D("10"), min_stock=D("5")))
    return inv, uow, pid


# ---- dominio puro ----
@pytest.mark.parametrize("kind,qty,current,expected", [
    ("entrada", "10", D("0"), D("10")),
    ("salida", "4", D("10"), D("-4")),
    ("ajuste", "7", D("10"), D("-3")),     # contado 7, había 10
    ("ajuste", "12.5", D("10"), D("2.5")),
    ("entrada", "0.0004", D("0"), None),   # redondea a 0,000 -> inválido
])
def test_movement_delta(kind, qty, current, expected):
    if expected is None:
        with pytest.raises(ValidationError):
            movement_delta(kind, qty, current)
    else:
        assert movement_delta(kind, qty, current) == expected


@pytest.mark.parametrize("kind,qty", [("entrada", "0"), ("salida", "-1"), ("entrada", "abc"),
                                       ("ajuste", "-2"), ("devolucion", "1")])
def test_movement_delta_invalido(kind, qty):
    with pytest.raises(ValidationError):
        movement_delta(kind, qty, D("5"))


def test_ajuste_sin_diferencia_se_rechaza():
    with pytest.raises(ValidationError, match="nada que ajustar"):
        movement_delta("ajuste", "5", D("5"))


def test_stock_resultante():
    assert check_resulting_stock(D("5"), D("-5"), False) == 0
    with pytest.raises(ConflictError, match="insuficiente"):
        check_resulting_stock(D("5"), D("-6"), False, "Tela")
    assert check_resulting_stock(D("5"), D("-6"), True) == D("-1")


# ---- servicio ----
def test_entrada_salida_y_libro_de_movimientos(env):
    inv, uow, pid = env
    assert inv.register_entry(ALM, pid, "20", "Compra", unit_cost="3.456") == D("20")
    assert inv.register_exit(ALM, pid, "8.5", "Tapizado sofá") == D("11.5")
    assert uow.products.rows[pid].stock == D("11.5")
    moves = inv.movements(ALM, pid)
    assert [(m.movement_type, m.quantity) for m in moves] == \
        [("salida", D("-8.5")), ("entrada", D("20"))]
    assert moves[1].unit_cost == D("3.46")
    assert sum(m.quantity for m in moves) == uow.products.rows[pid].stock  # libro = saldo


def test_salida_mayor_que_stock_rechazada_y_sin_efectos(env):
    inv, uow, pid = env
    inv.register_entry(ALM, pid, "3")
    with pytest.raises(ConflictError, match="Stock insuficiente de Tela"):
        inv.register_exit(ALM, pid, "3.001")
    assert uow.products.rows[pid].stock == D("3")
    assert len(uow.stock.movements) == 1


def test_stock_negativo_permitido_por_configuracion(env):
    inv, uow, pid = env
    uow.settings.values["allow_negative_stock"] = "1"
    assert inv.register_exit(ALM, pid, "2") == D("-2")


def test_ajuste_exige_motivo_y_fija_el_stock(env):
    inv, uow, pid = env
    inv.register_entry(ALM, pid, "10")
    with pytest.raises(ValidationError, match="motivo"):
        inv.adjust_to_count(ALM, pid, "8", "  ")
    assert inv.adjust_to_count(ALM, pid, "8", "Recuento anual") == D("8")
    last = inv.movements(ALM, pid)[0]
    assert (last.movement_type, last.quantity, last.reason) == ("ajuste", D("-2"), "Recuento anual")


def test_servicios_y_bajas_no_mueven_stock(env):
    inv, uow, pid = env
    admin = User(1, "a", "A", permissions.ADMIN)
    sid = CatalogService(uow).create(
        admin, Product(reference="MO", name="Mano de obra", kind="servicio", unit="h",
                       sale_price=D("30")))
    with pytest.raises(ConflictError, match="servicio"):
        inv.register_entry(ALM, sid, "1")
    CatalogService(uow).set_active(admin, pid, False)
    with pytest.raises(ConflictError, match="baja"):
        inv.register_entry(ALM, pid, "1")
    with pytest.raises(NotFoundError):
        inv.register_entry(ALM, 99, "1")


def test_alertas_de_stock_bajo_ordenadas(env):
    inv, uow, pid = env
    admin = User(1, "a", "A", permissions.ADMIN)
    p2 = CatalogService(uow).create(admin, Product(reference="T2", name="Espuma", unit="m2",
                                                   sale_price=D("5"), min_stock=D("10")))
    CatalogService(uow).create(admin, Product(reference="T3", name="Sin mínimo", sale_price=D("1")))
    inv.register_entry(ALM, pid, "5")    # 5 <= 5: alerta (margen 0)
    inv.register_entry(ALM, p2, "2")     # 2 <= 10: alerta (margen -8, más urgente)
    assert [p.reference for p in inv.low_stock_alerts(ALM)] == ["T2", "T1"]
    inv.register_entry(ALM, pid, "1")    # 6 > 5: ya no hay alerta
    assert [p.reference for p in inv.low_stock_alerts(ALM)] == ["T2"]


def test_atomicidad_si_falla_algo_no_queda_movimiento(env):
    """apply_movement valida antes de escribir: un fallo no deja datos a medias."""
    inv, uow, pid = env
    with pytest.raises(ConflictError):
        apply_movement(uow, 3, pid, "salida", "1")
    assert uow.stock.movements == [] and uow.products.rows[pid].stock == 0


def test_permisos(env):
    inv, uow, pid = env
    vend = User(2, "v", "V", permissions.VENDEDOR)
    conta = User(4, "c", "C", permissions.CONTABILIDAD)
    assert inv.stock_list(vend)                      # vendedor consulta
    with pytest.raises(PermissionDenied):
        inv.register_entry(vend, pid, "1")
    with pytest.raises(PermissionDenied):
        inv.stock_list(conta)
    with pytest.raises(PermissionDenied):
        inv.adjust_to_count(vend, pid, "1", "x")
