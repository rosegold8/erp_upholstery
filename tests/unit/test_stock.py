from decimal import Decimal as D

import pytest

from tapiceria.core import permissions
from tapiceria.core.errors import (ConflictError, ValidationError)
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


def test_atomicidad_si_falla_algo_no_queda_movimiento(env):
    """apply_movement valida antes de escribir: un fallo no deja datos a medias."""
    inv, uow, pid = env
    with pytest.raises(ConflictError):
        apply_movement(uow, 3, pid, "salida", "1")
    assert uow.stock.movements == [] and uow.products.rows[pid].stock == 0
