"""Copias de seguridad: planificador automático y pantalla de gestión/restauración."""
from __future__ import annotations

import time
from pathlib import Path
from typing import Callable

from PySide6.QtCore import QObject, QRunnable, Qt, QThreadPool, QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QKeySequence, QShortcut
from PySide6.QtWidgets import (QAbstractItemView, QFileDialog, QHBoxLayout, QInputDialog, QLabel,
                               QMessageBox, QProgressDialog, QPushButton, QTableWidget,
                               QTableWidgetItem, QVBoxLayout, QWidget)

from ..core.errors import AppError
from ..core.models import User
from ..services.backup import BackupInfo, BackupService

CHECK_EVERY_MS = 15 * 60 * 1000
RETRY_AFTER_FAILURE_S = 60 * 60


class _Signals(QObject):
    done = Signal(object, str)          # (resultado, mensaje de error)


class _Task(QRunnable):
    """Ejecuta una función en un hilo del pool y avisa del resultado."""

    def __init__(self, fn: Callable):
        super().__init__()
        self._fn, self.signals = fn, _Signals()

    def run(self) -> None:
        try:
            result, error = self._fn(), ""
        except AppError as exc:
            result, error = None, str(exc)
        except Exception as exc:        # nunca dejar un hilo sin avisar
            result, error = None, f"Error inesperado: {exc}"
        self.signals.done.emit(result, error)


class BackupScheduler(QObject):
    """Copia automática: al arrancar (con retraso), cada 15 min si toca y al cerrar.
    El trabajo pesado corre en un hilo para no congelar la aplicación."""

    message = Signal(str)

    def __init__(self, service: BackupService, interval_hours: int, parent=None):
        super().__init__(parent)
        self._svc, self._hours = service, interval_hours
        self._running = False
        self._last_failure = 0.0
        self._timer = QTimer(self)
        self._timer.timeout.connect(self.check)

    @property
    def enabled(self) -> bool:
        return self._hours > 0

    def start(self) -> None:
        if self.enabled:
            QTimer.singleShot(5000, self.check)
            self._timer.start(CHECK_EVERY_MS)

    def check(self) -> None:
        if not self.enabled or self._running:
            return
        if time.time() - self._last_failure < RETRY_AFTER_FAILURE_S:
            return
        self._running = True
        task = _Task(lambda: self._svc.run_if_due(self._hours))
        task.signals.done.connect(self._finished)
        self._task = task               # evita que se destruya antes de terminar
        QThreadPool.globalInstance().start(task)

    def _finished(self, info, error: str) -> None:
        self._running = False
        if error:
            self._last_failure = time.time()
            self.message.emit(f"Copia automática fallida: {error.splitlines()[0]}")
        elif info:
            self.message.emit(f"Copia automática realizada: {info.name}")

    def on_exit(self) -> None:
        """Al cerrar: espera a que termine la que esté en curso y copia si toca."""
        if not self.enabled:
            return
        QThreadPool.globalInstance().waitForDone(120_000)
        try:
            self._svc.run_if_due(self._hours)
        except AppError:
            pass                        # cerrar nunca debe fallar por una copia


def fmt_size(n: int) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}".replace(".", ",")
        n /= 1024
    return str(n)


