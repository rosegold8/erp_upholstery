"""GAS-01 a GAS-05 y COM-01 contra MariaDB."""
import threading
from datetime import date
from decimal import Decimal as D

import pytest

from tapiceria.core import permissions
from tapiceria.core.errors import AppError, ConflictError, NotFoundError, ValidationError
from tapiceria.core.models import User
from tapiceria.domain.expenses import ExpenseCategory, ExpenseLine, SupplierInvoice
from tapiceria.domain.party import Party
from tapiceria.domain.purchases import PurchaseLine, PurchaseOrder
from tapiceria.services.accounting import AccountingService
from tapiceria.services.backup import BackupService, find_tool
from tapiceria.services.expenses import ExpensesService, vat_deductible
from tapiceria.services.parties import PartiesService
from tapiceria.services.reports import ReportsService

from .conftest import rebuild
from .test_accounting_db import _scalar
from .test_purchases_db import env as purchases_env  # noqa: F401

pytestmark = pytest.mark.integration
ADMIN = User(1, "admin", "Admin", permissions.ADMIN)
TODAY = date(2026, 3, 10)
PDF = b"%PDF-1.4 \x00\xff'\\ contenido"


@pytest.fixture
def env(database, purchases_env):  # noqa: F811
    e = purchases_env
    e.db = database
    today = lambda: TODAY
    e.exp, e.acc = ExpensesService(e.f, today), AccountingService(e.f, today)
    e.rep = ReportsService(e.f, today)
    e.cats = {c.name: c.id for c in e.exp.categories(ADMIN)}

    def invoice(number="A-1", base="400", **kw):
        kw.setdefault("lines", [ExpenseLine(e.cats["Telas y materiales"], D(base), D(21))])
        return SupplierInvoice(**{**dict(supplier_id=e.sup, number=number, invoice_date=TODAY), **kw})
    e.invoice = invoice

    def received(qty="100"):                                   # 100 m x 4 € + 21 % = 484 €
        o = e.svc.send(ADMIN, e.svc.save_draft(ADMIN, PurchaseOrder(
            supplier_id=e.sup, lines=[PurchaseLine(e.tela, D(qty), D("4.00"), D(21))])))
        e.svc.receive(ADMIN, o.id, {e.ids(o.id)[e.tela]: qty})
        return o.id
    e.received = received

    def owed():
        """Saldo del proveedor. La vista, los saldos y el extracto deben coincidir siempre."""
        row = next(r for r in e.acc.supplier_balances(ADMIN, True) if r.party_id == e.sup)
        st = e.acc.supplier_statement(ADMIN, e.sup)
        assert row.balance == e.balance() == (st[-1].balance if st else 0)
        return row.balance
    e.owed = owed
    yield e
    rebuild(database)


def test_factura_de_varios_pedidos_sustituye_lo_recibido(env):
    a, b = env.received(), env.received("50")
    assert env.owed() == D("726.00")
    env.acc.register_payment(ADMIN, env.sup, "100", "efectivo", purchase_order_id=a)
    # el proveedor cobra 10 € más de lo recibido: manda la factura
    iid = env.exp.save(ADMIN, env.invoice(base="610", order_ids=(a, b)))
    got = env.exp.get(ADMIN, iid)
    assert (got.total, got.paid, got.pending, got.order_ids) == (D("738.10"), D("100.00"), D("638.10"), (a, b))
    assert got.due_date == date(2026, 4, 9)                    # a 30 días, según la ficha del proveedor
    assert env.owed() == D("638.10")
    assert [(i.kind, i.number, i.pending) for i in env.acc.open_purchases(ADMIN)] == \
        [("factura", "A-1", D("638.10"))]
    assert env.svc.get(ADMIN, a).invoices == "A-1"
    with pytest.raises(ConflictError, match="ya está en la factura A-1"):
        env.acc.register_payment(ADMIN, env.sup, "1", "efectivo", purchase_order_id=a)
    with pytest.raises(ConflictError, match="supera lo pendiente"):
        env.acc.register_payment(ADMIN, env.sup, "638.11", "efectivo", supplier_invoice_id=iid)
    env.acc.register_payment(ADMIN, env.sup, "638.10", "transferencia", supplier_invoice_id=iid)
    assert env.owed() == 0 and env.acc.open_purchases(ADMIN) == []
    with pytest.raises(ConflictError, match="tiene pagos"):
        env.exp.void(ADMIN, iid, "Error")
    with pytest.raises(ConflictError, match="Ya se han pagado"):
        env.exp.save(ADMIN, env.invoice(base="100", order_ids=(a, b), id=iid))


def test_anular_devuelve_el_pago_a_su_pedido(env):
    a = env.received()
    env.acc.register_payment(ADMIN, env.sup, "84", "efectivo", purchase_order_id=a)
    iid = env.exp.save(ADMIN, env.invoice(order_ids=(a,)))
    env.exp.void(ADMIN, iid, "Era de otro taller")
    assert [(i.kind, i.pending) for i in env.acc.open_purchases(ADMIN)] == [("pedido", D("400.00"))]
    assert env.owed() == D("400.00") and env.exp.search(ADMIN) == []
    assert env.exp.search(ADMIN, include_voided=True)[0].void_reason == "Era de otro taller"
    with pytest.raises(ConflictError, match="anulada"):
        env.exp.save(ADMIN, env.invoice(id=iid))
    again = env.exp.save(ADMIN, env.invoice(order_ids=(a,)))        # el número queda libre
    assert env.exp.get(ADMIN, again).paid == D("84.00")


