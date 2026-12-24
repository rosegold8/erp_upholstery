import gzip
import os
import time
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from tapiceria.core import permissions
from tapiceria.core.config import DbConfig
from tapiceria.core.errors import AppError, ConflictError, PermissionDenied, ValidationError
from tapiceria.core.models import User
from tapiceria.services import backup as bk
from tapiceria.services.backup import BackupInfo, BackupService, find_tool

ADMIN = User(1, "admin", "Admin", permissions.ADMIN)
VEND = User(2, "v", "V", permissions.VENDEDOR)
CFG = DbConfig(password='pa"ss\\word%1')
GOOD = b"-- MariaDB dump\nCREATE TABLE `users` (id int);\nINSERT INTO users VALUES (1);\n-- Dump completed on 2026-03-10\n"


def write_backup(folder: Path, when: datetime, kind: str, content: bytes = GOOD) -> Path:
    p = folder / f"tapiceria_{when:%Y%m%d_%H%M%S}_{kind}.sql.gz"
    with gzip.open(p, "wb") as f:
        f.write(content)
    return p


@pytest.fixture
def svc(tmp_path):
    now = [datetime(2026, 3, 10, 12, 0, 0)]
    s = BackupService(CFG, tmp_path / "bk", keep=3, now=lambda: now[0])
    s.clock = now
    return s


# ---------------- listado ----------------
def test_listado_ordenado_y_solo_ficheros_validos(svc):
    svc.folder.mkdir()
    write_backup(svc.folder, datetime(2026, 3, 1, 8, 0, 0), "auto")
    write_backup(svc.folder, datetime(2026, 3, 5, 9, 30, 0), "manual")
    write_backup(svc.folder, datetime(2026, 3, 3, 1, 0, 0), "pre-restore")
    (svc.folder / "otro.txt").write_text("x")
    (svc.folder / "tapiceria_20260301_080000_auto.sql.gz.part").write_text("x")
    infos = svc.list_backups()
    assert [(b.kind, b.created.day) for b in infos] == [("manual", 5), ("pre-restore", 3), ("auto", 1)]
    assert infos[0].kind_label == "Manual" and infos[0].size > 0
    assert svc.last_backup().kind == "manual"                      # ignora las previas a restauración
    assert svc.last_backup(("pre-restore",)).created.day == 3


def test_listado_sin_carpeta(svc):
    assert svc.list_backups() == [] and svc.last_backup() is None


def test_listado_exige_permiso_si_hay_usuario(svc):
    with pytest.raises(PermissionDenied):
        svc.list_backups(VEND)
    assert svc.list_backups(ADMIN) == []


# ---------------- verificación ----------------
def test_verificacion_acepta_copia_completa(svc, tmp_path):
    svc.verify_backup(write_backup(tmp_path, datetime(2026, 1, 1), "manual"))


@pytest.mark.parametrize("content,msg", [
    (b"-- MariaDB dump\nCREATE TABLE `otra` (id int);\n-- Dump completed on x\n", "no parece"),
    (b"-- MariaDB dump\nCREATE TABLE `users` (id int);\nINSERT INTO users VALUES (1);\n", "incompleta"),
    (b"", "no parece"),
])
def test_verificacion_rechaza_copias_invalidas(svc, tmp_path, content, msg):
    with pytest.raises(ValidationError, match=msg):
        svc.verify_backup(write_backup(tmp_path, datetime(2026, 1, 1), "manual", content))


