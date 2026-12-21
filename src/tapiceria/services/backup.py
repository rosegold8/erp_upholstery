"""Copias de seguridad y restauración de la base de datos con mariadb-dump / mariadb.

Seguridad y robustez:
- La contraseña NO viaja por línea de comandos (se vería en la lista de procesos): se usa un
  fichero de opciones temporal que se borra siempre al terminar.
- Las copias se escriben en un fichero `.part` y solo se renombran si el volcado terminó bien
  y pasa la verificación (CRC de gzip + marca «Dump completed»): nunca queda una copia a medias.
- Antes de restaurar se hace una copia `pre-restore`; si la restauración falla, se recupera
  automáticamente el estado anterior.
- Un fichero de bloqueo evita que dos equipos copien/restauren a la vez.
"""
from __future__ import annotations

import glob
import gzip
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Callable

from ..core import permissions
from ..core.config import DbConfig
from ..core.db import Database
from ..core.errors import AppError, ConflictError, ValidationError
from ..core.models import User

FILE_RE = re.compile(r"^tapiceria_(\d{8})_(\d{6})_(auto|manual|pre-restore)\.sql\.gz$")
KIND_LABELS = {"auto": "Automática", "manual": "Manual", "pre-restore": "Previa a restauración"}
PRE_RESTORE_KEEP = 5
LOCK_NAME = ".backup.lock"
LOCK_STALE_SECONDS = 30 * 60
_CHUNK = 1 << 20
_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0


@dataclass
class BackupInfo:
    path: Path
    kind: str
    created: datetime
    size: int

    @property
    def name(self) -> str:
        return self.path.name

    @property
    def kind_label(self) -> str:
        return KIND_LABELS[self.kind]


