"""Copias y restauración REALES con mariadb-dump / mariadb contra la BD de pruebas."""
import gzip
import subprocess
from datetime import datetime, timedelta

import pytest

from tapiceria.core import crypto, permissions
from tapiceria.core.db import UnitOfWork
from tapiceria.core.errors import AppError, ConflictError, ValidationError
from tapiceria.core.models import User
from tapiceria.domain.party import Party
from tapiceria.services import backup as bk
from tapiceria.services.backup import BackupService, RecoveryKeyNeeded, find_tool
from tapiceria.services.parties import PartiesService

pytestmark = pytest.mark.integration
ADMIN = User(1, "admin", "Admin", permissions.ADMIN)


@pytest.fixture
def env(database, tmp_path):
    try:
        find_tool(("mariadb-dump", "mysqldump"))
        find_tool(("mariadb", "mysql"))
    except AppError:
        pytest.skip("herramientas de MariaDB no disponibles")
    conn = database.connect()
    with conn.cursor() as cur:
        cur.execute("SET FOREIGN_KEY_CHECKS=0")
        for t in ("payments", "sales_document_lines", "sales_documents", "customers",
                  "audit_log", "backups_log", "users"):
            cur.execute(f"TRUNCATE {t}")
        cur.execute("INSERT INTO users (id, username, full_name, password_hash, role)"
                    " VALUES (1,'admin','Admin','x','administrador')")
        cur.execute("SET FOREIGN_KEY_CHECKS=1")
    conn.commit()
    conn.close()
    f = lambda: UnitOfWork(database)

    class E:
        pass
    e = E()
    e.db, e.f = database, f
    e.now = [datetime(2026, 3, 10, 12, 0, 0)]
    e.svc = BackupService(database.cfg, tmp_path / "backups", keep=2, uow_factory=f,
                          now=lambda: e.now[0])
    e.customers = PartiesService(f, "customer")
    e.names = lambda: [p.name for p in e.customers.search(ADMIN, include_inactive=True)]
    return e


def backups_log(env):
    with env.f() as uow, uow.conn.cursor() as cur:
        cur.execute("SELECT kind, ok FROM backups_log ORDER BY id DESC")
        return cur.fetchall()

def test_copia_y_restauracion_reales(env):
    env.customers.create(ADMIN, Party(name="Ana Gómez", tax_id="12345678Z", city="Cádiz"))
    env.customers.create(ADMIN, Party(name="Ñandú S.L."))
    info = env.svc.create_backup(ADMIN)
    assert info.kind == "manual" and info.size > 500 and info.path.exists()
    env.svc.verify_backup(info.path)
    # se estropean los datos: se borra uno y se añade otro
    with env.f() as uow, uow.conn.cursor() as cur:
        cur.execute("DELETE FROM customers WHERE name LIKE 'Ana%'")
    env.customers.create(ADMIN, Party(name="Intruso"))
    assert sorted(env.names()) == ["Intruso", "Ñandú S.L."]
    safety = env.svc.restore_backup(ADMIN, info.path)
    assert sorted(env.names()) == ["Ana Gómez", "Ñandú S.L."]       # acentos y eñes intactos
    assert env.customers.search(ADMIN, "cadiz")[0].tax_id == "12345678Z"
    assert safety.kind == "pre-restore" and safety.path.exists()
    with env.f() as uow:
        assert uow.users.get_by_username("admin") is not None
        with uow.conn.cursor() as cur:                              # la vista también se restauró
            cur.execute("SELECT COUNT(*) AS n FROM v_customer_balance")
            assert cur.fetchone()["n"] == 2
    # y la copia previa permite deshacer la restauración
    env.svc.restore_backup(ADMIN, safety.path)
    assert sorted(env.names()) == ["Intruso", "Ñandú S.L."]


def test_restauracion_fallida_recupera_el_estado_anterior(env, tmp_path):
    env.customers.create(ADMIN, Party(name="Cliente Original"))
    bad = tmp_path / "mala.sql.gz"
    with gzip.open(bad, "wb") as f:       # pasa la verificación pero su SQL es inválido
        f.write(b"CREATE TABLE `users` (id int);\nESTO NO ES SQL VALIDO;\n-- Dump completed on 2026\n")
    with pytest.raises(AppError, match="recuperado el estado anterior"):
        env.svc.restore_backup(ADMIN, bad)
    assert env.names() == ["Cliente Original"]                      # nada se perdió
    with env.f() as uow:
        assert uow.users.get_by_username("admin") is not None       # las tablas siguen ahí


