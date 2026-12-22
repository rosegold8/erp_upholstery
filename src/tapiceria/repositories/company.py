"""Logotipo de la empresa (el resto de sus datos está en `settings`)."""
from __future__ import annotations


class CompanyRepository:
    def __init__(self, conn):
        self._conn = conn

    def logo(self) -> bytes | None:
        with self._conn.cursor() as cur:
            cur.execute("SELECT data FROM company_logo WHERE id=1")
            row = cur.fetchone()
        return row["data"] if row else None

    def set_logo(self, data: bytes | None) -> None:
        with self._conn.cursor() as cur:
            if data is None:
                cur.execute("DELETE FROM company_logo")
            else:
                cur.execute("REPLACE INTO company_logo (id, data) VALUES (1, %s)", (data,))