def test_un_pedido_en_dos_facturas_conserva_su_pago(env):
    a = env.received()
    env.acc.register_payment(ADMIN, env.sup, "50", "efectivo", purchase_order_id=a)
    one = env.exp.save(ADMIN, env.invoice("A-1", "200", order_ids=(a,)))
    two = env.exp.save(ADMIN, env.invoice("A-2", "200", order_ids=(a,)))
    assert env.svc.get(ADMIN, a).invoices == "A-1, A-2" and env.owed() == D("434.00")
    env.exp.void(ADMIN, one, "Error")
    assert env.exp.get(ADMIN, two).paid == D("50.00")
    assert env.owed() == sum(i.pending for i in env.acc.open_purchases(ADMIN)) == D("192.00")


def test_no_admite_duplicados(env):
    env.exp.save(ADMIN, env.invoice("F 12/ab"))
    with pytest.raises(ConflictError, match="ya está registrada en 2026"):
        env.exp.save(ADMIN, env.invoice("f12/AB"))
    env.exp.save(ADMIN, env.invoice("F12/AB", invoice_date=date(2025, 12, 30)))          # otro año
    other = PartiesService(env.f, "supplier").create(ADMIN, Party(name="Otro"))
    env.exp.save(ADMIN, env.invoice("F12/AB", supplier_id=other))
    for _ in range(2):                                                                  # recibos sin número
        env.exp.save(ADMIN, env.invoice(None, kind="recibo"))
    assert len(env.exp.search(ADMIN)) == 5


