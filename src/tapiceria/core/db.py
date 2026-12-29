"""Conexión a MariaDB y Unit of Work (una transacción atómica por caso de uso)."""
from __future__ import annotations

from contextlib import suppress
from functools import partial

import pymysql
from pymysql.cursors import DictCursor

from ..repositories.attachments import AttachmentsRepository
from ..repositories.audit import AuditRepository
from ..repositories.backups import BackupsRepository
from ..repositories.bank import BankRepository
from ..repositories.billing import BillingRepository
from ..repositories.company import CompanyRepository
from ..repositories.estimates import EstimatesRepository
from ..repositories.expenses import ExpensesRepository
from ..repositories.furniture import FurnitureRepository
from ..repositories.ledger import LedgerRepository
from ..repositories.parties import PartiesRepository
from ..repositories.payments import PaymentsRepository
from ..repositories.products import CategoriesRepository, ProductsRepository
from ..repositories.purchases import PurchasesRepository
from ..repositories.rolls import RollsRepository
from ..repositories.sales import SalesRepository, SeriesRepository
from ..repositories.stock import SettingsRepository, StockRepository
from ..repositories.users import UsersRepository
from ..repositories.work_orders import WorkOrdersRepository
from .config import DbConfig
from .errors import AppError, ConflictError

_REPOSITORIES = {
    "users": UsersRepository,
    "customers": partial(PartiesRepository, table="customers"),
    "suppliers": partial(PartiesRepository, table="suppliers"),
    "products": ProductsRepository, "categories": CategoriesRepository, "stock": StockRepository,
    "rolls": RollsRepository, "furniture": FurnitureRepository, "work": WorkOrdersRepository,
    "settings": SettingsRepository, "company": CompanyRepository, "sales": SalesRepository,
    "estimates": EstimatesRepository, "series": SeriesRepository, "purchases": PurchasesRepository,
    "expenses": ExpensesRepository, "attachments": AttachmentsRepository, "bank": BankRepository,
    "ledger": LedgerRepository, "payments": PaymentsRepository, "billing": BillingRepository,
    "backups": BackupsRepository, "audit": AuditRepository,
}


_BUSY = (1205, 1213)               # espera agotada o interbloqueo entre dos equipos
_DUPLICATE = 1062


def _translated(exc: pymysql.Error) -> AppError:
    """Un error de MariaDB en palabras que la persona entiende. La transacción ya se ha deshecho."""
    code = exc.args[0] if exc.args else None
    if code in _BUSY:
        return ConflictError("Otra persona estaba guardando lo mismo. No se ha cambiado nada: inténtelo de nuevo.")
    if code == _DUPLICATE:
        return ConflictError("Ya existe un registro con esos datos. Actualice la lista y revíselo.")
    return AppError(f"La base de datos ha rechazado la operación y no se ha guardado nada. ({exc.args[-1]})")


class Database:
    def __init__(self, cfg: DbConfig):
        self.cfg = cfg

    def connect(self) -> pymysql.connections.Connection:
        try:
            conn = pymysql.connect(
                host=self.cfg.host,
                port=self.cfg.port,
                user=self.cfg.user,
                password=self.cfg.password,
                database=self.cfg.name,
                charset="utf8mb4",
                cursorclass=DictCursor,
                autocommit=False,
                connect_timeout=5,
                # READ COMMITTED: evita errores de «snapshot» (1020) al bloquear filas que otra
                # transacción ha confirmado después de nuestra primera lectura.
                init_command="SET SESSION TRANSACTION ISOLATION LEVEL READ COMMITTED",
            )
            with conn.cursor() as cur:             # no dejar la ventana congelada casi un minuto
                cur.execute("SET SESSION innodb_lock_wait_timeout=10")
            return conn
        except pymysql.err.OperationalError as exc:
            raise AppError(
                "No se puede conectar con la base de datos. Compruebe que el servidor "
                f"MariaDB está activo y la configuración es correcta. ({exc.args[-1]})"
            ) from exc


class UnitOfWork:
    """Uso: `with UnitOfWork(db) as uow: uow.users...`
    Confirma (commit) al salir sin error y deshace (rollback) si hay excepción."""

    def __init__(self, database: Database):
        self._database = database
        self.conn = None

    def __enter__(self) -> "UnitOfWork":
        self.conn = self._database.connect()
        for name, repository in _REPOSITORIES.items():
            setattr(self, name, repository(self.conn))
        return self

    def __exit__(self, exc_type, exc, tb) -> bool:
        try:
            if exc is None:
                self.conn.commit()
            else:
                with suppress(pymysql.Error):      # que un corte de red no oculte el error original
                    self.conn.rollback()
        except pymysql.Error as failed:
            raise _translated(failed) from failed
        finally:
            with suppress(pymysql.Error):
                self.conn.close()
        if isinstance(exc, pymysql.Error):
            raise _translated(exc) from exc
        return False
