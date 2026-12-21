"""Lanzador de la aplicación de escritorio (PyInstaller necesita un script sin imports relativos)."""
import sys

from tapiceria.main import main

sys.exit(main())
