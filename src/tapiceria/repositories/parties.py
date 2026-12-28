"""Acceso a datos de clientes y proveedores (tablas con idéntica estructura)."""
from __future__ import annotations

from ..domain.party import Party
from .base import Repository, Where

_TABLES = {"customers": "C", "suppliers": "P"}
_FIELDS = ("code", "name", "tax_id", "email", "phone", "address", "city", "postal_code",
           "province", "payment_terms_days", "notes")


class PartiesRepository(Repository):
    def __init__(self, conn, table: str):
        if table not in _TABLES:  # lista blanca: el nombre de tabla va en el SQL
            raise ValueError(f"Tabla no permitida: {table}")
        super().__init__(conn)
        self._t, self.prefix = table, _TABLES[table]

    def _party(self, column: str, value, for_update: bool = False) -> Party | None:
        row = self._one(f"SELECT * FROM {self._t} WHERE {column}=%s" + (" FOR UPDATE" if for_update else ""), (value,))
        return Party.from_row(row) if row else None

    def get(self, party_id: int, for_update: bool = False) -> Party | None:
        return self._party("id", party_id, for_update)

    def find_by_tax_id(self, tax_id: str) -> Party | None:
        return self._party("tax_id", tax_id)

    def find_by_code(self, code: str) -> Party | None:
        return self._party("code", code)

    def search(self, text: str = "", include_inactive: bool = False, limit: int = 10_000) -> list[Party]:
        where = Where().like(text, "name", "code", "tax_id", "email", "phone", "city")
        if not include_inactive:
            where.add("active=1")
        return [Party.from_row(r) for r in self._all(f"SELECT * FROM {self._t}{where} ORDER BY name LIMIT %s",
                                                     [*where.params, limit])]

    def next_code(self) -> str:
        p = self.prefix
        n = int(self._one(f"SELECT COALESCE(MAX(CAST(SUBSTRING(code, 3) AS UNSIGNED)), 0) AS n "
                          f"FROM {self._t} WHERE code REGEXP %s FOR UPDATE", (f"^{p}-[0-9]+$",))["n"])
        return f"{p}-{n + 1:04d}"

    def create(self, party: Party) -> int:
        return self._insert(self._t, **{f: getattr(party, f) for f in _FIELDS})

    def update(self, party: Party) -> None:
        self._update(self._t, party.id, **{f: getattr(party, f) for f in _FIELDS if f != "code"})

    def set_active(self, party_id: int, active: bool) -> None:
        self._update(self._t, party_id, active=int(active))
