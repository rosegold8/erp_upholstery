"""NUC-01 a NUC-03: actualización real de una base de la versión 1.0.0 con datos."""
import re
import shutil

import pytest

from tapiceria.core import permissions
from tapiceria.core.db import UnitOfWork
from tapiceria.core.errors import AppError, ConflictError, PermissionDenied
from tapiceria.core.models import User
from tapiceria.core.security import hash_password
from tapiceria.services.auth import AuthService
from tapiceria.services.backup import BackupService, find_tool
from tapiceria.tools import migrations as mg

from .conftest import ROOT, empty_database, rebuild

pytestmark = pytest.mark.integration
ADMIN = User(1, "admin", "Admin", permissions.ADMIN)
FOLDER = ROOT / "db" / "migrations"

# Datos de ejemplo con las columnas que existían en la 1.0.0
DATA_1_0_0 = [
    "INSERT INTO customers (code, name, tax_id) VALUES ('C-0001','Ñandú & Hijos','12345678Z')",
    "INSERT INTO suppliers (code, name) VALUES ('P-0001','Telas SA')",
    "INSERT INTO products (reference, name, unit, sale_price, cost_price, stock)"
    " VALUES ('T-1','Tela','m',22.55,9.99,12.345)",
    "INSERT INTO number_series VALUES ('F',2026,1)",
    "INSERT INTO sales_documents (doc_type,status,series,year,number,full_number,customer_id,issue_date,"
    "subtotal,vat_total,total,created_by) VALUES ('factura','emitido','F',2026,1,'F-2026-0001',1,"
    "'2026-05-01',100.10,21.02,121.12,1)",
    "INSERT INTO sales_document_lines (document_id,line_no,product_id,description,quantity,unit_price,"
    "vat_rate,line_subtotal,line_vat) VALUES (1,1,1,'Silla',1,100.10,21,100.10,21.02)",
    "INSERT INTO payments (direction,customer_id,sales_document_id,amount,method,paid_on,user_id)"
    " VALUES ('cobro',1,1,50.05,'efectivo','2026-05-02',1)",
    "INSERT INTO audit_log (user_id, action, detail) VALUES (1,'factura','F-2026-0001')",
    "UPDATE settings SET v='Tapicería Vieja' WHERE k='company_name'",
]


def snapshot(database) -> dict:
    """Contenido de todas las tablas de la 1.0.0, solo con sus columnas originales."""
    out, conn = {}, database.connect()
    with conn.cursor() as cur:
        for table, cols in TABLES.items():
            cur.execute(f"SELECT {', '.join(cols)} FROM {table} ORDER BY 1, 2")
            out[table] = cur.fetchall()
    conn.close()
    return out


TABLES: dict[str, list[str]] = {}


@pytest.fixture
def old(database, tmp_path):
    try:
        find_tool(("mariadb-dump", "mysqldump"))
        find_tool(("mariadb", "mysql"))
    except AppError:
        pytest.skip("herramientas de MariaDB no disponibles")
    empty_database(database)
    conn = database.connect()
    mg.run_script(conn, FOLDER / "0001_esquema_1_0_0.sql")
    with conn.cursor() as cur:
        cur.execute("INSERT INTO users (id,username,full_name,password_hash,role)"
                    " VALUES (1,'admin','Admin',%s,'administrador')", (hash_password("Clave1234x"),))
        for sql in DATA_1_0_0:
            cur.execute(sql)
        cur.execute("SELECT table_name AS t, column_name AS c FROM information_schema.columns"
                    " WHERE table_schema=DATABASE() ORDER BY table_name, ordinal_position")
        TABLES.clear()
        for r in cur.fetchall():
            TABLES.setdefault(r["t"], []).append(r["c"])
    conn.commit()
    conn.close()
    database.backups = BackupService(database.cfg, tmp_path / "bk", uow_factory=lambda: UnitOfWork(database))
    yield database
    rebuild(database)


def state(database, folder=FOLDER):
    conn = database.connect()
    try:
        return mg.state(conn, folder)
    finally:
        conn.close()


def execute(database, sql):
    conn = database.connect()
    with conn.cursor() as cur:
        cur.execute(sql)
    conn.commit()
    conn.close()


def without(data: dict, *tables) -> dict:
    return {t: rows for t, rows in data.items() if t not in tables}


def test_actualiza_una_1_0_0_sin_perder_filas_ni_importes(old):
    assert state(old) == mg.OLD
    before = snapshot(old)
    assert [m.number for m in mg.migrate(old, old.backups, ADMIN, FOLDER)] == [2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12]
    after = snapshot(old)
    logs = ("backups_log", "audit_log", "settings")          # la copia previa se anota en ellos
    assert without(after, *logs) == without(before, *logs)
    for t in logs:
        assert all(row in after[t] for row in before[t])
    assert state(old) == mg.CURRENT
    assert len(old.backups.list_backups()) == 1              # se hizo la copia previa


def test_repetirla_no_cambia_nada(old):
    mg.migrate(old, old.backups, ADMIN, FOLDER)
    before = snapshot(old)
    assert mg.migrate(old, old.backups, ADMIN, FOLDER) == []
    assert snapshot(old) == before and len(old.backups.list_backups()) == 1


def test_se_puede_iniciar_sesion_antes_de_actualizar(old):
    user = AuthService(lambda: UnitOfWork(old)).login("admin", "Clave1234x")
    assert user.role == permissions.ADMIN and state(old) == mg.OLD


