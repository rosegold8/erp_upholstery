"""Herramienta de administración por línea de comandos (TapiceriaERP-Admin.exe).

    TapiceriaERP-Admin init-db        crea tablas y el primer administrador
    TapiceriaERP-Admin migrate        actualiza la base de datos (con copia previa)
    TapiceriaERP-Admin check          comprueba configuración, BD, carpeta de copias y herramientas
    TapiceriaERP-Admin backup [--if-due]   copia de seguridad (apta para el Programador de tareas)
    TapiceriaERP-Admin version
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from . import __version__
from .core.branding import APP_NAME
from .core.config import AppConfig, config_path, load_config
from .core.db import Database, UnitOfWork
from .core.errors import AppError
from .services.backup import BackupService, find_tool
from .tools import migrations

OK, FAIL, WARN = "[ OK ]", "[FALLO]", "[AVISO]"


def build_backup_service(cfg: AppConfig) -> BackupService:
    db = Database(cfg.db)
    return BackupService(cfg.db, cfg.backup_folder, cfg.backup_keep, cfg.backup_bin_dir,
                         lambda: UnitOfWork(db))


def cmd_check(cfg: AppConfig, out=print) -> int:
    """Devuelve 0 si todo lo imprescindible está bien. Los avisos no cuentan como error."""
    problems = 0
    out(f"{OK} Configuración leída de {config_path()}")
    try:
        conn = Database(cfg.db).connect()
    except AppError as exc:
        out(f"{FAIL} {exc}")
        return 1
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT VERSION() AS v")
            out(f"{OK} Conexión con MariaDB {cur.fetchone()['v']} en {cfg.db.host}:{cfg.db.port} "
                f"(base de datos «{cfg.db.name}»)")
            cur.execute("SHOW TABLES LIKE 'users'")
            if cur.fetchone() is None:
                out(f"{FAIL} Faltan las tablas: ejecute «init-db» primero.")
                return 1
            st = migrations.state(conn)
            if st == migrations.CURRENT:
                out(f"{OK} Base de datos actualizada (versión de esquema "
                    f"{max(migrations.applied(conn))})")
            else:
                out(f"{FAIL} " + (migrations.OLD_MESSAGE if st == migrations.OLD
                                  else migrations.NEWER_MESSAGE))
                problems += 1
            cur.execute("SELECT COUNT(*) AS n FROM users WHERE role='administrador' AND active=1")
            n = cur.fetchone()["n"]
            if n:
                out(f"{OK} Esquema creado; {n} administrador(es) activo(s)")
            else:
                out(f"{FAIL} No hay ningún administrador activo.")
                problems += 1
    finally:
        conn.close()
    for label, names in (("mariadb-dump", ("mariadb-dump", "mysqldump")), ("mariadb", ("mariadb", "mysql"))):
        try:
            out(f"{OK} Herramienta {label}: {find_tool(names, cfg.backup_bin_dir)}")
        except AppError as exc:
            out(f"{WARN} {exc} (sin ella no funcionan las copias de seguridad en este equipo)")
    try:
        cfg.backup_folder.mkdir(parents=True, exist_ok=True)
        probe = cfg.backup_folder / ".escritura_ok"
        probe.write_text("ok")
        probe.unlink()
        out(f"{OK} Carpeta de copias escribible: {cfg.backup_folder}")
    except OSError as exc:
        out(f"{FAIL} No se puede escribir en la carpeta de copias {cfg.backup_folder}: {exc}")
        problems += 1
    out(f"{OK if cfg.backup_auto_hours else WARN} Copias automáticas: "
        + (f"cada {cfg.backup_auto_hours} h" if cfg.backup_auto_hours else "desactivadas en este equipo"))
    return 1 if problems else 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="TapiceriaERP-Admin", description=f"Administración de {APP_NAME}")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("init-db", help="crear tablas y primer administrador")
    sub.add_parser("migrate", help="actualizar la base de datos a esta versión del programa")
    sub.add_parser("check", help="comprobar la instalación")
    b = sub.add_parser("backup", help="hacer una copia de seguridad")
    b.add_argument("--if-due", action="store_true",
                   help="solo si la última copia es más antigua que auto_hours")
    sub.add_parser("version", help="mostrar la versión")
    args = ap.parse_args(argv)
    try:
        if args.cmd == "version":
            print(f"{APP_NAME} {__version__}")
            return 0
        if args.cmd == "init-db":
            from .tools.init_db import main as init_main
            return init_main()
        cfg = load_config()
        if args.cmd == "check":
            return cmd_check(cfg)
        svc = build_backup_service(cfg)
        if args.cmd == "migrate":
            done = migrations.migrate(Database(cfg.db), svc)
            print("Actualizaciones aplicadas: " + ", ".join(f"{m.number:04d} {m.name}" for m in done)
                  if done else "La base de datos ya estaba actualizada.")
            return 0
        if args.if_due:
            info = svc.run_if_due(cfg.backup_auto_hours or 24)
            print(f"Copia creada: {info.path}" if info else "No toca copia todavía.")
        else:
            print(f"Copia creada: {svc.create_unattended().path}")
        return 0
    except (AppError, FileNotFoundError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    except EOFError:
        print("Error: no hay datos de entrada. En instalaciones desatendidas defina las variables "
              "TAPICERIA_ADMIN_USER, TAPICERIA_ADMIN_NAME y TAPICERIA_ADMIN_PASSWORD.", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
