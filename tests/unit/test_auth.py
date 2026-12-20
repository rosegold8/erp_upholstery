from datetime import datetime, timedelta

import pytest

from tapiceria.core import permissions
from tapiceria.core.errors import (AuthError, ConflictError, PermissionDenied, ValidationError)
from tapiceria.core.security import hash_password, validate_password_policy, verify_password
from tapiceria.services.auth import MAX_FAILED_ATTEMPTS, AuthService
from tests.fakes import FakeUow


class Clock:
    def __init__(self):
        self.t = datetime(2026, 1, 1, 10, 0)

    def __call__(self):
        return self.t


@pytest.fixture
def env():
    uow, clock = FakeUow(), Clock()
    svc = AuthService(uow, now=clock)
    admin_id = svc.create_first_admin("admin", "Administrador", "Secreta123")
    admin = uow.users.get_by_id(admin_id)
    return svc, uow, clock, admin


# ---- seguridad ----
def test_hash_no_es_texto_plano_y_verifica():
    h = hash_password("Clave1234")
    assert h != "Clave1234" and h.startswith("$argon2")
    assert verify_password(h, "Clave1234")
    assert not verify_password(h, "otra")
    assert not verify_password("no-es-un-hash", "x")


@pytest.mark.parametrize("pwd", ["corta1", "sololetrasaaa", "123456789"])
def test_politica_rechaza_contrasenas_debiles(pwd):
    with pytest.raises(ValidationError):
        validate_password_policy(pwd)


# ---- login ----
def test_login_correcto(env):
    svc, uow, clock, _ = env
    user = svc.login("  ADMIN ", "Secreta123")
    assert user.username == "admin" and user.password_hash == ""
    assert uow.users.rows[user.id].last_login == clock.t


def test_login_incorrecto_mensaje_generico(env):
    svc, *_ = env
    with pytest.raises(AuthError, match="Usuario o contraseña incorrectos"):
        svc.login("admin", "mala")
    with pytest.raises(AuthError, match="Usuario o contraseña incorrectos"):
        svc.login("noexiste", "x")


def test_bloqueo_tras_intentos_y_desbloqueo_por_tiempo(env):
    svc, uow, clock, _ = env
    for _ in range(MAX_FAILED_ATTEMPTS):
        with pytest.raises(AuthError):
            svc.login("admin", "mala")
    with pytest.raises(AuthError, match="bloqueada"):
        svc.login("admin", "Secreta123")  # aunque la clave sea correcta
    clock.t += timedelta(minutes=16)
    assert svc.login("admin", "Secreta123").username == "admin"


def test_usuario_inactivo_no_entra(env):
    svc, uow, clock, admin = env
    uid = svc.create_user(admin, "ana", "Ana", "Clave1234", permissions.VENDEDOR)
    svc.set_user_active(admin, uid, False)
    with pytest.raises(AuthError):
        svc.login("ana", "Clave1234")


# ---- gestión ----
def test_solo_admin_gestiona_usuarios(env):
    svc, uow, clock, admin = env
    uid = svc.create_user(admin, "ana", "Ana", "Clave1234", permissions.VENDEDOR)
    ana = uow.users.get_by_id(uid)
    with pytest.raises(PermissionDenied):
        svc.create_user(ana, "bob", "Bob", "Clave1234", permissions.ALMACEN)
    with pytest.raises(PermissionDenied):
        svc.list_users(ana)


def test_alta_valida_datos_y_duplicados(env):
    svc, _, _, admin = env
    with pytest.raises(ValidationError):
        svc.create_user(admin, "A B", "x", "Clave1234", permissions.VENDEDOR)
    with pytest.raises(ValidationError):
        svc.create_user(admin, "ana", "Ana", "Clave1234", "jefe")
    svc.create_user(admin, "ana", "Ana", "Clave1234", permissions.VENDEDOR)
    with pytest.raises(ConflictError):
        svc.create_user(admin, "ana", "Otra", "Clave1234", permissions.VENDEDOR)


def test_nuevo_usuario_debe_cambiar_contrasena(env):
    svc, uow, _, admin = env
    uid = svc.create_user(admin, "ana", "Ana", "Clave1234", permissions.VENDEDOR)
    assert svc.login("ana", "Clave1234").must_change_password
    svc.change_own_password(uid, "Clave1234", "NuevaClave9")
    assert not svc.login("ana", "NuevaClave9").must_change_password


def test_cambio_password_exige_actual_y_distinta(env):
    svc, _, _, admin = env
    with pytest.raises(AuthError):
        svc.change_own_password(admin.id, "incorrecta1", "NuevaClave9")
    with pytest.raises(ValidationError):
        svc.change_own_password(admin.id, "Secreta123", "Secreta123")


def test_no_se_puede_quitar_el_ultimo_admin(env):
    svc, _, _, admin = env
    with pytest.raises(ConflictError):
        svc.set_user_active(admin, admin.id, False)
    with pytest.raises(ConflictError):
        svc.update_user(admin, admin.id, "Admin", permissions.VENDEDOR)
    uid = svc.create_user(admin, "root2", "Otro Admin", "Clave1234", permissions.ADMIN)
    # Con dos admins sí se puede degradar a uno
    svc.update_user(admin, uid, "Otro", permissions.VENDEDOR)


def test_reset_password_fuerza_cambio_y_audita(env):
    svc, uow, _, admin = env
    uid = svc.create_user(admin, "ana", "Ana", "Clave1234", permissions.VENDEDOR)
    svc.reset_password(admin, uid, "Reset12345")
    assert svc.login("ana", "Reset12345").must_change_password
    assert any(a[1] == "password_reset" for a in uow.audit.entries)


def test_primer_admin_solo_una_vez(env):
    svc, *_ = env
    with pytest.raises(ConflictError):
        svc.create_first_admin("otro", "Otro", "Clave1234")


# ---- permisos ----
def test_matriz_de_permisos():
    assert permissions.can(permissions.ADMIN, "lo.que.sea")
    assert permissions.can(permissions.VENDEDOR, "ventas.editar")
    assert not permissions.can(permissions.VENDEDOR, "contabilidad.ver")
    assert permissions.can(permissions.ALMACEN, "stock.editar")
    assert not permissions.can(permissions.ALMACEN, "ventas.editar")
    assert permissions.can(permissions.CONTABILIDAD, "informes.ver")
    assert not permissions.can("rol_raro", "ventas.ver")
    with pytest.raises(PermissionDenied):
        permissions.require(permissions.ALMACEN, "usuarios.gestionar")
