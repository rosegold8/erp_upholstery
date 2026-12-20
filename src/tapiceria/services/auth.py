"""Autenticación, sesión y gestión de usuarios/roles.

`uow_factory` es un callable que devuelve un context manager con `.users` y `.audit`
(en producción `UnitOfWork`; en tests, un doble en memoria).
"""
from __future__ import annotations

import re
from datetime import datetime, timedelta
from typing import Callable

from ..core import permissions
from ..core.errors import (AuthError, ConflictError, NotFoundError, PermissionDenied,
                           ValidationError)
from ..core.models import User
from ..core.security import (hash_password, needs_rehash, validate_password_policy,
                             verify_password)

MAX_FAILED_ATTEMPTS = 5
LOCK_MINUTES = 15
_USERNAME_RE = re.compile(r"^[a-z0-9._-]{3,50}$")
_GENERIC_LOGIN_ERROR = "Usuario o contraseña incorrectos."


class AuthService:
    def __init__(self, uow_factory: Callable, now: Callable[[], datetime] = datetime.now):
        self._uow = uow_factory
        self._now = now

    # ---------- sesión ----------
    def login(self, username: str, password: str) -> User:
        username = (username or "").strip().lower()
        if not username or not password:
            raise ValidationError("Introduzca usuario y contraseña.")
        now = self._now()
        # El fallo de login debe confirmarse (contador de intentos), por eso no se lanza
        # dentro del `with`: se guarda el error y se lanza después del commit.
        error: AuthError | None = None
        with self._uow() as uow:
            user = uow.users.get_by_username(username, for_update=True)
            if user is None or not user.active:
                error = AuthError(_GENERIC_LOGIN_ERROR)
            elif user.locked_until and user.locked_until > now:
                minutes = int((user.locked_until - now).total_seconds() // 60) + 1
                error = AuthError(
                    f"Cuenta bloqueada por intentos fallidos. Inténtelo de nuevo en {minutes} min."
                )
            elif not verify_password(user.password_hash, password):
                attempts = user.failed_attempts + 1
                locked = None
                if attempts >= MAX_FAILED_ATTEMPTS:
                    locked = now + timedelta(minutes=LOCK_MINUTES)
                    attempts = 0
                uow.users.register_failed_attempt(user.id, attempts, locked)
                uow.audit.log(user.id, "login_fallido", "user", user.id)
                error = AuthError(_GENERIC_LOGIN_ERROR)
            else:
                if needs_rehash(user.password_hash):
                    uow.users.set_password(user.id, hash_password(password),
                                           user.must_change_password)
                uow.users.register_login(user.id, now)
                uow.audit.log(user.id, "login", "user", user.id)
        if error:
            raise error
        user.password_hash = ""
        return user

    def change_own_password(self, user_id: int, old_password: str, new_password: str) -> None:
        validate_password_policy(new_password)
        if old_password == new_password:
            raise ValidationError("La nueva contraseña debe ser distinta de la actual.")
        with self._uow() as uow:
            user = self._get(uow, user_id)
            if not verify_password(user.password_hash, old_password):
                raise AuthError("La contraseña actual no es correcta.")
            uow.users.set_password(user_id, hash_password(new_password), False)
            uow.audit.log(user_id, "cambio_password", "user", user_id)

    # ---------- gestión de usuarios (solo administrador) ----------
    def list_users(self, actor: User) -> list[User]:
        self._require_admin(actor)
        with self._uow() as uow:
            users = uow.users.list_all()
        for u in users:
            u.password_hash = ""
        return users

    def create_user(self, actor: User, username: str, full_name: str, password: str,
                    role: str) -> int:
        self._require_admin(actor)
        username = (username or "").strip().lower()
        full_name = (full_name or "").strip()
        self._validate_profile(username, full_name, role)
        validate_password_policy(password)
        with self._uow() as uow:
            if uow.users.get_by_username(username):
                raise ConflictError(f"Ya existe un usuario con el nombre «{username}».")
            uid = uow.users.create(username, full_name, hash_password(password), role, True)
            uow.audit.log(actor.id, "usuario_alta", "user", uid, f"{username} ({role})")
        return uid

    def update_user(self, actor: User, user_id: int, full_name: str, role: str) -> None:
        self._require_admin(actor)
        full_name = (full_name or "").strip()
        if not full_name:
            raise ValidationError("El nombre completo es obligatorio.")
        if role not in permissions.ROLES:
            raise ValidationError("Rol no válido.")
        with self._uow() as uow:
            user = self._get(uow, user_id)
            if user.role == permissions.ADMIN and role != permissions.ADMIN:
                self._ensure_other_admin(uow, user)
            uow.users.update_profile(user_id, full_name, role)
            uow.audit.log(actor.id, "usuario_edicion", "user", user_id, f"rol={role}")

    def set_user_active(self, actor: User, user_id: int, active: bool) -> None:
        self._require_admin(actor)
        if user_id == actor.id and not active:
            raise ConflictError("No puede desactivar su propio usuario.")
        with self._uow() as uow:
            user = self._get(uow, user_id)
            if not active and user.role == permissions.ADMIN and user.active:
                self._ensure_other_admin(uow, user)
            uow.users.set_active(user_id, active)
            uow.audit.log(actor.id, "usuario_activar" if active else "usuario_baja",
                          "user", user_id)

    def reset_password(self, actor: User, user_id: int, new_password: str) -> None:
        self._require_admin(actor)
        validate_password_policy(new_password)
        with self._uow() as uow:
            self._get(uow, user_id)
            uow.users.set_password(user_id, hash_password(new_password), True)
            uow.audit.log(actor.id, "password_reset", "user", user_id)

    def create_first_admin(self, username: str, full_name: str, password: str) -> int:
        """Solo si no hay usuarios (instalación inicial)."""
        username = (username or "").strip().lower()
        full_name = (full_name or "").strip()
        self._validate_profile(username, full_name, permissions.ADMIN)
        validate_password_policy(password)
        with self._uow() as uow:
            if uow.users.count() > 0:
                raise ConflictError("Ya existen usuarios: la instalación inicial está hecha.")
            uid = uow.users.create(username, full_name, hash_password(password),
                                   permissions.ADMIN, False)
            uow.audit.log(uid, "admin_inicial", "user", uid)
        return uid

    # ---------- utilidades ----------
    @staticmethod
    def _require_admin(actor: User) -> None:
        if not permissions.can(actor.role, "usuarios.gestionar"):
            raise PermissionDenied("Solo un administrador puede gestionar usuarios.")

    @staticmethod
    def _validate_profile(username: str, full_name: str, role: str) -> None:
        if not _USERNAME_RE.match(username):
            raise ValidationError(
                "El usuario debe tener entre 3 y 50 caracteres: letras minúsculas, "
                "números, punto, guion o guion bajo."
            )
        if not full_name:
            raise ValidationError("El nombre completo es obligatorio.")
        if role not in permissions.ROLES:
            raise ValidationError("Rol no válido.")

    @staticmethod
    def _get(uow, user_id: int) -> User:
        user = uow.users.get_by_id(user_id, for_update=True)
        if user is None:
            raise NotFoundError("El usuario no existe.")
        return user

    @staticmethod
    def _ensure_other_admin(uow, user: User) -> None:
        if uow.users.count_active_admins() <= 1:
            raise ConflictError("Debe quedar al menos un administrador activo.")
