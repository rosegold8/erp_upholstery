"""Lo común a todos los repositorios: ejecutar SQL, altas y cambios por columnas y filtros opcionales.

Los nombres de tabla y de columna salen siempre del código; los valores van como parámetros."""
from __future__ import annotations


class Repository:
    def __init__(self, conn):
        self._conn = conn

    def _all(self, sql: str, params=()) -> list[dict]:
        with self._conn.cursor() as cur:
            cur.execute(sql, params)
            return list(cur.fetchall())

    def _one(self, sql: str, params=()) -> dict | None:
        with self._conn.cursor() as cur:
            cur.execute(sql, params)
            return cur.fetchone()

    def _run(self, sql: str, params=()) -> int:
        """Devuelve el id generado, si la sentencia crea uno."""
        with self._conn.cursor() as cur:
            cur.execute(sql, params)
            return cur.lastrowid

    def _insert(self, table: str, **values) -> int:
        return self._run(f"INSERT INTO {table} ({', '.join(values)}) VALUES ({', '.join(['%s'] * len(values))})",
                         tuple(values.values()))

    def _update(self, table: str, row_id: int, where: str = "", **values) -> None:
        sets = ", ".join(f"{column}=%s" for column in values)
        self._run(f"UPDATE {table} SET {sets} WHERE id=%s{where}", (*values.values(), row_id))


class Where:
    """Condiciones opcionales de una búsqueda. `add` y `like` solo actúan si hay valor."""

    def __init__(self):
        self._parts: list[str] = []
        self.params: list = []

    def add(self, condition: str, *values) -> "Where":
        self._parts.append(condition)
        self.params.extend(values)
        return self

    def opt(self, condition: str, value) -> "Where":
        return self if value is None or value == "" else self.add(condition, value)

    def like(self, text: str | None, *columns: str) -> "Where":
        text = (text or "").strip()
        if not text:
            return self
        return self.add("(" + " OR ".join(f"{c} LIKE %s" for c in columns) + ")", *[f"%{text}%"] * len(columns))

    def __str__(self) -> str:
        return " WHERE " + " AND ".join(self._parts) if self._parts else ""
