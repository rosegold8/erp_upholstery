"""Punto de entrada: python -m tapiceria.main"""
from __future__ import annotations

import sys

from PySide6.QtWidgets import QApplication, QDialog, QMessageBox

from .core.config import load_config
from .core.db import Database, UnitOfWork
from .core.errors import AppError
from .services.auth import AuthService
from .services.backup import BackupService
from .ui.login import ChangePasswordDialog, LoginDialog
from .ui.main_window import MainWindow


def _selftest(app: QApplication) -> int:
    """`--selftest`: arranca la interfaz sin base de datos y sale (verifica el ejecutable)."""
    from PySide6.QtCore import QTimer
    from .core.db import Database
    from .core.config import DbConfig
    dlg = LoginDialog(AuthService(lambda: UnitOfWork(Database(DbConfig()))))
    dlg.show()
    QTimer.singleShot(400, app.quit)
    return app.exec()


def main() -> int:
    app = QApplication(sys.argv)
    app.setApplicationName("Tapicería ERP")
    if "--selftest" in sys.argv:
        return _selftest(app)
    try:
        cfg = load_config()
        db = Database(cfg.db)
        uow_factory = lambda: UnitOfWork(db)
        auth = AuthService(uow_factory)
        login = LoginDialog(auth)
        if login.exec() != QDialog.DialogCode.Accepted:
            return 0
    except (AppError, FileNotFoundError) as exc:
        QMessageBox.critical(None, "Tapicería ERP", str(exc))
        return 1

    user = login.user
    if user.must_change_password:
        dlg = ChangePasswordDialog(auth, user, forced=True)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return 0
    backups = BackupService(cfg.db, cfg.backup_folder, cfg.backup_keep, cfg.backup_bin_dir,
                            uow_factory)
    window = MainWindow(auth, user, uow_factory, backups, cfg.backup_auto_hours)
    window.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