def test_si_falla_vuelve_al_estado_anterior(old, tmp_path):
    folder = tmp_path / "migrations"
    shutil.copytree(FOLDER, folder)
    (folder / "0013_rota.sql").write_text("DROP TABLE payments;\nESTO NO ES SQL;\n", encoding="utf-8")
    before = snapshot(old)
    with pytest.raises(AppError, match="(?s)recuperado el estado anterior.*0013"):
        mg.migrate(old, old.backups, ADMIN, folder)
    assert without(snapshot(old), "backups_log", "audit_log") == without(before, "backups_log", "audit_log")
    assert state(old) == mg.OLD                              # tampoco queda aplicada la 0002


def test_sin_copia_previa_no_se_toca_la_base(old, monkeypatch):
    monkeypatch.setattr(old.backups, "_dump_cmd", lambda cnf: ["/no/existe/mariadb-dump"])
    with pytest.raises(AppError, match="copia de seguridad ha fallado"):
        mg.migrate(old, old.backups, ADMIN, FOLDER)
    assert state(old) == mg.OLD


def test_solo_administrador_y_una_a_la_vez(old):
    with pytest.raises(PermissionDenied):
        mg.migrate(old, old.backups, User(2, "v", "V", permissions.VENDEDOR), FOLDER)
    other = old.connect()
    with other.cursor() as cur:
        cur.execute("SELECT GET_LOCK(%s, 0)", (mg._LOCK,))
    with pytest.raises(ConflictError, match="Otro equipo"):
        mg.migrate(old, old.backups, ADMIN, FOLDER)
    other.close()


def test_base_posterior_al_programa_o_vacia(old):
    mg.migrate(old, old.backups, ADMIN, FOLDER)
    execute(old, "INSERT INTO schema_version (number, name) VALUES (9999, 'futura')")
    assert state(old) == mg.NEWER
    with pytest.raises(ConflictError, match="más nueva"):
        mg.migrate(old, old.backups, ADMIN, FOLDER)
    empty_database(old)
    assert state(old) == mg.EMPTY
    with pytest.raises(ConflictError, match="init-db"):
        mg.migrate(old, old.backups, ADMIN, FOLDER)


def test_schema_sql_equivale_a_todas_las_migraciones(old):
    def structure():
        conn = old.connect()
        out = {}
        with conn.cursor() as cur:
            cur.execute("SHOW FULL TABLES")
            for r in cur.fetchall():
                name = next(v for k, v in r.items() if k.startswith("Tables_in"))
                cur.execute(f"SHOW CREATE TABLE `{name}`")
                row = cur.fetchone()
                sql = row.get("Create Table") or row.get("Create View")
                out[name] = re.sub(r" AUTO_INCREMENT=\d+", "", sql)
            cur.execute("SELECT k FROM settings ORDER BY k")
            out["*settings"] = [r["k"] for r in cur.fetchall()]
            cur.execute("SELECT number, name FROM schema_version ORDER BY number")
            out["*versiones"] = cur.fetchall()
        conn.close()
        return out
    mg.migrate(old, old.backups, ADMIN, FOLDER)
    migrated = structure()
    rebuild(old)
    assert structure() == migrated


def test_linea_de_comandos_check_y_migrate(old, monkeypatch, tmp_path, capsys):
    from tapiceria import cli
    from tapiceria.core.config import AppConfig
    cfg = AppConfig(old.cfg, tmp_path / "bk")
    monkeypatch.setattr(cli, "load_config", lambda: cfg)
    assert cli.main(["check"]) == 1 and "migrate" in capsys.readouterr().out
    assert cli.main(["migrate"]) == 0 and "0002" in capsys.readouterr().out
    assert cli.main(["migrate"]) == 0 and "ya estaba" in capsys.readouterr().out
    assert cli.main(["check"]) == 0


def test_facturas_de_la_1_0_0_quedan_reconstruidas_y_se_pueden_rectificar(old):
    from datetime import date
    from decimal import Decimal as D
    from tapiceria.services.billing import BillingService
    from tapiceria.services.sales import SalesService
    from tests.fakes import fill_company
    execute(old, "UPDATE customers SET address='Calle Vieja 9', postal_code='07003', city='Inca'")
    mg.migrate(old, old.backups, ADMIN, FOLDER)
    factory = lambda: UnitOfWork(old)
    svc = SalesService(factory, today=lambda: date(2026, 6, 1))
    doc, _ = svc.for_pdf(ADMIN, 1)
    assert (doc.recipient.address, doc.fiscal_type, doc.issuer) == ("Calle Vieja 9", "F1", None)
    with factory() as uow, uow.conn.cursor() as cur:
        cur.execute("SELECT DISTINCT reconstructed AS r FROM invoice_parties")
        assert [r["r"] for r in cur.fetchall()] == [1]
    execute(old, "UPDATE customers SET address='Calle Nueva 1'")
    assert svc.get(ADMIN, 1).recipient.address == "Calle Vieja 9"
    fill_company(factory)
    rect = svc.get(ADMIN, svc.rectify(ADMIN, 1, "Error"))
    assert rect.total == D("121.12") and rect.recipient.address == "Calle Nueva 1"
    assert BillingService(factory).verify(ADMIN) == (1, [])      # la cadena empieza en esta versión
