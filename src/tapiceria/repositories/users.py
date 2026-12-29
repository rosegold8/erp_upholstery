"""Acceso a datos de usuarios (solo SQL, sin reglas de negocio)."""
from __future__ import annotations

from datetime import datetime

from ..core.models import User
from .base import Repository


class UsersRepository(Repository):
    def _user(self, where: str, value, for_update: bool) -> User | None:
        row = self._one(f"SELECT * FROM users WHERE {where}=%s" + (" FOR UPDATE" if for_update else ""), (value,))
        return User.from_row(row) if row else None

    def get_by_username(self, username: str, for_update: bool = False) -> User | None:
        return self._user("username", username, for_update)

    def get_by_id(self, user_id: int, for_update: bool = False) -> User | None:
        return self._user("id", user_id, for_update)

    def list_all(self) -> list[User]:
        return [User.from_row(r) for r in self._all("SELECT * FROM users ORDER BY username")]

    def count_active_admins(self) -> int:
        return self._one("SELECT COUNT(*) AS n FROM users WHERE role='administrador' AND active=1 FOR UPDATE")["n"]

    def count(self) -> int:
        return self._one("SELECT COUNT(*) AS n FROM users")["n"]

    def create(self, username: str, full_name: str, password_hash: str, role: str,
               must_change_password: bool) -> int:
        return self._insert("users", username=username, full_name=full_name, password_hash=password_hash,
                            role=role, must_change_password=int(must_change_password))

    def update_profile(self, user_id: int, full_name: str, role: str) -> None:
        self._update("users", user_id, full_name=full_name, role=role)

    def set_active(self, user_id: int, active: bool) -> None:
        self._update("users", user_id, active=int(active))

    def set_password(self, user_id: int, password_hash: str, must_change: bool) -> None:
        self._update("users", user_id, password_hash=password_hash, must_change_password=int(must_change),
                     failed_attempts=0, locked_until=None)

    def register_failed_attempt(self, user_id: int, attempts: int, locked_until: datetime | None) -> None:
        self._update("users", user_id, failed_attempts=attempts, locked_until=locked_until)

    def register_login(self, user_id: int, when: datetime) -> None:
        self._update("users", user_id, failed_attempts=0, locked_until=None, last_login=when)