def test_dos_personas_a_la_vez_no_duplican(env):
    results, barrier = [], threading.Barrier(6)

    def worker():
        barrier.wait()
        try:
            env.exp.save(ADMIN, env.invoice("A-9"))
            results.append("ok")
        except AppError as exc:
            results.append(type(exc).__name__)
    threads = [threading.Thread(target=worker) for _ in range(6)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert sorted(results) == ["ConflictError"] * 5 + ["ok"]


def test_pagar_y_corregir_a_la_vez_no_se_bloquean(env):
    iid = env.exp.save(ADMIN, env.invoice())
    errors, barrier = [], threading.Barrier(6)

    def worker(n):
        barrier.wait()
        try:
            if n % 2:
                env.acc.register_payment(ADMIN, env.sup, "10", "efectivo", supplier_invoice_id=iid)
            else:
                env.exp.save(ADMIN, env.invoice(notes=str(n), id=iid))
        except Exception as exc:
            errors.append(exc)
    threads = [threading.Thread(target=worker, args=(n,)) for n in range(6)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert errors == [] and env.exp.get(ADMIN, iid).paid == D("30.00")


def test_gasto_sin_pedido_pagado_e_iva_deducible(env):
    luz = env.exp.save_category(ADMIN, ExpenseCategory("Luz del taller", D(30), D(30)))
    cat = next(c for c in env.exp.categories(ADMIN) if c.id == luz)
    iid = env.exp.save(ADMIN, env.invoice("L-1", lines=[
        ExpenseLine(luz, D(100), D(21), vat_pct=cat.vat_pct, expense_pct=cat.expense_pct)]), "transferencia")
    assert env.exp.get(ADMIN, iid).pending == 0 and env.owed() == 0
    env.exp.save(ADMIN, env.invoice("A-1", lines=[ExpenseLine(env.cats["Seguros"], D(50), D(0)),
                                                  ExpenseLine(env.cats["Transporte"], D(200), D(21))]))
    env.exp.save(ADMIN, env.invoice(None, kind="recibo"))
    env.exp.void(ADMIN, env.exp.save(ADMIN, env.invoice("A-3")), "Error")
    with env.f() as uow:                                       # 30 + 200 de base, 6,30 + 42 de cuota
        assert vat_deductible(uow, date(2026, 1, 1), date(2026, 3, 31)) == [(D(21), D("230.00"), D("48.30"))]
        assert vat_deductible(uow, date(2026, 4, 1), date(2026, 6, 30)) == []
    # cambiar la categoría no altera lo ya registrado
    env.exp.save_category(ADMIN, ExpenseCategory("Luz del taller", D(100), D(100), id=luz))
    assert env.exp.get(ADMIN, iid).lines[0].vat_pct == D(30)
    with pytest.raises(ConflictError, match="Ya existe"):
        env.exp.save_category(ADMIN, ExpenseCategory("seguros"))


def test_inversion_e_informes(env):
    env.exp.save(ADMIN, env.invoice("M-1", lines=[
        ExpenseLine(env.cats["Herramientas y maquinaria"], D(3650), D(21), description="Máquina de coser",
                    asset_start=date(2026, 3, 1), asset_pct=D(10))]))
    env.exp.save(ADMIN, env.invoice("T-1", "100"))
    r = env.rep.assets_report(ADMIN, 2026)                     # 1 €/día del 1 de marzo al 31 de diciembre
    assert r.rows == [("Máquina de coser", "Telas SA", date(2026, 3, 1), D("3650.00"), D("10.00"),
                       D("306.00"), D("306.00"), D("3344.00"))]
    r = env.rep.expenses_report(ADMIN, date(2026, 1, 1), date(2026, 12, 31))
    assert r.totals[-5:] == (D("3750.00"), D("787.50"), D("4537.50"), D("787.50"), D("100.00"))
    r = env.rep.expenses_report(ADMIN, date(2026, 1, 1), date(2026, 12, 31), "categoria")
    assert [row[0] for row in r.rows] == ["Herramientas y maquinaria", "Telas y materiales"]
    assert r.totals[-1] == D("100.00")


def test_corregir_deja_rastro_y_un_fallo_no_deja_nada_a_medias(env):
    iid = env.exp.save(ADMIN, env.invoice())
    env.exp.save(ADMIN, env.invoice(base="500", id=iid))
    changes = _scalar(env.f, "SELECT changes FROM audit_log WHERE action='gasto_edicion'")
    assert '"400.00"' in changes and '"500.00"' in changes and '"lines"' in changes
    with pytest.raises(ValidationError, match="PDF, JPG o PNG"):
        env.exp.save(ADMIN, env.invoice("B-1"), "efectivo", [("ok.pdf", PDF), ("virus.pdf", b"MZ")])
    assert len(env.exp.search(ADMIN)) == 1 and env.acc.payments(ADMIN) == []
    assert _scalar(env.f, "SELECT COUNT(*) FROM attachments") == 0


def test_pedidos_no_vinculables(env):
    draft = env.svc.save_draft(ADMIN, PurchaseOrder(supplier_id=env.sup))
    with pytest.raises(ConflictError, match="no está enviado"):
        env.exp.save(ADMIN, env.invoice(order_ids=(draft,)))
    other = PartiesService(env.f, "supplier").create(ADMIN, Party(name="Otro"))
    with pytest.raises(ValidationError, match="otro proveedor"):
        env.exp.save(ADMIN, env.invoice(supplier_id=other, order_ids=(env.received(),)))


def test_propuesta_desde_el_pedido(env):
    a = env.received()
    env.svc.set_supplier_invoice(ADMIN, a, "TS-77")
    inv = env.exp.from_order(ADMIN, a)
    assert (inv.number, inv.order_ids, inv.lines[0].base, inv.lines[0].vat) == ("TS-77", (a,), D("400.00"), D("84.00"))
    env.exp.save(ADMIN, inv)
    assert env.owed() == D("484.00")


def test_adjunto_se_guarda_y_vuelve_con_la_copia(env, tmp_path):
    iid = env.exp.save(ADMIN, env.invoice(), documents=[("factura.pdf", PDF)])
    big = b"%PDF-" + bytes(range(256)) * (4 * 1024 * 4 + 1000)                          # más de 4 MB binarios
    env.exp.save(ADMIN, env.exp.get(ADMIN, iid), documents=[("grande.pdf", big)])
    docs = env.exp.documents(ADMIN, iid)
    assert [(d.filename, d.data) for d in docs] == [("factura.pdf", b""), ("grande.pdf", b"")]
    assert env.exp.search(ADMIN)[0].attachments == 2
    try:
        find_tool(("mariadb-dump", "mysqldump"))
    except AppError:
        pytest.skip("herramientas de MariaDB no disponibles")
    backups = BackupService(env.db.cfg, tmp_path / "bk", uow_factory=env.f)
    copy = backups.create_backup(ADMIN)
    for d in docs:
        env.exp.delete_document(ADMIN, d.id)
    with pytest.raises(NotFoundError):
        env.exp.document(ADMIN, docs[0].id)
    backups.restore_backup(ADMIN, copy.path)
    assert [env.exp.document(ADMIN, d.id).data for d in docs] == [PDF, big]


def test_comparar_precios(env):
    """COM-01: último precio de cada proveedor, del más barato al más caro."""
    other = PartiesService(env.f, "supplier").create(ADMIN, Party(name="Barato"))

    def order(sup, cost, when, send=True):
        oid = env.svc.save_draft(ADMIN, PurchaseOrder(
            supplier_id=sup, order_date=when, lines=[PurchaseLine(env.tela, D(1), D(cost), D(21))]))
        return env.svc.send(ADMIN, oid) if send else None
    order(env.sup, "3.00", date(2026, 1, 5))
    order(env.sup, "5.00", date(2026, 2, 5))
    order(other, "4.50", date(2026, 1, 20))
    order(other, "1.00", date(2026, 3, 1), send=False)          # un borrador no cuenta
    assert [(p.supplier_name, p.unit_cost, p.order_date) for p in env.svc.compare_prices(ADMIN, env.tela)] == [
        ("Barato", D("4.50"), date(2026, 1, 20)), ("Telas SA", D("5.00"), date(2026, 2, 5))]
    assert env.svc.compare_prices(ADMIN, env.espuma) == []
