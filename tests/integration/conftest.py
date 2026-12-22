"""Fixtures de integración. Se omiten si no hay BD de pruebas configurada.

Variables: TAPICERIA_TEST_HOST, _PORT, _USER, _PASSWORD, _DB (por defecto tapiceria_test).
¡La BD de pruebas se vacía y recrea en cada ejecución!
"""
import os
from pathlib import Path

import pytest

from tapiceria.core.config import DbConfig
from tapiceria.core.db import Database
from tapiceria.tools.migrations import create_schema

ROOT = Path(__file__).resolve().parents[2]


def empty_database(db: Database) -> None:
    conn = db.connect()
    with conn.cursor() as cur:
        cur.execute("SET FOREIGN_KEY_CHECKS=0")
        cur.execute("SELECT table_name AS t, table_type AS ty FROM information_schema.tables "
                    "WHERE table_schema=DATABASE()")
        for r in cur.fetchall():
            kind = "VIEW" if r["ty"] == "VIEW" else "TABLE"
            cur.execute(f"DROP {kind} IF EXISTS `{r['t']}`")
        cur.execute("SET FOREIGN_KEY_CHECKS=1")
    conn.commit()
    conn.close()


def rebuild(db: Database) -> None:
    empty_database(db)
    conn = db.connect()
    create_schema(conn, ROOT)
    conn.close()


@pytest.fixture(scope="session")
def database():
    pw = os.environ.get("TAPICERIA_TEST_PASSWORD")
    if pw is None:
        pytest.skip("Sin BD de pruebas (defina TAPICERIA_TEST_PASSWORD)")
    cfg = DbConfig(
        host=os.environ.get("TAPICERIA_TEST_HOST", "127.0.0.1"),
        port=int(os.environ.get("TAPICERIA_TEST_PORT", 3306)),
        name=os.environ.get("TAPICERIA_TEST_DB", "tapiceria_test"),
        user=os.environ.get("TAPICERIA_TEST_USER", "tapiceria"),
        password=pw,
    )
    assert cfg.name.endswith("_test"), "Por seguridad la BD de pruebas debe acabar en _test"
    db = Database(cfg)
    rebuild(db)
    return db
