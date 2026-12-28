@echo off
cd /d "%~dp0"
py -m pip install --quiet PySide6-Essentials
py demo.py muestrario
