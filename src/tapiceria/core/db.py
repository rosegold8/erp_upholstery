"""Conexión a MariaDB y Unit of Work (una transacción atómica por caso de uso)."""
from __future__ import annotations

import pymysql
from pymysql.cursors import DictCursor

from .config import DbConfig
from .errors import AppError


class Database:
    def __init__(self, cfg: DbConfig):
        self.cfg = cfg

    def connect(self) -> pymysql.connections.Connection:
        try:
            return pymysql.connect(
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
        # Importación diferida para evitar ciclos entre capas.
        from ..repositories.attachments import AttachmentsRepository
        from ..repositories.audit import AuditRepository
        from ..repositories.billing import BillingRepository
        from ..repositories.backups import BackupsRepository
        from ..repositories.company import CompanyRepository
        from ..repositories.estimates import EstimatesRepository
        from ..repositories.expenses import ExpensesRepository
        from ..repositories.furniture import FurnitureRepository
        from ..repositories.parties import PartiesRepository
        from ..repositories.payments import PaymentsRepository
        from ..repositories.products import CategoriesRepository, ProductsRepository
        from ..repositories.purchases import PurchasesRepository
        from ..repositories.rolls import RollsRepository
        from ..repositories.sales import SalesRepository, SeriesRepository
        from ..repositories.stock import SettingsRepository, StockRepository
        from ..repositories.bank import BankRepository
        from ..repositories.ledger import LedgerRepository
        from ..repositories.users import UsersRepository
        from ..repositories.work_orders import WorkOrdersRepository

        self.conn = self._database.connect()
        self.users = UsersRepository(self.conn)
        self.customers = PartiesRepository(self.conn, "customers")
        self.suppliers = PartiesRepository(self.conn, "suppliers")
        self.products = ProductsRepository(self.conn)
        self.categories = CategoriesRepository(self.conn)
        self.stock = StockRepository(self.conn)
        self.rolls = RollsRepository(self.conn)
        self.furniture = FurnitureRepository(self.conn)
        self.work = WorkOrdersRepository(self.conn)
        self.settings = SettingsRepository(self.conn)
        self.company = CompanyRepository(self.conn)
        self.sales = SalesRepository(self.conn)
        self.estimates = EstimatesRepository(self.conn)
        self.series = SeriesRepository(self.conn)
        self.purchases = PurchasesRepository(self.conn)
        self.expenses = ExpensesRepository(self.conn)
        self.attachments = AttachmentsRepository(self.conn)
        self.bank = BankRepository(self.conn)
        self.ledger = LedgerRepository(self.conn)
        self.payments = PaymentsRepository(self.conn)
        self.billing = BillingRepository(self.conn)
        self.backups = BackupsRepository(self.conn)
        self.audit = AuditRepository(self.conn)
        return self

    def __exit__(self, exc_type, exc, tb) -> bool:
        try:
            if exc_type is None:
                self.conn.commit()
            else:
                self.conn.rollback()
        finally:
            self.conn.close()
        return False
