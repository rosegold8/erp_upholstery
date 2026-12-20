"""Dobles en memoria para probar servicios sin base de datos."""
from __future__ import annotations

import copy
from datetime import datetime

from tapiceria.core.models import User


class FakeUsersRepo:
    def __init__(self):
        self.rows: dict[int, User] = {}
        self._next = 1

    def _copy(self, u):
        return copy.copy(u) if u else None

    def get_by_username(self, username, for_update=False):
        return self._copy(next((u for u in self.rows.values() if u.username == username), None))

    def get_by_id(self, user_id, for_update=False):
        return self._copy(self.rows.get(user_id))

    def list_all(self):
        return [self._copy(u) for u in sorted(self.rows.values(), key=lambda u: u.username)]

    def count_active_admins(self):
        return sum(1 for u in self.rows.values() if u.role == "administrador" and u.active)

    def count(self):
        return len(self.rows)

    def create(self, username, full_name, password_hash, role, must_change_password):
        uid = self._next
        self._next += 1
        self.rows[uid] = User(uid, username, full_name, role, True, must_change_password,
                              password_hash)
        return uid

    def update_profile(self, user_id, full_name, role):
        self.rows[user_id].full_name, self.rows[user_id].role = full_name, role

    def set_active(self, user_id, active):
        self.rows[user_id].active = active

    def set_password(self, user_id, password_hash, must_change):
        u = self.rows[user_id]
        u.password_hash, u.must_change_password = password_hash, must_change
        u.failed_attempts, u.locked_until = 0, None

    def register_failed_attempt(self, user_id, attempts, locked_until):
        self.rows[user_id].failed_attempts = attempts
        self.rows[user_id].locked_until = locked_until

    def register_login(self, user_id, when: datetime):
        u = self.rows[user_id]
        u.failed_attempts, u.locked_until, u.last_login = 0, None, when


class FakeAudit:
    def __init__(self):
        self.entries: list[tuple] = []

    def log(self, user_id, action, entity=None, entity_id=None, detail=None):
        self.entries.append((user_id, action, entity, entity_id, detail))


class FakeUow:
    """Un único almacén compartido entre «transacciones» (sin rollback real)."""

    def __init__(self):
        self.users = FakeUsersRepo()
        self.audit = FakeAudit()

    def __call__(self):
        return self

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False
