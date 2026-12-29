"""Copias de seguridad: planificador automático y pantalla de gestión/restauración."""
from __future__ import annotations

import time
from pathlib import Path
from typing import Callable

from PySide6.QtCore import QObject, QRunnable, Qt, QThreadPool, QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QKeySequence, QShortcut
from PySide6.QtWidgets import (QAbstractItemView, QDialog, QDialogButtonBox, QFileDialog, QHBoxLayout, QInputDialog,
                               QLabel, QLineEdit, QMessageBox, QProgressDialog, QPushButton, QTableWidget,
                               QTableWidgetItem, QVBoxLayout, QWidget)

from ..core import crypto
from ..core.branding import APP_NAME
from ..core.errors import AppError
from ..core.models import User
from ..services.backup import BackupInfo, BackupService
from .widgets import EmptyTable, Notice, guarded, layout_columns, primary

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


class RecoveryKeyDialog(QDialog):
    """Muestra la clave de recuperación. Con `confirm`, no deja aceptar hasta que la persona
    teclea los dos últimos grupos de la clave que ha guardado."""

    def __init__(self, key: str, confirm: bool, parent=None):
        super().__init__(parent)
        self._key = key
        self.setWindowTitle("Clave de recuperación")
        text = QLabel(
            "Guarde esta clave FUERA de este equipo: en papel, en un gestor de contraseñas o en "
            "una memoria USB.\n\nSin ella, si este equipo se estropea, nadie podrá recuperar sus "
            "copias cifradas. Tampoco el soporte del programa.")
        text.setWordWrap(True)
        shown = QLineEdit(key)
        shown.setReadOnly(True)
        shown.setStyleSheet("font-family: monospace; font-size: 14px;")
        save = QPushButton("&Guardar en un archivo…")
        save.clicked.connect(self.save_file)
        lay = QVBoxLayout(self)
        lay.addWidget(text)
        lay.addWidget(shown)
        lay.addWidget(save, alignment=Qt.AlignmentFlag.AlignLeft)
        self.typed = QLineEdit()
        if confirm:
            ask = QLabel("Para comprobar que la ha guardado, escriba los &dos últimos grupos "
                         "de la clave:")
            ask.setBuddy(self.typed)
            lay.addWidget(ask)
            lay.addWidget(self.typed)
            buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
            buttons.addButton("Activar cifrado", QDialogButtonBox.ButtonRole.AcceptRole)
        else:
            buttons = QDialogButtonBox()
            buttons.addButton("Cerrar", QDialogButtonBox.ButtonRole.RejectRole)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        lay.addWidget(buttons)
        self.setFixedWidth(560)
        self.setMinimumHeight(lay.totalHeightForWidth(560))     # el texto largo no se recorta

    def save_file(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, "Guardar clave de recuperación",
                                              "clave-recuperacion-tapiceria.txt", "Texto (*.txt)")
        if not path:
            return
        try:
            Path(path).write_text(f"Clave de recuperación de las copias de {APP_NAME}\n\n"
                                  f"{self._key}\n\nNo la guarde en la misma carpeta que las copias.\n",
                                  encoding="utf-8")
        except OSError as exc:
            QMessageBox.warning(self, "Clave de recuperación", f"No se puede guardar el archivo:\n{exc}")


