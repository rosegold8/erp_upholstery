"""Acceso a datos de clientes y proveedores (tablas con idéntica estructura)."""
from __future__ import annotations

from ..domain.party import Party

_TABLES = {"customers": "C", "suppliers": "P"}
_FIELDS = ("code", "name", "tax_id", "email", "phone", "address", "city", "postal_code",
           "province", "payment_terms_days", "notes")


class PartiesRepository:
    def __init__(self, conn, table: str):
        if table not in _TABLES:  # lista blanca: el nombre de tabla va en el SQL
            raise ValueError(f"Tabla no permitida: {table}")
        self._conn, self._t, self.prefix = conn, table, _TABLES[table]

    def get(self, party_id: int, for_update: bool = False) -> Party | None:
        sql = f"SELECT * FROM {self._t} WHERE id=%s" + (" FOR UPDATE" if for_update else "")
        with self._conn.cursor() as cur:
            cur.execute(sql, (party_id,))
            row = cur.fetchone()
        return Party.from_row(row) if row else None

    def find_by_tax_id(self, tax_id: str) -> Party | None:
        with self._conn.cursor() as cur:
            cur.execute(f"SELECT * FROM {self._t} WHERE tax_id=%s", (tax_id,))
            row = cur.fetchone()
        return Party.from_row(row) if row else None

    def find_by_code(self, code: str) -> Party | None:
        with self._conn.cursor() as cur:
            cur.execute(f"SELECT * FROM {self._t} WHERE code=%s", (code,))
            row = cur.fetchone()
        return Party.from_row(row) if row else None

    def search(self, text: str = "", include_inactive: bool = False) -> list[Party]:
        sql, params = f"SELECT * FROM {self._t} WHERE 1=1", []
        if not include_inactive:
            sql += " AND active=1"
        text = (text or "").strip()
        if text:
            like = f"%{text}%"
            sql += " AND (name LIKE %s OR code LIKE %s OR tax_id LIKE %s OR email LIKE %s" \
                   " OR phone LIKE %s OR city LIKE %s)"
            params += [like] * 6
        sql += " ORDER BY name LIMIT 500"
        with self._conn.cursor() as cur:
            cur.execute(sql, params)
            return [Party.from_row(r) for r in cur.fetchall()]

    def next_code(self) -> str:
        p = self.prefix
        with self._conn.cursor() as cur:
            cur.execute(
                f"SELECT COALESCE(MAX(CAST(SUBSTRING(code, 3) AS UNSIGNED)), 0) AS n "
                f"FROM {self._t} WHERE code REGEXP %s FOR UPDATE", (f"^{p}-[0-9]+$",))
            n = int(cur.fetchone()["n"])
        return f"{p}-{n + 1:04d}"

    def create(self, party: Party) -> int:
        cols = ", ".join(_FIELDS)
        marks = ", ".join(["%s"] * len(_FIELDS))
        with self._conn.cursor() as cur:
            cur.execute(f"INSERT INTO {self._t} ({cols}) VALUES ({marks})",
                        [getattr(party, f) for f in _FIELDS])
            return cur.lastrowid

    def update(self, party: Party) -> None:
        sets = ", ".join(f"{f}=%s" for f in _FIELDS if f != "code")
        values = [getattr(party, f) for f in _FIELDS if f != "code"]
        with self._conn.cursor() as cur:
            cur.execute(f"UPDATE {self._t} SET {sets} WHERE id=%s", values + [party.id])

    def set_active(self, party_id: int, active: bool) -> None:
        with self._conn.cursor() as cur:
            cur.execute(f"UPDATE {self._t} SET active=%s WHERE id=%s", (int(active), party_id))