@pytest.mark.parametrize("content", [b"no es gzip", None])
def test_copia_invalida_se_rechaza_sin_tocar_la_bd(env, tmp_path, content):
    env.customers.create(ADMIN, Party(name="Cliente Original"))
    bad = tmp_path / "x.sql.gz"
    if content is None:
        with gzip.open(bad, "wb") as f:
            f.write(b"-- sin tablas\n-- Dump completed on 2026\n")
    else:
        bad.write_bytes(content)
    with pytest.raises(ValidationError):
        env.svc.restore_backup(ADMIN, bad)
    assert env.names() == ["Cliente Original"]
    assert env.svc.list_backups() == []                            # ni siquiera se hizo copia previa


def test_la_contrasena_nunca_viaja_por_linea_de_comandos(env, monkeypatch):
    seen = []
    real = subprocess.Popen

    def spy(cmd, *a, **k):
        seen.append(list(cmd))
        return real(cmd, *a, **k)
    monkeypatch.setattr(bk.subprocess, "Popen", spy)
    env.svc.create_backup(ADMIN)
    assert seen and all(env.db.cfg.password not in " ".join(c) for c in seen)
    cnf = next(a.split("=", 1)[1] for a in seen[0] if a.startswith("--defaults-extra-file="))
    assert not __import__("pathlib").Path(cnf).exists()            # fichero temporal eliminado


def test_automaticas_retencion_y_registro_en_bd(env):
    made = []
    for h in range(5):                                             # 5 copias en 5 días
        env.now[0] = datetime(2026, 3, 10 + h, 3, 0, 0)
        info = env.svc.run_if_due(24)
        made.append(info)
        assert info and info.kind == "auto"
        assert env.svc.run_if_due(24) is None                      # inmediatamente después, no toca
    autos = [b for b in env.svc.list_backups() if b.kind == "auto"]
    assert [b.created.day for b in autos] == [14, 13]               # keep=2
    manual = env.svc.create_backup(ADMIN)
    env.now[0] += timedelta(days=30)
    env.svc.run_if_due(24)
    assert manual.path.exists()                                    # las manuales no se borran solas
    rows = backups_log(env)
    assert len(rows) >= 6 and all(r["ok"] for r in rows)
    assert {r["kind"] for r in rows} == {"auto", "manual"}


def test_copia_fallida_no_deja_fichero_y_queda_registrada(env, monkeypatch):
    monkeypatch.setattr(env.svc, "_dump_cmd", lambda cnf: [
        __import__("sys").executable, "-c", "import sys; sys.stderr.write('acceso denegado'); sys.exit(2)"])
    with pytest.raises(AppError, match="acceso denegado"):
        env.svc.create_backup(ADMIN)
    assert env.svc.list_backups() == []
    assert not list(env.svc.folder.glob("*.part")) and not (env.svc.folder / bk.LOCK_NAME).exists()
    assert [(r["kind"], r["ok"]) for r in backups_log(env)] == [("manual", 0)]


def test_dos_copias_a_la_vez(env):
    with env.svc._lock():
        with pytest.raises(ConflictError, match="en curso"):
            env.svc.create_backup(ADMIN)
    assert env.svc.create_backup(ADMIN).path.exists()               # y libre al terminar


# ---------------- cifrado (SEG-01 y SEG-02) ----------------
@pytest.fixture
def encrypted(env):
    env.key = crypto.new_key()
    env.svc.enable_encryption(ADMIN, env.key, env.key[-9:])
    yield env
    with env.f() as uow, uow.conn.cursor() as cur:
        cur.execute("DELETE FROM settings WHERE k='backup_key'")