class BackupsView(QWidget):
    restored = Signal()

    COLUMNS = ("Fecha", "Tipo", "Tamaño", "Cifrada", "Fichero")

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
        layout_columns(self.table, 4, (2,))

        row = QHBoxLayout()
        for text, slot, key in (
            ("Crear copia ahora (Ctrl+N)", self.create, "Ctrl+N"),
            ("Restaurar la seleccionada…", self.restore_selected, None),
            ("Restaurar desde archivo…", self.restore_from_file, None),
            ("Verificar", self.verify_selected, None),
            ("Cifrado…", self.encryption, None),
            ("Abrir carpeta", self.open_folder, None),
        ):
            b = QPushButton(text)
            b.clicked.connect(slot)
            if key == "Ctrl+N":
                primary(b)
            if key:
                QShortcut(QKeySequence(key), self, activated=slot)
            row.addWidget(b)
        row.addStretch()
        lay = QVBoxLayout(self)
        self.notices = {
            "sin_copia": Notice("Todavía no hay ninguna copia de seguridad. Si este equipo se estropea, perderá todos "
                                "sus datos.", "alert", "Crear la primera copia", self.create),
            "sin_automatica": Notice("Las copias automáticas están apagadas en este equipo. Si es el único o el "
                                     "servidor, escriba «auto_hours = 24» en el apartado [backup] del fichero "
                                     "config\\app.ini y vuelva a abrir el programa."),
            "sin_cifrar": Notice("Las copias se guardan sin cifrar: quien consiga una puede leer sus datos.",
                                 "notice", "Activar cifrado…", self.encryption),
        }
        for n in self.notices.values():
            lay.addWidget(n)
        lay.addWidget(self.info)
        lay.addLayout(row)
        lay.addWidget(self.table)
        self.empty = EmptyTable(self.table, "Aquí saldrán las copias de seguridad de la carpeta.")
        QShortcut(QKeySequence("F5"), self, activated=self.refresh)
        self.refresh()

    # ---------- listado ----------
    @guarded("Copias de seguridad")
    def refresh(self) -> None:
        self._backups = self._svc.list_backups(self._actor)
        care = self._svc.pending_care(self._hours)
        for name, n in self.notices.items():
            n.setVisible(name in care)
        self.table.setRowCount(len(self._backups))
        for i, b in enumerate(self._backups):
            for j, v in enumerate((f"{b.created:%d/%m/%Y %H:%M:%S}", b.kind_label, fmt_size(b.size),
                                   "Sí" if b.encrypted else "No", b.name)):
                self.table.setItem(i, j, QTableWidgetItem(v))
        self.empty.explain()
        last = self._svc.last_backup()
        auto = (f"automáticas cada {self._hours} h" if self._hours > 0
                else "automáticas apagadas en este equipo")
        self.info.setText(
            f"Carpeta: {self._svc.folder}\nÚltima copia: "
            + (f"{last.created:%d/%m/%Y %H:%M} ({last.kind_label.lower()})" if last else "ninguna")
            + f"   ·   Copias {auto}   ·   Se conservan las últimas {self._svc.keep}\n"
            + ("Cifrado: desactivado" if "sin_cifrar" in care else "Cifrado: activado"))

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

    @guarded("Cifrado de las copias")
    def encryption(self) -> None:
        """Activa el cifrado o, si ya lo está, vuelve a mostrar la clave de recuperación."""
        if self._svc.encryption_enabled():
            RecoveryKeyDialog(self._svc.recovery_key(self._actor), False, self).exec()
            return
        key = crypto.new_key()
        dlg = RecoveryKeyDialog(key, True, self)
        while dlg.exec() == QDialog.DialogCode.Accepted:
            try:
                self._svc.enable_encryption(self._actor, key, dlg.typed.text())
            except AppError as exc:
                QMessageBox.warning(self, "Cifrado de las copias", str(exc))
                continue
            QMessageBox.information(
                self, "Cifrado de las copias",
                "Las copias nuevas se guardarán cifradas.\n\nLas que ya existían siguen sin "
                "cifrar: bórrelas de la carpeta cuando ya no las necesite.")
            break
        self.refresh()

    def _ask_key(self, path: Path) -> tuple[bool, str | None]:
        """(seguir, clave). Solo pregunta si la copia está cifrada con una clave desconocida."""
        if not self._svc.needs_key(path):
            return True, None
        text, ok = QInputDialog.getText(
            self, "Clave de recuperación",
            "Esta copia está cifrada con una clave que este equipo no tiene.\n"
            "Escriba su clave de recuperación:")
        return ok, text

    def verify_selected(self) -> None:
        b = self._selected()
        if not b:
            return
        ok, key = self._ask_key(b.path)
        if not ok:
            return
        self._run_async("Verificando copia…", lambda: self._svc.verify_backup(b.path, key) or True,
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
                                              str(self._svc.folder), "Copias (*.sql.gz *.sql.gz.enc)")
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
        ok, key = self._ask_key(path)
        if not ok:
            return

        def done(safety):
            QMessageBox.information(
                self, "Copias de seguridad",
                "Restauración completada.\nEl estado anterior se guardó en:\n" + safety.name +
                "\n\nLa aplicación se cerrará ahora.")
            self.restored.emit()
        self._run_async("Restaurando base de datos…",
                        lambda: self._svc.restore_backup(self._actor, path, key), done)
