"""Acceso a datos de usuarios (solo SQL, sin reglas de negocio)."""
from __future__ import annotations

from datetime import datetime

from ..core.models import User


class UsersRepository:
    def __init__(self, conn):
        self._conn = conn

    def _one(self, sql: str, params: tuple) -> User | None:
        with self._conn.cursor() as cur:
            cur.execute(sql, params)
            row = cur.fetchone()
        return User.from_row(row) if row else None

    def get_by_username(self, username: str, for_update: bool = False) -> User | None:
        sql = "SELECT * FROM users WHERE username = %s"
        return self._one(sql + (" FOR UPDATE" if for_update else ""), (username,))

    def get_by_id(self, user_id: int, for_update: bool = False) -> User | None:
        sql = "SELECT * FROM users WHERE id = %s"
        return self._one(sql + (" FOR UPDATE" if for_update else ""), (user_id,))

    def list_all(self) -> list[User]:
        with self._conn.cursor() as cur:
            cur.execute("SELECT * FROM users ORDER BY username")
            return [User.from_row(r) for r in cur.fetchall()]

    def count_active_admins(self) -> int:
        with self._conn.cursor() as cur:
            cur.execute(
                "SELECT COUNT(*) AS n FROM users WHERE role='administrador' AND active=1 FOR UPDATE"
            )
            return cur.fetchone()["n"]

    def count(self) -> int:
        with self._conn.cursor() as cur:
            cur.execute("SELECT COUNT(*) AS n FROM users")
            return cur.fetchone()["n"]

    def create(self, username: str, full_name: str, password_hash: str, role: str,
               must_change_password: bool) -> int:
        with self._conn.cursor() as cur:
            cur.execute(
                "INSERT INTO users (username, full_name, password_hash, role, must_change_password)"
                " VALUES (%s,%s,%s,%s,%s)",
                (username, full_name, password_hash, role, int(must_change_password)),
            )
            return cur.lastrowid

    def update_profile(self, user_id: int, full_name: str, role: str) -> None:
        with self._conn.cursor() as cur:
            cur.execute("UPDATE users SET full_name=%s, role=%s WHERE id=%s",
                        (full_name, role, user_id))

    def set_active(self, user_id: int, active: bool) -> None:
        with self._conn.cursor() as cur:
            cur.execute("UPDATE users SET active=%s WHERE id=%s", (int(active), user_id))

    def set_password(self, user_id: int, password_hash: str, must_change: bool) -> None:
        with self._conn.cursor() as cur:
            cur.execute(
                "UPDATE users SET password_hash=%s, must_change_password=%s,"
                " failed_attempts=0, locked_until=NULL WHERE id=%s",
                (password_hash, int(must_change), user_id),
            )

    def register_failed_attempt(self, user_id: int, attempts: int,
                                locked_until: datetime | None) -> None:
        with self._conn.cursor() as cur:
            cur.execute("UPDATE users SET failed_attempts=%s, locked_until=%s WHERE id=%s",
                        (attempts, locked_until, user_id))

    def register_login(self, user_id: int, when: datetime) -> None:
        with self._conn.cursor() as cur:
            cur.execute(
                "UPDATE users SET failed_attempts=0, locked_until=NULL, last_login=%s WHERE id=%s",
                (when, user_id),
            )