def test_copia_cifrada_se_restaura_en_otro_equipo_solo_con_la_clave(encrypted):
    env = encrypted
    env.customers.create(ADMIN, Party(name="Cliente Secreto"))
    info = env.svc.create_backup(ADMIN)
    assert info.encrypted and info.name.endswith(".sql.gz.enc")
    with pytest.raises(OSError):
        gzip.open(info.path).read()
    env.svc.verify_backup(info.path)
    # otro equipo: base sin clave guardada
    with env.f() as uow, uow.conn.cursor() as cur:
        cur.execute("DELETE FROM settings WHERE k='backup_key'")
        cur.execute("DELETE FROM customers")
    assert env.svc.needs_key(info.path)
    with pytest.raises(RecoveryKeyNeeded):
        env.svc.restore_backup(ADMIN, info.path)
    with pytest.raises(ValidationError, match="otra clave"):
        env.svc.restore_backup(ADMIN, info.path, crypto.new_key())
    assert env.names() == []                                       # nada cambió
    env.svc.restore_backup(ADMIN, info.path, env.key.lower())
    assert env.names() == ["Cliente Secreto"]
    assert env.svc.recovery_key(ADMIN) == env.key                  # el cifrado sigue activo


def test_restaurar_una_copia_antigua_no_desactiva_el_cifrado(env):
    plain = env.svc.create_backup(ADMIN)
    assert not plain.encrypted
    key = crypto.new_key()
    env.svc.enable_encryption(ADMIN, key, key[-9:])
    safety = env.svc.restore_backup(ADMIN, plain.path)
    assert safety.encrypted and env.svc.recovery_key(ADMIN) == key
    with env.f() as uow, uow.conn.cursor() as cur:
        cur.execute("DELETE FROM settings WHERE k='backup_key'")


def test_restauracion_fallida_con_cifrado_recupera_el_estado(encrypted, tmp_path):
    env = encrypted
    env.customers.create(ADMIN, Party(name="Cliente Original"))
    bad = tmp_path / "mala.sql.gz"
    with gzip.open(bad, "wb") as f:
        f.write(b"CREATE TABLE `users` (id int);\nNO ES SQL;\n-- Dump completed on 2026\n")
    with pytest.raises(AppError, match="recuperado el estado anterior"):
        env.svc.restore_backup(ADMIN, bad)
    assert env.names() == ["Cliente Original"] and env.svc.encryption_enabled()


def test_activar_exige_haber_guardado_la_clave(env):
    key = crypto.new_key()
    with pytest.raises(ValidationError, match="no coinciden"):
        env.svc.enable_encryption(ADMIN, key, "AAAA-AAAA")
    assert not env.svc.encryption_enabled()


def test_si_no_se_puede_leer_la_clave_no_se_hace_copia_sin_cifrar(encrypted, monkeypatch):
    def broken():
        raise AppError("sin conexión")
    monkeypatch.setattr(encrypted.svc, "_uow", broken)
    with pytest.raises(AppError):
        encrypted.svc.create_backup(ADMIN)
    assert encrypted.svc.list_backups() == []
    assert not list(encrypted.svc.folder.glob("*.part"))


def test_los_cambios_se_guardan_con_valor_anterior_y_nuevo(env):
    cid = env.customers.create(ADMIN, Party(name="Ñandú"))
    env.customers.update(ADMIN, Party(name="Ñandú SL", id=cid))
    with env.f() as uow, uow.conn.cursor() as cur:
        cur.execute("SELECT user_id, changes, created_at FROM audit_log WHERE action='cliente_edicion'")
        row = cur.fetchone()
    assert row["user_id"] == 1 and row["created_at"]
    assert __import__("json").loads(row["changes"]) == {"name": ["Ñandú", "Ñandú SL"]}


def test_logotipo_y_datos_de_empresa_viajan_en_la_copia(env):
    from dataclasses import replace
    from tapiceria.domain.company import Company
    from tapiceria.services.company import CompanyService
    from tests.unit.test_company import VALID, image
    svc = CompanyService(env.f)
    svc.save(ADMIN, replace(VALID, logo=image()))
    saved = svc.get(ADMIN)
    info = env.svc.create_backup(ADMIN)
    with env.f() as uow, uow.conn.cursor() as cur:
        cur.execute("DELETE FROM company_logo")
    env.svc.restore_backup(ADMIN, info.path)
    assert svc.get(ADMIN) == saved and isinstance(saved, Company) and saved.logo
