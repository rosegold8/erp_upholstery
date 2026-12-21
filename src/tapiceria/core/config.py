"""Carga de configuración desde un fichero INI (no se guarda en git)."""
from __future__ import annotations

import configparser
import os
import sys
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class DbConfig:
    host: str = "127.0.0.1"
    port: int = 3306
    name: str = "tapiceria"
    user: str = "tapiceria"
    password: str = ""


@dataclass(frozen=True)
class AppConfig:
    db: DbConfig
    backup_folder: Path = Path("backups")
    backup_keep: int = 14
    backup_auto_hours: int = 24      # 0 = sin copias automáticas en este equipo
    backup_bin_dir: Path | None = None   # carpeta con mariadb-dump / mariadb (opcional)


def base_dir() -> Path:
    """Carpeta de la aplicación (junto al .exe si está empaquetada)."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parents[3]


def config_path() -> Path:
    env = os.environ.get("TAPICERIA_CONFIG")
    return Path(env) if env else base_dir() / "config" / "app.ini"


def _decode(raw: bytes) -> str:
    """UTF-8 (con o sin BOM); si no lo es, ANSI de Windows. El instalador y el Bloc de notas
    pueden guardar app.ini en ANSI, y un acento en la contraseña no debe romper la lectura."""
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        return raw.decode("cp1252", errors="replace")


def load_config(path: Path | None = None) -> AppConfig:
    path = path or config_path()
    parser = configparser.ConfigParser(interpolation=None)   # permite «%» en contraseñas
    try:
        raw = path.read_bytes()
    except OSError:
        raise FileNotFoundError(
            f"No se encuentra el fichero de configuración: {path}\n"
            "Copie config/app.example.ini a config/app.ini y ajuste los datos."
        ) from None
    parser.read_string(_decode(raw))
    d = parser["database"] if parser.has_section("database") else {}
    db = DbConfig(
        host=d.get("host", "127.0.0.1"),
        port=int(d.get("port", 3306)),
        name=d.get("name", "tapiceria"),
        user=d.get("user", "tapiceria"),
        password=d.get("password", ""),
    )
    b = parser["backup"] if parser.has_section("backup") else {}
    folder = Path(b.get("folder", "backups"))
    if not folder.is_absolute():
        folder = base_dir() / folder
    bin_dir = b.get("bin_dir", "").strip()
    return AppConfig(db=db, backup_folder=folder, backup_keep=max(int(b.get("keep", 14)), 1),
                     backup_auto_hours=max(int(b.get("auto_hours", 24)), 0),
                     backup_bin_dir=Path(bin_dir) if bin_dir else None)
