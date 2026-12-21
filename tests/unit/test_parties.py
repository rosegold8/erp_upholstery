import pytest

from tapiceria.core import permissions
from tapiceria.core.errors import ConflictError, NotFoundError, PermissionDenied, ValidationError
from tapiceria.core.models import User
from tapiceria.domain.party import Party
from tapiceria.services.parties import PartiesService
from tests.fakes import FakeUow


def user(role):
    return User(1, "u", "U", role)


@pytest.fixture
def env():
    uow = FakeUow()
    return PartiesService(uow, "customer"), PartiesService(uow, "supplier"), uow


ADMIN = user(permissions.ADMIN)


def test_alta_asigna_codigo_y_normaliza(env):
    svc, _, _ = env
    pid = svc.create(ADMIN, Party(name="  Muebles Ruiz ", tax_id="b-82846825", email=" a@b.es "))
    p = svc.get(ADMIN, pid)
    assert (p.code, p.name, p.tax_id, p.email) == ("C-0001", "Muebles Ruiz", "B82846825", "a@b.es")


def test_proveedores_usan_su_propio_prefijo_y_tabla(env):
    cust, sup, uow = env
    cust.create(ADMIN, Party(name="Cliente"))
    sup.create(ADMIN, Party(name="Proveedor"))
    assert [p.code for p in sup.search(ADMIN)] == ["P-0001"]
    assert len(uow.customers.rows) == 1 and len(uow.suppliers.rows) == 1


@pytest.mark.parametrize("data,msg", [
    (Party(name=" "), "obligatorio"),
    (Party(name="x", tax_id="12345678A"), "NIF"),
    (Party(name="x", email="mal"), "correo"),
    (Party(name="x", postal_code="1"), "postal"),
    (Party(name="x", payment_terms_days=999), "plazo"),
    (Party(name="x" * 151), "150"),
])
def test_validaciones(env, data, msg):
    svc, *_ = env
    with pytest.raises(ValidationError, match=msg):
        svc.create(ADMIN, data)


def test_nif_duplicado(env):
    svc, *_ = env
    svc.create(ADMIN, Party(name="A", tax_id="12345678Z"))
    with pytest.raises(ConflictError, match="ya pertenece"):
        svc.create(ADMIN, Party(name="B", tax_id="12345678-z"))


def test_edicion_no_cambia_codigo_y_permite_su_propio_nif(env):
    svc, *_ = env
    pid = svc.create(ADMIN, Party(name="A", tax_id="12345678Z"))
    svc.update(ADMIN, Party(id=pid, name="A2", code="HACK", tax_id="12345678Z", city="Madrid"))
    p = svc.get(ADMIN, pid)
    assert (p.name, p.code, p.city) == ("A2", "C-0001", "Madrid")


def test_baja_logica_y_busqueda(env):
    svc, *_ = env
    pid = svc.create(ADMIN, Party(name="Tapizados Lola", city="Sevilla"))
    svc.create(ADMIN, Party(name="Otro"))
    assert [p.name for p in svc.search(ADMIN, "sevilla")] == ["Tapizados Lola"]
    svc.set_active(ADMIN, pid, False)
    assert [p.name for p in svc.search(ADMIN)] == ["Otro"]
    assert len(svc.search(ADMIN, include_inactive=True)) == 2
    assert svc.get(ADMIN, pid).active is False  # el registro sigue existiendo
    svc.set_active(ADMIN, pid, True)
    assert len(svc.search(ADMIN)) == 2


def test_no_existe(env):
    svc, *_ = env
    with pytest.raises(NotFoundError):
        svc.get(ADMIN, 99)
    with pytest.raises(NotFoundError):
        svc.set_active(ADMIN, 99, False)


def test_permisos_por_rol(env):
    cust, sup, _ = env
    cust.create(ADMIN, Party(name="C"))
    vendedor, almacen, conta = (user(permissions.VENDEDOR), user(permissions.ALMACEN),
                                user(permissions.CONTABILIDAD))
    cust.create(vendedor, Party(name="C2"))            # vendedor edita clientes
    with pytest.raises(PermissionDenied):
        sup.search(vendedor)                           # ...pero no ve proveedores
    sup.create(almacen, Party(name="P"))               # almacén edita proveedores
    with pytest.raises(PermissionDenied):
        cust.search(almacen)
    assert len(cust.search(conta)) == 2                # contabilidad solo consulta
    with pytest.raises(PermissionDenied):
        cust.create(conta, Party(name="X"))


def test_auditoria(env):
    svc, _, uow = env
    pid = svc.create(ADMIN, Party(name="A"))
    svc.set_active(ADMIN, pid, False)
    assert [a[1] for a in uow.audit.entries] == ["cliente_alta", "cliente_baja"]
