# -*- mode: python ; coding: utf-8 -*-
# PyInstaller: genera dist/TapiceriaERP/ con dos ejecutables:
#   TapiceriaERP.exe        aplicación de escritorio (sin consola)
#   TapiceriaERP-Admin.exe  administración por consola (init-db, check, backup)
# Modo carpeta (--onedir): las bibliotecas Qt (LGPL) quedan como ficheros sustituibles.
from pathlib import Path

ROOT = Path(SPECPATH).parent
SRC = ROOT / "src"
ICON = ROOT / "packaging" / "tapiceria.ico"
icon = str(ICON) if ICON.exists() else None

# Módulos que no usamos y que PyInstaller arrastraría (reducen el tamaño del paquete)
COMMON_EXCLUDES = ["tkinter", "pytest", "_pytest", "IPython", "matplotlib", "numpy"]
QT_EXCLUDES = ["PySide6.QtWebEngineCore", "PySide6.QtWebEngineWidgets", "PySide6.QtQml",
               "PySide6.QtQuick", "PySide6.Qt3DCore", "PySide6.QtMultimedia", "PySide6.QtCharts"]

# Fuentes de los PDF y de la interfaz, con sus licencias, e imágenes, en la misma ruta relativa que usa el código
UI = SRC / "tapiceria" / "ui"
FILES = [(str(SRC / "tapiceria" / "reports" / "fonts"), "tapiceria/reports/fonts"),
         (str(UI / "fonts"), "tapiceria/ui/fonts"), (str(UI / "*.png"), "tapiceria/ui")]

gui = Analysis([str(ROOT / "packaging" / "run_gui.py")], pathex=[str(SRC)], datas=FILES,
               hiddenimports=["pymysql", "argon2", "cryptography", "openpyxl"], excludes=COMMON_EXCLUDES + QT_EXCLUDES)
cli = Analysis([str(ROOT / "packaging" / "run_admin.py")], pathex=[str(SRC)],
               hiddenimports=["pymysql", "argon2", "cryptography"],
               excludes=COMMON_EXCLUDES + ["PySide6", "shiboken6", "reportlab", "openpyxl", "PIL"])

pyz_gui, pyz_cli = PYZ(gui.pure), PYZ(cli.pure)

exe_gui = EXE(pyz_gui, gui.scripts, [], exclude_binaries=True, name="TapiceriaERP",
              console=False, icon=icon, upx=False)
exe_cli = EXE(pyz_cli, cli.scripts, [], exclude_binaries=True, name="TapiceriaERP-Admin",
              console=True, icon=icon, upx=False)

coll = COLLECT(exe_gui, gui.binaries, gui.datas, exe_cli, cli.binaries, cli.datas,
               strip=False, upx=False, name="TapiceriaERP")