def test_verificacion_detecta_fichero_truncado_o_corrupto(svc, tmp_path):
    good = write_backup(tmp_path, datetime(2026, 1, 1), "manual", GOOD * 500)
    data = good.read_bytes()
    trunc = tmp_path / "t.sql.gz"
    trunc.write_bytes(data[: len(data) // 2])
    with pytest.raises(ValidationError, match="dañado o incompleto"):
        svc.verify_backup(trunc)
    notgz = tmp_path / "n.sql.gz"
    notgz.write_bytes(b"esto no es gzip")
    with pytest.raises(ValidationError, match="dañado"):
        svc.verify_backup(notgz)
    with pytest.raises(ValidationError, match="no existe"):
        svc.verify_backup(tmp_path / "nada.sql.gz")


def test_verificacion_en_ficheros_grandes_con_marcador_cortado_entre_bloques(svc, tmp_path, monkeypatch):
    monkeypatch.setattr(bk, "_CHUNK", 64)       # bloques diminutos: el texto cruza límites
    p = write_backup(tmp_path, datetime(2026, 1, 1), "manual",
                     b"-- dump\n" + b"x" * 300 + b"\nCREATE TABLE `users` (id int);\n" + b"y" * 300
                     + b"\n-- Dump completed on 2026\n")
    svc.verify_backup(p)


# ---------------- retención ----------------
def test_retencion_conserva_las_ultimas_automaticas_y_no_toca_las_manuales(svc):
    svc.folder.mkdir()
    for d in range(1, 7):
        write_backup(svc.folder, datetime(2026, 3, d, 3, 0, 0), "auto")
    manual = write_backup(svc.folder, datetime(2026, 1, 1, 3, 0, 0), "manual")
    for d in range(1, 9):
        write_backup(svc.folder, datetime(2026, 2, d, 3, 0, 0), "pre-restore")
    svc._apply_retention()
    autos = [b.created.day for b in svc.list_backups() if b.kind == "auto"]
    pres = [b for b in svc.list_backups() if b.kind == "pre-restore"]
    assert autos == [6, 5, 4]                       # keep=3
    assert len(pres) == bk.PRE_RESTORE_KEEP
    assert manual.exists()


# ---------------- planificación ----------------
def test_run_if_due(svc, monkeypatch):
    created = []

    def fake_create(kind, actor):
        created.append(kind)
        info = BackupInfo(svc.folder / "x", kind, svc.clock[0], 1)
        write_backup(svc.folder, svc.clock[0], kind)
        return info
    monkeypatch.setattr(svc, "_create", fake_create)
    assert svc.run_if_due(0) is None                               # desactivadas
    assert svc.run_if_due(24).kind == "auto"                       # nunca hubo copia
    svc.clock[0] += timedelta(hours=23)
    assert svc.run_if_due(24) is None                              # aún no toca
    svc.clock[0] += timedelta(hours=2)
    assert svc.run_if_due(24).kind == "auto"
    assert created == ["auto", "auto"]


def test_una_copia_manual_reciente_evita_la_automatica(svc, monkeypatch):
    svc.folder.mkdir()
    write_backup(svc.folder, svc.clock[0] - timedelta(hours=1), "manual")
    monkeypatch.setattr(svc, "_create", lambda *a: pytest.fail("no debía copiar"))
    assert svc.run_if_due(24) is None


def test_run_if_due_si_otro_equipo_esta_copiando_no_es_error(svc):
    svc.folder.mkdir()
    (svc.folder / bk.LOCK_NAME).write_text("otro equipo")
    assert svc.run_if_due(24) is None


# ---------------- bloqueo ----------------
def test_bloqueo_exclusivo_y_se_libera(svc):
    with svc._lock():
        with pytest.raises(ConflictError, match="en curso"):
            with svc._lock():
                pass
        assert (svc.folder / bk.LOCK_NAME).exists()
    assert not (svc.folder / bk.LOCK_NAME).exists()
    with svc._lock():                       # reutilizable
        pass


def test_bloqueo_huerfano_se_recupera(svc):
    svc.folder.mkdir()
    lock = svc.folder / bk.LOCK_NAME
    lock.write_text("muerto")
    old = time.time() - bk.LOCK_STALE_SECONDS - 60
    os.utime(lock, (old, old))
    with svc._lock():
        pass


def test_bloqueo_se_libera_aunque_falle_la_operacion(svc):
    with pytest.raises(RuntimeError):
        with svc._lock():
            raise RuntimeError("boom")
    assert not (svc.folder / bk.LOCK_NAME).exists()


# ---------------- credenciales y herramientas ----------------
def test_la_contrasena_va_en_fichero_temporal_y_no_en_la_linea_de_comandos(svc, tmp_path):
    cnf = svc._write_cnf(tmp_path)
    text = cnf.read_text(encoding="utf-8")
    assert 'password="pa\\"ss\\\\word%1"' in text and "[client]" in text
    assert "user=" in text and "host=" in text
    svc._bin_dir = None
    try:
        cmd = svc._dump_cmd(cnf)
    except AppError:
        pytest.skip("mariadb-dump no instalado")
    assert not any("pa\"ss" in c or "word%1" in c for c in cmd)
    assert cmd[1] == f"--defaults-extra-file={cnf}"          # debe ser la primera opción


def test_cnf_se_crea_solo_para_el_propietario(svc, tmp_path):
    cnf = svc._write_cnf(tmp_path)
    if os.name == "posix":
        assert cnf.stat().st_mode & 0o077 == 0
    with pytest.raises(FileExistsError):
        svc._write_cnf(tmp_path)                              # O_EXCL: nunca sobrescribe


def test_find_tool_en_carpeta_indicada_y_error_claro(tmp_path, monkeypatch):
    monkeypatch.setenv("PATH", str(tmp_path / "vacio"))
    monkeypatch.setattr(bk.glob, "glob", lambda p: [])
    with pytest.raises(AppError, match="bin_dir"):
        find_tool(("herramienta-inexistente",), None)
    name = "mariadb-dump" + (".exe" if os.name == "nt" else "")
    exe = tmp_path / name
    exe.write_text("x")
    exe.chmod(0o755)
    assert find_tool(("mariadb-dump",), tmp_path).name.lower() == name


# ---------------- permisos ----------------
def test_operaciones_exigen_administrador(svc, tmp_path):
    with pytest.raises(PermissionDenied):
        svc.create_backup(VEND)
    with pytest.raises(PermissionDenied):
        svc.restore_backup(VEND, tmp_path / "x.sql.gz")
    with pytest.raises(ValidationError, match="manual"):
        svc.create_backup(ADMIN, "auto")


def test_prefiere_mariadb_aunque_mysql_este_en_el_path(tmp_path, monkeypatch):
    """Con MySQL en el PATH y MariaDB en Archivos de programa se usa MariaDB: el mysqldump de MySQL no sabe copiarla."""
    from tapiceria.services import backup
    mysql, maria = tmp_path / "mysql", tmp_path / "MariaDB 11.8" / "bin"
    for folder, name in ((mysql, "mysqldump.exe"), (maria, "mariadb-dump.exe")):
        folder.mkdir(parents=True)
        (folder / name).write_text("")
        (folder / name).chmod(0o755)
    monkeypatch.setattr(backup.sys, "platform", "win32")
    monkeypatch.setenv("ProgramFiles", str(tmp_path))
    monkeypatch.setenv("ProgramFiles(x86)", str(tmp_path / "x86"))
    monkeypatch.setattr(backup.shutil, "which", lambda n, path=None: next(
        (str(p) for p in [(mysql if path is None else Path(path)) / f"{n}.exe"] if p.exists()), None))
    names = ("mariadb-dump", "mysqldump")
    assert backup.find_tool(names).parent == maria
    (maria / "mariadb-dump.exe").unlink()
    assert backup.find_tool(names).parent == mysql                 # si no hay otra cosa, lo que haya
    assert backup.find_tool(names, mysql).parent == mysql          # la carpeta configurada manda
