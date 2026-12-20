import pytest

from tapiceria.core import permissions
from tapiceria.core.db import UnitOfWork
from tapiceria.core.errors import AuthError, ConflictError
from tapiceria.services.auth import MAX_FAILED_ATTEMPTS, AuthService

pytestmark = pytest.mark.integration


@pytest.fixture
def svc(database):
    conn = database.connect()
    with conn.cursor() as cur:
        cur.execute("SET FOREIGN_KEY_CHECKS=0")
        cur.execute("TRUNCATE audit_log")
        cur.execute("TRUNCATE users")
        cur.execute("SET FOREIGN_KEY_CHECKS=1")
    conn.commit()
    conn.close()
    return AuthService(lambda: UnitOfWork(database))


def test_flujo_completo_en_mariadb(svc, database):
    aid = svc.create_first_admin("admin", "Admin", "Secreta123")
    admin = svc.login("admin", "Secreta123")
    assert admin.id == aid and admin.role == permissions.ADMIN
    uid = svc.create_user(admin, "ana", "Ana", "Clave1234", permissions.VENDEDOR)
    with pytest.raises(ConflictError):
        svc.create_user(admin, "ana", "Otra", "Clave1234", permissions.VENDEDOR)
    assert [u.username for u in svc.list_users(admin)] == ["admin", "ana"]
    assert svc.login("ana", "Clave1234").must_change_password
    svc.change_own_password(uid, "Clave1234", "NuevaClave9")
    assert not svc.login("ana", "NuevaClave9").must_change_password


def test_bloqueo_persiste_aunque_login_falle(svc):
    svc.create_first_admin("admin", "Admin", "Secreta123")
    for _ in range(MAX_FAILED_ATTEMPTS):
        with pytest.raises(AuthError):
            svc.login("admin", "mala")
    with pytest.raises(AuthError, match="bloqueada"):
        svc.login("admin", "Secreta123")


def test_rollback_si_falla_la_operacion(svc, database):
    svc.create_first_admin("admin", "Admin", "Secreta123")
    admin = svc.login("admin", "Secreta123")
    with pytest.raises(ConflictError):
        svc.set_user_active(admin, admin.id, False)
    with UnitOfWork(database) as uow:
        assert uow.users.get_by_id(admin.id).active