class BackupsView(QWidget):
    restored = Signal()

    COLUMNS = ("Fecha", "Tipo", "Tamaño", "Fichero")

    def __init__(self, service: BackupService, actor: User, auto_hours: int, parent=None):
        super().__init__(parent)
        self._svc, self._actor, self._hours = service, actor, auto_hours
        self._backups: list[BackupInfo] = []
        self._busy: QProgressDialog | None = None

        self.info = QLabel()
        self.info.setWordWrap(True)
        self.table = QTableWidget(0, len(self.COLUMNS))
        self.table.setHorizontalHeaderLabels(self.COLUMNS)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.horizontalHeader().setStretchLastSection(True)

        row = QHBoxLayout()
        for text, slot, key in (
            ("Crear copia ahora (Ctrl+N)", self.create, "Ctrl+N"),
            ("Restaurar la seleccionada…", self.restore_selected, None),
            ("Restaurar desde archivo…", self.restore_from_file, None),
            ("Verificar", self.verify_selected, None),
            ("Abrir carpeta", self.open_folder, None),
        ):
            b = QPushButton(text)
            b.clicked.connect(slot)
            if key:
                QShortcut(QKeySequence(key), self, activated=slot)
            row.addWidget(b)
        row.addStretch()
        lay = QVBoxLayout(self)
        lay.addWidget(self.info)
        lay.addLayout(row)
        lay.addWidget(self.table)
        QShortcut(QKeySequence("F5"), self, activated=self.refresh)
        self.refresh()

    # ---------- listado ----------
    def refresh(self) -> None:
        try:
            self._backups = self._svc.list_backups(self._actor)
        except AppError as exc:
            QMessageBox.warning(self, "Copias de seguridad", str(exc))
            return
        self.table.setRowCount(len(self._backups))
        for i, b in enumerate(self._backups):
            for j, v in enumerate((f"{b.created:%d/%m/%Y %H:%M:%S}", b.kind_label, fmt_size(b.size),
                                   b.name)):
                self.table.setItem(i, j, QTableWidgetItem(v))
        last = self._svc.last_backup()
        auto = (f"automática cada {self._hours} h" if self._hours > 0
                else "automática desactivada en este equipo")
        self.info.setText(
            f"Carpeta: {self._svc.folder}\nÚltima copia: "
            + (f"{last.created:%d/%m/%Y %H:%M} ({last.kind_label.lower()})" if last else "ninguna")
            + f"   ·   Copias {auto}   ·   Se conservan las últimas {self._svc.keep}")

    # ---------- tareas largas ----------
    def _run_async(self, text: str, fn: Callable, on_done: Callable) -> None:
        dlg = QProgressDialog(text, "", 0, 0, self)
        dlg.setWindowTitle("Copias de seguridad")
        dlg.setCancelButton(None)
        dlg.setWindowModality(Qt.WindowModality.WindowModal)
        dlg.setMinimumDuration(0)
        dlg.show()
        task = _Task(fn)

        def finished(result, error):
            dlg.close()
            if error:
                QMessageBox.warning(self, "Copias de seguridad", error)
            else:
                on_done(result)
            self.refresh()
        task.signals.done.connect(finished)
        self._task = task
        QThreadPool.globalInstance().start(task)

    # ---------- acciones ----------
    def create(self) -> None:
        self._run_async("Creando copia de seguridad…", lambda: self._svc.create_backup(self._actor),
                        lambda info: QMessageBox.information(
                            self, "Copias de seguridad",
                            f"Copia creada: {info.name} ({fmt_size(info.size)})."))

    def _selected(self) -> BackupInfo | None:
        r = self.table.currentRow()
        if r < 0:
            QMessageBox.information(self, "Copias de seguridad", "Seleccione una copia de la lista.")
            return None
        return self._backups[r]

    def verify_selected(self) -> None:
        b = self._selected()
        if not b:
            return
        self._run_async("Verificando copia…", lambda: self._svc.verify_backup(b.path) or True,
                        lambda _r: QMessageBox.information(self, "Copias de seguridad",
                                                           "La copia está completa y es válida."))

    def open_folder(self) -> None:
        self._svc.folder.mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(self._svc.folder)))

    def restore_selected(self) -> None:
        b = self._selected()
        if b:
            self._restore(b.path)

    def restore_from_file(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Elegir copia de seguridad",
                                              str(self._svc.folder), "Copias (*.sql.gz)")
        if path:
            self._restore(Path(path))

    def _restore(self, path: Path) -> None:
        warning = (f"Se va a RESTAURAR la base de datos desde:\n{path.name}\n\n"
                   "• Se perderán todos los datos introducidos después de esa copia.\n"
                   "• Todos los demás usuarios deben tener la aplicación CERRADA.\n"
                   "• Antes se guardará una copia del estado actual por si hay que deshacerlo.\n"
                   "• Al terminar, la aplicación se cerrará y deberá iniciar sesión de nuevo.\n\n"
                   "Escriba RESTAURAR para confirmar:")
        text, ok = QInputDialog.getText(self, "Restaurar copia de seguridad", warning)
        if not ok:
            return
        if text.strip() != "RESTAURAR":
            QMessageBox.information(self, "Copias de seguridad", "Confirmación incorrecta: no se ha restaurado nada.")
            return

        def done(safety):
            QMessageBox.information(
                self, "Copias de seguridad",
                "Restauración completada.\nEl estado anterior se guardó en:\n" + safety.name +
                "\n\nLa aplicación se cerrará ahora.")
            self.restored.emit()
        self._run_async("Restaurando base de datos…",
                        lambda: self._svc.restore_backup(self._actor, path), done)
