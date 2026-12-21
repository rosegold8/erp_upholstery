"""Instalación inicial: crea tablas, datos semilla y el primer administrador.

Uso:  python -m tapiceria.tools.init_db
Requiere haber ejecutado antes db/setup_db.sql y creado config/app.ini.
"""
from __future__ import annotations

import getpass
import os
import sys
from pathlib import Path

from ..core.config import base_dir, load_config
from ..core.db import Database, UnitOfWork
from ..core.errors import AppError
from ..services.auth import AuthService


def run_script(conn, path: Path) -> None:
    text = path.read_text(encoding="utf-8")
    lines = [ln for ln in text.splitlines() if not ln.strip().startswith("--")]
    with conn.cursor() as cur:
        for stmt in "\n".join(lines).split(";"):
            if stmt.strip():
                cur.execute(stmt)
    conn.commit()


def read_password(prompt: str) -> str:
    """Contraseña oculta en un terminal; si la entrada está redirigida (instalación por
    script), se lee de la entrada estándar. getpass leería del teclado y se quedaría esperando."""
    return getpass.getpass(prompt) if sys.stdin.isatty() else input(prompt)


def main() -> int:
    cfg = load_config()
    db = Database(cfg.db)
    conn = db.connect()
    try:
        with conn.cursor() as cur:
            cur.execute("SHOW TABLES LIKE 'users'")
            exists = cur.fetchone() is not None
        if exists:
            print("Las tablas ya existen: no se vuelve a crear el esquema.")
        else:
            run_script(conn, base_dir() / "db" / "schema.sql")
            run_script(conn, base_dir() / "db" / "seed.sql")
            print("Esquema y datos iniciales creados.")
    finally:
        conn.close()

    auth = AuthService(lambda: UnitOfWork(db))
    with UnitOfWork(db) as uow:
        has_users = uow.users.count() > 0
    if has_users:
        print("Ya existe al menos un usuario.")
        return 0
    interactive = sys.stdin.isatty()
    username = (os.environ.get("TAPICERIA_ADMIN_USER") or
                input("Usuario administrador [admin]: ").strip() or "admin")
    full_name = (os.environ.get("TAPICERIA_ADMIN_NAME") or
                 input("Nombre completo: ").strip() or "Administrador")
    while True:
        env_pwd = os.environ.get("TAPICERIA_ADMIN_PASSWORD")
        if env_pwd:
            pwd = env_pwd
        else:
            pwd = read_password("Contraseña (mín. 8, letras y números): ")
            if pwd != read_password("Repita la contraseña: "):
                print("Las contraseñas no coinciden.")
                if not interactive:
                    return 1                 # sin terminal no se puede reintentar
                continue
        try:
            auth.create_first_admin(username, full_name, pwd)
            break
        except AppError as exc:
            print(exc)
            if not interactive or env_pwd:
                return 1
    print("Administrador creado. Ya puede ejecutar la aplicación.")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (AppError, FileNotFoundError) as exc:
        print(f"Error: {exc}")
        sys.exit(1)