def find_tool(names: tuple[str, ...], bin_dir: Path | None = None) -> Path:
    """Localiza un ejecutable de MariaDB: carpeta configurada, PATH o instalaciones típicas."""
    for n in names:
        if bin_dir:
            hit = shutil.which(n, path=str(bin_dir))
            if hit:
                return Path(hit)
    for n in names:
        hit = shutil.which(n)
        if hit:
            return Path(hit)
    patterns = []
    if sys.platform == "win32":
        for root in (os.environ.get("ProgramFiles", r"C:\Program Files"),
                     os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")):
            patterns += [os.path.join(root, "MariaDB*", "bin"), os.path.join(root, "MySQL", "MySQL Server*", "bin")]
    else:
        patterns += ["/usr/bin", "/usr/local/bin", "/usr/local/mysql/bin"]
    for pat in patterns:
        for d in sorted(glob.glob(pat), reverse=True):
            for n in names:
                hit = shutil.which(n, path=d)
                if hit:
                    return Path(hit)
    raise AppError(
        f"No se encuentra «{names[0]}». Instale MariaDB en este equipo o indique la carpeta "
        "con sus herramientas en config/app.ini (sección [backup], clave bin_dir).")


def _cnf_quote(value: str) -> str:
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'


class BackupService:
    def __init__(self, db_cfg: DbConfig, folder: Path, keep: int = 14,
                 bin_dir: Path | None = None, uow_factory: Callable | None = None,
                 now: Callable[[], datetime] = datetime.now):
        self._cfg, self.folder, self.keep = db_cfg, Path(folder), max(keep, 1)
        self._bin_dir, self._uow, self._now = bin_dir, uow_factory, now

    # ================================================================ consultas
    def list_backups(self, actor: User | None = None) -> list[BackupInfo]:
        """Copias existentes en la carpeta, de la más reciente a la más antigua."""
        if actor is not None:
            permissions.require(actor.role, "copias.gestionar")
        if not self.folder.is_dir():
            return []
        out = []
        for f in self.folder.iterdir():
            m = FILE_RE.match(f.name)
            if m and f.is_file():
                created = datetime.strptime(m.group(1) + m.group(2), "%Y%m%d%H%M%S")
                out.append(BackupInfo(f, m.group(3), created, f.stat().st_size))
        return sorted(out, key=lambda b: b.created, reverse=True)

    def last_backup(self, kinds: tuple[str, ...] = ("auto", "manual")) -> BackupInfo | None:
        return next((b for b in self.list_backups() if b.kind in kinds), None)

    # ================================================================ crear
    def create_backup(self, actor: User, kind: str = "manual") -> BackupInfo:
        permissions.require(actor.role, "copias.gestionar")
        if kind != "manual":
            raise ValidationError("Las copias solicitadas por un usuario son de tipo manual.")
        with self._lock():
            info = self._create("manual", actor)
            self._apply_retention()
        return info

    def create_unattended(self) -> BackupInfo:
        """Copia automática inmediata sin usuario (línea de comandos / tarea programada)."""
        with self._lock():
            info = self._create("auto", None)
            self._apply_retention()
        return info

    def run_if_due(self, interval_hours: int) -> BackupInfo | None:
        """Copia automática si la última (automática o manual) es más antigua que el intervalo.
        Pensada para el planificador: no requiere usuario. Devuelve None si no tocaba."""
        if interval_hours <= 0:
            return None
        last = self.last_backup()
        if last and self._now() - last.created < timedelta(hours=interval_hours):
            return None
        try:
            with self._lock():
                # otro equipo pudo hacerla mientras esperábamos el bloqueo
                last = self.last_backup()
                if last and self._now() - last.created < timedelta(hours=interval_hours):
                    return None
                info = self._create("auto", None)
                self._apply_retention()
                return info
        except ConflictError:
            return None          # otro equipo está copiando: no es un error

    def _create(self, kind: str, actor: User | None) -> BackupInfo:
        """Crea la copia. Debe llamarse con el bloqueo adquirido."""
        self.folder.mkdir(parents=True, exist_ok=True)
        stamp = self._now()
        dest = self.folder / f"tapiceria_{stamp:%Y%m%d_%H%M%S}_{kind}.sql.gz"
        while dest.exists():           # dos copias en el mismo segundo
            stamp += timedelta(seconds=1)
            dest = self.folder / f"tapiceria_{stamp:%Y%m%d_%H%M%S}_{kind}.sql.gz"
        part = dest.with_name(dest.name + ".part")
        tmp = Path(tempfile.mkdtemp(prefix="tapiceria_bk_"))
        try:
            cnf = self._write_cnf(tmp)
            err_file = tmp / "stderr.txt"
            cmd = self._dump_cmd(cnf)
            with open(err_file, "wb") as err, \
                    subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=err,
                                     creationflags=_NO_WINDOW) as proc:
                with gzip.open(part, "wb", compresslevel=6) as gz:
                    shutil.copyfileobj(proc.stdout, gz, _CHUNK)
                code = proc.wait()
            if code != 0:
                raise AppError("La copia de seguridad ha fallado: " + self._read_err(err_file))
            self.verify_backup(part)
            os.replace(part, dest)
        except Exception as exc:
            self._log(dest, kind, False, actor, str(exc))
            if isinstance(exc, AppError):
                raise
            raise AppError(f"La copia de seguridad ha fallado: {exc}") from exc
        finally:
            part.unlink(missing_ok=True)
            shutil.rmtree(tmp, ignore_errors=True)
        info = BackupInfo(dest, kind, stamp, dest.stat().st_size)
        self._log(dest, kind, True, actor, None)
        return info

    # ================================================================ verificar
    def verify_backup(self, path: Path | str) -> None:
        """Comprueba que el fichero es una copia completa de este programa. Lanza AppError si no."""
        path = Path(path)
        if not path.is_file():
            raise ValidationError("El fichero de copia no existe.")
        has_users = completed = False
        try:
            with gzip.open(path, "rb") as gz:      # lee todo: gzip valida el CRC al final
                tail = b""
                for chunk in iter(lambda: gz.read(_CHUNK), b""):
                    data = tail + chunk
                    if not has_users and b"CREATE TABLE `users`" in data:
                        has_users = True
                    tail = data[-200:]
                completed = b"-- Dump completed" in tail
        except (OSError, EOFError) as exc:
            raise ValidationError(f"El fichero está dañado o incompleto: {exc}") from exc
        if not has_users:
            raise ValidationError("El fichero no parece una copia de Tapicería ERP.")
        if not completed:
            raise ValidationError("La copia está incompleta (el volcado no terminó correctamente).")

    # ================================================================ restaurar
    def restore_backup(self, actor: User, path: Path | str) -> BackupInfo:
        """Restaura la base de datos desde una copia. Devuelve la copia de seguridad previa.
        Todos los demás usuarios deben tener la aplicación cerrada."""
        permissions.require(actor.role, "copias.gestionar")
        path = Path(path)
        self.verify_backup(path)
        with self._lock():
            safety = self._create("pre-restore", actor)
            try:
                self._drop_all_objects()
                self._run_restore(path)
            except Exception as exc:
                detail = str(exc)
                try:                                   # volver al estado anterior
                    self._drop_all_objects()
                    self._run_restore(safety.path)
                except Exception as exc2:
                    raise AppError(
                        "La restauración ha fallado y tampoco se ha podido recuperar el estado "
                        f"anterior. Contacte con el administrador. Copia previa: {safety.path}. "
                        f"Detalle: {detail} / {exc2}") from exc
                raise AppError("La restauración ha fallado; se ha recuperado el estado anterior "
                               f"de la base de datos. Detalle: {detail}") from exc
            self._log(path, "pre-restore", True, actor, f"restaurada {path.name}")
            self._apply_retention()
        return safety

    def _drop_all_objects(self) -> None:
        conn = Database(self._cfg).connect()
        try:
            with conn.cursor() as cur:
                cur.execute("SET FOREIGN_KEY_CHECKS=0")
                cur.execute("SELECT table_name AS t, table_type AS ty FROM information_schema.tables"
                            " WHERE table_schema=DATABASE()")
                for r in cur.fetchall():
                    kind = "VIEW" if r["ty"] == "VIEW" else "TABLE"
                    cur.execute(f"DROP {kind} IF EXISTS `{r['t']}`")
                cur.execute("SET FOREIGN_KEY_CHECKS=1")
            conn.commit()
        finally:
            conn.close()

    def _run_restore(self, path: Path) -> None:
        tmp = Path(tempfile.mkdtemp(prefix="tapiceria_rs_"))
        try:
            cnf = self._write_cnf(tmp)
            err_file = tmp / "stderr.txt"
            with open(err_file, "wb") as err, \
                    subprocess.Popen(self._client_cmd(cnf), stdin=subprocess.PIPE,
                                     stdout=subprocess.DEVNULL, stderr=err,
                                     creationflags=_NO_WINDOW) as proc:
                try:
                    with gzip.open(path, "rb") as gz:
                        shutil.copyfileobj(gz, proc.stdin, _CHUNK)
                    proc.stdin.close()
                except (BrokenPipeError, OSError):
                    pass                                # el cliente terminó antes: se informa abajo
                code = proc.wait()
            if code != 0:
                raise AppError(self._read_err(err_file))
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    # ================================================================ retención
    def _apply_retention(self) -> None:
        """Conserva las últimas `keep` automáticas y las últimas 5 previas a restauración.
        Las copias manuales nunca se borran solas."""
        backups = self.list_backups()
        for kind, keep in (("auto", self.keep), ("pre-restore", PRE_RESTORE_KEEP)):
            for old in [b for b in backups if b.kind == kind][keep:]:
                old.path.unlink(missing_ok=True)

    # ================================================================ utilidades
    def _dump_cmd(self, cnf: Path) -> list[str]:
        exe = find_tool(("mariadb-dump", "mysqldump"), self._bin_dir)
        return [str(exe), f"--defaults-extra-file={cnf}", "--single-transaction", "--quick",
                "--routines", "--triggers", "--events", "--hex-blob",
                "--default-character-set=utf8mb4", self._cfg.name]

    def _client_cmd(self, cnf: Path) -> list[str]:
        exe = find_tool(("mariadb", "mysql"), self._bin_dir)
        return [str(exe), f"--defaults-extra-file={cnf}", "--default-character-set=utf8mb4",
                self._cfg.name]

    def _write_cnf(self, folder: Path) -> Path:
        """Fichero de opciones temporal con las credenciales (así no aparecen en el PS)."""
        cnf = folder / "client.cnf"
        fd = os.open(cnf, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write("[client]\n")
            f.write(f"host={_cnf_quote(self._cfg.host)}\nport={int(self._cfg.port)}\n")
            f.write(f"user={_cnf_quote(self._cfg.user)}\npassword={_cnf_quote(self._cfg.password)}\n")
        return cnf

    @staticmethod
    def _read_err(err_file: Path, limit: int = 600) -> str:
        try:
            text = err_file.read_bytes().decode("utf-8", errors="replace").strip()
        except OSError:
            text = ""
        lines = [ln for ln in text.splitlines() if "ssl-verify-server-cert" not in ln]
        return ("\n".join(lines)[-limit:]) or "error desconocido de mariadb"

    @contextmanager
    def _lock(self):
        self.folder.mkdir(parents=True, exist_ok=True)
        lock = self.folder / LOCK_NAME
        for _ in range(2):
            try:
                fd = os.open(lock, os.O_WRONLY | os.O_CREAT | os.O_EXCL)
                with os.fdopen(fd, "w") as f:
                    f.write(f"{os.getpid()} {self._now().isoformat()}")
                break
            except FileExistsError:
                try:
                    if time.time() - lock.stat().st_mtime > LOCK_STALE_SECONDS:
                        lock.unlink(missing_ok=True)       # bloqueo huérfano de un fallo anterior
                        continue
                except OSError:
                    pass
                raise ConflictError("Ya hay una copia o restauración en curso. Inténtelo en unos minutos.")
        else:
            raise ConflictError("No se pudo obtener el bloqueo de copias.")
        try:
            yield
        finally:
            lock.unlink(missing_ok=True)

    def _log(self, path: Path, kind: str, ok: bool, actor: User | None, detail: str | None) -> None:
        """Registro en BD (mejor esfuerzo: la BD puede estar caída o restaurándose)."""
        if self._uow is None:
            return
        try:
            with self._uow() as uow:
                uow.backups.add(str(path), kind, ok)
                uow.audit.log(actor.id if actor else None,
                              "backup_ok" if ok else "backup_error", "backups", None,
                              (detail or path.name)[:500])
        except Exception:
            pass
