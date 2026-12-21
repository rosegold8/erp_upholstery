import pytest

from tapiceria.core import permissions
from tapiceria.core.db import UnitOfWork
from tapiceria.core.errors import ConflictError
from tapiceria.core.models import User
from tapiceria.domain.party import Party
from tapiceria.services.parties import PartiesService

pytestmark = pytest.mark.integration
ADMIN = User(1, "admin", "Admin", permissions.ADMIN)


@pytest.fixture
def svcs(database):
    conn = database.connect()
    with conn.cursor() as cur:
        cur.execute("SET FOREIGN_KEY_CHECKS=0")
        for t in ("audit_log", "customers", "suppliers", "users"):
            cur.execute(f"TRUNCATE {t}")
        cur.execute("INSERT INTO users (id, username, full_name, password_hash, role)"
                    " VALUES (1,'admin','Admin','x','administrador')")
        cur.execute("SET FOREIGN_KEY_CHECKS=1")
    conn.commit()
    conn.close()
    f = lambda: UnitOfWork(database)
    return PartiesService(f, "customer"), PartiesService(f, "supplier")


def test_ciclo_completo_clientes(svcs):
    cust, sup = svcs
    a = cust.create(ADMIN, Party(name="Ana Gómez", tax_id="12345678Z", city="Cádiz",
                                 payment_terms_days=30))
    b = cust.create(ADMIN, Party(name="Ñandú S.L."))
    assert [p.code for p in cust.search(ADMIN)] == ["C-0001", "C-0002"]
    assert cust.get(ADMIN, a).payment_terms_days == 30
    assert [p.name for p in cust.search(ADMIN, "cadiz")] == ["Ana Gómez"]   # collation español
    assert [p.name for p in cust.search(ADMIN, "ñandú")] == ["Ñandú S.L."]
    with pytest.raises(ConflictError):
        cust.create(ADMIN, Party(name="Dup", tax_id="12345678Z"))
    cust.update(ADMIN, Party(id=b, name="Ñandú SL", email="x@y.es"))
    cust.set_active(ADMIN, b, False)
    assert [p.name for p in cust.search(ADMIN)] == ["Ana Gómez"]
    assert len(cust.search(ADMIN, include_inactive=True)) == 2


def test_proveedores_separados_de_clientes(svcs):
    cust, sup = svcs
    cust.create(ADMIN, Party(name="C"))
    sup.create(ADMIN, Party(name="P", tax_id="12345678Z"))   # mismo NIF en otra tabla: permitido
    assert [p.code for p in sup.search(ADMIN)] == ["P-0001"]
