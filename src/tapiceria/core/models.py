"""Entidades compartidas entre capas."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime


@dataclass
class User:
    id: int
    username: str
    full_name: str
    role: str
    active: bool = True
    must_change_password: bool = False
    password_hash: str = ""
    failed_attempts: int = 0
    locked_until: datetime | None = None
    last_login: datetime | None = None

    @classmethod
    def from_row(cls, row: dict) -> "User":
        return cls(
            id=row["id"],
            username=row["username"],
            full_name=row["full_name"],
            role=row["role"],
            active=bool(row["active"]),
            must_change_password=bool(row["must_change_password"]),
            password_hash=row["password_hash"],
            failed_attempts=row["failed_attempts"],
            locked_until=row["locked_until"],
            last_login=row["last_login"],
        )
