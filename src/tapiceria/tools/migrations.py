"""Actualización del esquema de la base de datos.

Cada fichero db/migrations/NNNN_tema.sql se aplica una sola vez y en orden, y queda apuntado en
`schema_version`. MariaDB confirma cada cambio de estructura al instante (no admite rollback),
así que antes de empezar se hace una copia de seguridad y, si algo falla, se restaura.

Regla para las migraciones futuras: el inicio de sesión debe seguir funcionando con el esquema
anterior, porque se inicia sesión como administrador antes de actualizar.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from ..core import permissions
from ..core.branding import APP_NAME
from ..core.config import base_dir
from ..core.db import Database
from ..core.errors import AppError, ConflictError
from ..core.models import User

_NAME_RE = re.compile(r"^(\d{4})_([a-z0-9_]+)\.sql$")
_LOCK = "tapiceria_migraciones"
EMPTY, CURRENT, OLD, NEWER = "vacia", "al_dia", "antigua", "posterior"


@dataclass(frozen=True)
class Migration:
    number: int
    name: str
    path: Path


def run_script(conn, path: Path) -> None:
    text = path.read_text(encoding="utf-8")
    lines = [ln for ln in text.splitlines() if not ln.strip().startswith("--")]
    with conn.cursor() as cur:
        for stmt in "\n".join(lines).split(";"):
            if stmt.strip():
                cur.execute(stmt)
    conn.commit()


def available(folder: Path | None = None) -> list[Migration]:
    folder = folder or base_dir() / "db" / "migrations"
    found = []
    for f in sorted(folder.glob("*.sql")) if folder.is_dir() else []:
        m = _NAME_RE.match(f.name)
        if m:
            found.append(Migration(int(m.group(1)), m.group(2), f))
    if not found or [m.number for m in found] != list(range(1, len(found) + 1)):
        raise AppError(f"Faltan ficheros de actualización en {folder}. Reinstale el programa.")
    return found


def _tables(conn) -> set[str]:
    with conn.cursor() as cur:
        cur.execute("SELECT table_name AS t FROM information_schema.tables"
                    " WHERE table_schema=DATABASE()")
        return {r["t"] for r in cur.fetchall()}


def applied(conn) -> set[int]:
    """Números aplicados. Una base de la 1.0.0 tiene tablas pero no `schema_version`."""
    tables = _tables(conn)
    numbers: set[int] = set()
    if "schema_version" in tables:
        with conn.cursor() as cur:
            cur.execute("SELECT number FROM schema_version")
            numbers = {r["number"] for r in cur.fetchall()}
    conn.commit()                       # suelta los bloqueos de lectura sobre las tablas
    return numbers or ({1} if "users" in tables else set())


def pending(conn, folder: Path | None = None) -> list[Migration]:
    done = applied(conn)
    return [m for m in available(folder) if m.number not in done]


def state(conn, folder: Path | None = None) -> str:
    done, known = applied(conn), {m.number for m in available(folder)}
    if not done:
        return EMPTY
    if done - known:
        return NEWER
    return OLD if known - done else CURRENT


NEWER_MESSAGE = ("La base de datos es de una versión más nueva que este programa. "
                 f"Instale en este equipo la última versión de {APP_NAME}.")
EMPTY_MESSAGE = ("La base de datos todavía no tiene tablas. Ejecute «TapiceriaERP-Admin init-db» "
                 "para crearlas.")
OLD_MESSAGE = ("La base de datos es de una versión anterior y hay que actualizarla. Inicie sesión "
               "como administrador o ejecute «TapiceriaERP-Admin migrate».")


def _mark(conn, items: list[Migration]) -> None:
    with conn.cursor() as cur:
        cur.execute("CREATE TABLE IF NOT EXISTS schema_version ("
                    " number INT PRIMARY KEY,"
                    " name VARCHAR(120) NOT NULL,"
                    " applied_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP) ENGINE=InnoDB")
        for m in items:
            cur.execute("INSERT IGNORE INTO schema_version (number, name) VALUES (%s,%s)",
                        (m.number, m.name))
    conn.commit()


def create_schema(conn, root: Path | None = None) -> None:
    """Instalación nueva: esquema completo, datos iniciales y todas las migraciones apuntadas."""
    db = (root or base_dir()) / "db"
    run_script(conn, db / "schema.sql")
    run_script(conn, db / "seed.sql")
    _mark(conn, available(db / "migrations"))


def apply_pending(conn, folder: Path | None = None) -> list[Migration]:
    """Aplica las pendientes sin copia previa. Para uso normal, `migrate`."""
    todo = pending(conn, folder)
    done = applied(conn)
    if 1 in done:
        _mark(conn, [m for m in available(folder) if m.number == 1])
    for m in todo:
        try:
            run_script(conn, m.path)
        except Exception as exc:
            raise AppError(f"Ha fallado la actualización {m.number:04d} ({m.name}): {exc}") from exc
        _mark(conn, [m])
    return todo


def migrate(database: Database, backups, actor: User | None = None,
            folder: Path | None = None) -> list[Migration]:
    """Actualiza la base con copia previa. `actor` es None desde la línea de comandos."""
    if actor is not None:
        permissions.require(actor.role, "sistema.migrar")
    guard = database.connect()          # solo sostiene el bloqueo: evita dos actualizaciones a la vez
    try:
        with guard.cursor() as cur:
            cur.execute("SELECT GET_LOCK(%s, 0) AS ok", (_LOCK,))
            if cur.fetchone()["ok"] != 1:
                raise ConflictError("Otro equipo está actualizando la base de datos. "
                                    "Espere unos minutos y vuelva a abrir el programa.")
        st = state(guard, folder)
        if st == EMPTY:
            raise ConflictError(EMPTY_MESSAGE)
        if st == NEWER:
            raise ConflictError(NEWER_MESSAGE)
        if st == CURRENT:
            return []

        def work() -> list[Migration]:
            conn = database.connect()
            try:
                return apply_pending(conn, folder)
            finally:
                conn.close()
        return backups.run_protected(actor, work, "La actualización")
    finally:
        guard.close()
