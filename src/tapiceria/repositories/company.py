"""Logotipo de la empresa (el resto de sus datos está en `settings`)."""
from __future__ import annotations

from .base import Repository


class CompanyRepository(Repository):
    def logo(self) -> bytes | None:
        row = self._one("SELECT data FROM company_logo WHERE id=1")
        return row["data"] if row else None

    def set_logo(self, data: bytes | None) -> None:
        if data is None:
            self._run("DELETE FROM company_logo")
        else:
            self._run("REPLACE INTO company_logo (id, data) VALUES (1, %s)", (data,))
