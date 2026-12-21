import pytest

from tapiceria import cli
from tapiceria.core.config import AppConfig
from tapiceria.services.backup import find_tool
from tapiceria.core.errors import AppError
from tapiceria.tools import init_db

pytestmark = pytest.mark.integration


@pytest.fixture
def cfg_env(database, tmp_path, monkeypatch):
    conn = database.connect()
    with conn.cursor() as cur:
        cur.execute("SET FOREIGN_KEY_CHECKS=0")
        for t in ("audit_log", "backups_log", "users"):
            cur.execute(f"TRUNCATE {t}")
        cur.execute("SET FOREIGN_KEY_CHECKS=1")
    conn.commit()
    conn.close()
    c = database.cfg
    ini = tmp_path / "app.ini"
    ini.write_text(f"[database]\nhost={c.host}\nport={c.port}\nname={c.name}\nuser={c.user}\n"
                   f"password={c.password}\n[backup]\nfolder={tmp_path / 'bk'}\nauto_hours=12\n",
                   encoding="utf-8")
    monkeypatch.setenv("TAPICERIA_CONFIG", str(ini))
    return ini


def test_init_db_desatendido_y_check(cfg_env, monkeypatch, capsys):
    monkeypatch.setenv("TAPICERIA_ADMIN_USER", "jefe")
    monkeypatch.setenv("TAPICERIA_ADMIN_NAME", "Jefa de Taller")
    monkeypatch.setenv("TAPICERIA_ADMIN_PASSWORD", "Clave1234x")
    assert init_db.main() == 0
    assert "Administrador creado" in capsys.readouterr().out
    assert init_db.main() == 0                                   # idempotente
    assert "Ya existe" in capsys.readouterr().out
    from tapiceria.core.config import load_config
    from tapiceria.core.db import UnitOfWork
    from tapiceria.core.db import Database
    db = Database(load_config().db)
    with UnitOfWork(db) as uow:
        u = uow.users.get_by_username("jefe")
        assert u.role == "administrador" and u.password_hash.startswith("$argon2")


def test_init_db_con_contrasena_debil_falla_sin_colgarse(cfg_env, monkeypatch, capsys):
    monkeypatch.setenv("TAPICERIA_ADMIN_USER", "jefe")
    monkeypatch.setenv("TAPICERIA_ADMIN_NAME", "Jefa")
    monkeypatch.setenv("TAPICERIA_ADMIN_PASSWORD", "corta")
    assert init_db.main() == 1
    assert "al menos 8" in capsys.readouterr().out


def test_check_y_backup_desde_la_linea_de_comandos(cfg_env, monkeypatch, tmp_path, capsys):
    monkeypatch.setenv("TAPICERIA_ADMIN_USER", "jefe")
    monkeypatch.setenv("TAPICERIA_ADMIN_NAME", "Jefa")
    monkeypatch.setenv("TAPICERIA_ADMIN_PASSWORD", "Clave1234x")
    init_db.main()
    capsys.readouterr()
    assert cli.main(["check"]) == 0
    out = capsys.readouterr().out
    assert "administrador(es) activo(s)" in out and "Copias automáticas: cada 12 h" in out
    try:
        find_tool(("mariadb-dump", "mysqldump"))
    except AppError:
        pytest.skip("mariadb-dump no disponible")
    assert cli.main(["backup"]) == 0
    assert len(list((tmp_path / "bk").glob("*_auto.sql.gz"))) == 1
    capsys.readouterr()
    assert cli.main(["backup", "--if-due"]) == 0
    assert "No toca copia" in capsys.readouterr().out


def test_init_db_sin_entrada_ni_variables_da_error_claro(cfg_env, monkeypatch, capsys):
    for v in ("TAPICERIA_ADMIN_USER", "TAPICERIA_ADMIN_NAME", "TAPICERIA_ADMIN_PASSWORD"):
        monkeypatch.delenv(v, raising=False)
    monkeypatch.setattr("builtins.input", lambda *_: (_ for _ in ()).throw(EOFError()))
    assert cli.main(["init-db"]) == 1
    assert "TAPICERIA_ADMIN_PASSWORD" in capsys.readouterr().err
