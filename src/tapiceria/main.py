"""Punto de entrada: python -m tapiceria.main"""
from __future__ import annotations

import sys

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QDialog, QMessageBox

from .core import permissions
from .core.branding import APP_NAME
from .core.config import load_config
from .core.db import Database, UnitOfWork
from .core.errors import AppError
from .services.auth import AuthService
from .services.backup import BackupService
from .tools import migrations
from .ui import theme
from .ui.login import ChangePasswordDialog, LoginDialog
from .ui.main_window import MainWindow


def _selftest(app: QApplication) -> int:
    """`--selftest`: genera un PDF, arranca la interfaz sin base de datos y sale (verifica el ejecutable)."""
    import tempfile
    from decimal import Decimal
    from pathlib import Path

    from PySide6.QtCore import QTimer

    from .domain.sales import DocLine, SalesDocument, clean_document
    from .reports.document_pdf import build_document_pdf
    try:                                 # sin consola, un error sin capturar dejaría una ventana esperando
        with tempfile.TemporaryDirectory() as folder:
            doc = clean_document(SalesDocument("presupuesto", 1, [DocLine("Prueba", Decimal(1), Decimal(10))]))
            build_document_pdf(doc, {}, Path(folder) / "prueba.pdf")
    except Exception:                    # noqa: BLE001
        return 1
    from .core.config import DbConfig
    from .core.db import Database
    dlg = LoginDialog(AuthService(lambda: UnitOfWork(Database(DbConfig()))))
    dlg.show()
    QTimer.singleShot(400, app.quit)
    return app.exec()


def _schema_state(db: Database) -> str:
    conn = db.connect()
    try:
        return migrations.state(conn)
    finally:
        conn.close()


def _update_database(db: Database, backups: BackupService, user) -> bool:
    """Ofrece actualizar una base de una versión anterior. True si ya se puede trabajar."""
    title = "Actualizar la base de datos"
    if not permissions.can(user.role, "sistema.migrar"):
        QMessageBox.warning(None, title, migrations.OLD_MESSAGE)
        return False
    answer = QMessageBox.question(
        None, title,
        "Esta versión del programa necesita actualizar la base de datos.\n\n"
        "• Antes se hará una copia de seguridad. Si algo falla, se recuperará el estado actual.\n"
        "• Los demás equipos deben tener la aplicación CERRADA.\n\n"
        "¿Quiere actualizarla ahora?")
    if answer != QMessageBox.StandardButton.Yes:
        return False
    QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
    try:
        migrations.migrate(db, backups, user)
    except AppError as exc:
        error = str(exc)
    else:
        error = ""
    finally:
        QApplication.restoreOverrideCursor()
    if error:
        QMessageBox.critical(None, title, error)
        return False
    QMessageBox.information(None, title, "La base de datos se ha actualizado correctamente.")
    return True


def _show_unexpected(kind, exc, traceback) -> None:
    sys.__excepthook__(kind, exc, traceback)
    text = str(exc) if isinstance(exc, AppError) else f"Ha ocurrido un error inesperado: {exc}"
    QMessageBox.critical(None, APP_NAME, text)


def main() -> int:
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    theme.translate(app)
    theme.apply(app)
    sys.excepthook = _show_unexpected
    if "--selftest" in sys.argv:
        return _selftest(app)
    try:
        cfg = load_config()
        db = Database(cfg.db)
        uow_factory = lambda: UnitOfWork(db)
        backups = BackupService(cfg.db, cfg.backup_folder, cfg.backup_keep, cfg.backup_bin_dir,
                                uow_factory)
        state = _schema_state(db)
        if state == migrations.EMPTY:
            raise AppError(migrations.EMPTY_MESSAGE)
        if state == migrations.NEWER:
            raise AppError(migrations.NEWER_MESSAGE)
        auth = AuthService(uow_factory)
        login = LoginDialog(auth)
        if login.exec() != QDialog.DialogCode.Accepted:
            return 0
    except (AppError, FileNotFoundError) as exc:
        QMessageBox.critical(None, APP_NAME, str(exc))
        return 1

    user = login.user
    if user.must_change_password:
        dlg = ChangePasswordDialog(auth, user, forced=True)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return 0
    if state == migrations.OLD and not _update_database(db, backups, user):
        return 1
    window = MainWindow(auth, user, uow_factory, backups, cfg.backup_auto_hours)
    window.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
