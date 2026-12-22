"""SEG-04: los cambios de datos fiscales, precios e importes guardan el valor anterior y el nuevo."""
from dataclasses import replace
from datetime import date
from decimal import Decimal as D

from tapiceria.core import permissions
from tapiceria.core.models import User
from tapiceria.domain.party import Party
from tapiceria.domain.product import Product
from tapiceria.domain.purchases import PurchaseLine, PurchaseOrder
from tapiceria.domain.sales import DocLine, SalesDocument
from tapiceria.services.catalog import CatalogService
from tapiceria.services.company import CompanyService
from tapiceria.services.parties import PartiesService
from tapiceria.services.purchases import PurchasesService
from tapiceria.services.sales import SalesService
from tests.fakes import FakeUow
from tests.unit.test_company import VALID

ADMIN = User(1, "a", "A", permissions.ADMIN)


def last(uow):
    return uow.audit.entries[-1][0], uow.audit.entries[-1][1], uow.audit.changes[-1]


def test_cliente_producto_y_empresa():
    uow = FakeUow()
    parties, catalog, company = PartiesService(uow, "customer"), CatalogService(uow), CompanyService(uow)
    cid = parties.create(ADMIN, Party(name="Ana", tax_id="12345678Z"))
    parties.update(ADMIN, replace(parties.get(ADMIN, cid), name="Ana Gil"))
    assert last(uow) == (1, "cliente_edicion", {"name": ["Ana", "Ana Gil"]})
    pid = catalog.create(ADMIN, Product("T-1", "Tela", sale_price=D("20")))
    catalog.update(ADMIN, replace(catalog.get(ADMIN, pid), sale_price=D("22.5")))
    assert last(uow) == (1, "producto_edicion", {"sale_price": ["20.00", "22.50"]})
    company.save(ADMIN, VALID)
    company.save(ADMIN, replace(VALID, address="Calle Nueva 2"))
    assert last(uow) == (1, "empresa_edicion", {"address": ["Calle Mayor 1", "Calle Nueva 2"]})
    n = len(uow.audit.entries)
    company.save(ADMIN, replace(VALID, address="Calle Nueva 2"))
    assert len(uow.audit.entries) == n                       # sin cambios no se anota nada


def test_importes_de_borradores_y_coste_al_recibir():
    uow = FakeUow()
    cid = PartiesService(uow, "customer").create(ADMIN, Party(name="Ana"))
    sid = PartiesService(uow, "supplier").create(ADMIN, Party(name="Telas SA"))
    pid = CatalogService(uow).create(ADMIN, Product("T-1", "Tela", cost_price=D("8")))
    sales = SalesService(uow)
    did = sales.save_draft(ADMIN, SalesDocument("presupuesto", cid, [DocLine("Silla", D(1), D(100))]))
    sales.save_draft(ADMIN, replace(sales.get(ADMIN, did), lines=[DocLine("Silla", D(1), D(120))]))
    assert last(uow)[2]["total"] == ["121.00", "145.20"]
    buy = PurchasesService(uow, today=lambda: date(2026, 5, 1))
    oid = buy.save_draft(ADMIN, PurchaseOrder(sid, [PurchaseLine(pid, D(5), D("9.5"))]))
    buy.send(ADMIN, oid)
    buy.receive(ADMIN, oid, {buy.get(ADMIN, oid).lines[0].id: 5})
    i = next(i for i, e in enumerate(uow.audit.entries) if e[1] == "producto_coste")
    assert uow.audit.changes[i] == {"cost_price": ["8.00", "9.50"]}
    assert uow.products.get(pid).cost_price == D("9.50")
