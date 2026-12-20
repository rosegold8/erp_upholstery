# Tapicería ERP

ERP de escritorio (Python + PySide6 + MariaDB) para una tapicería. Software libre, sin costes de licencia.

## Instalación (desarrollo)
1. Instalar MariaDB Server (GPL) en el equipo servidor.
2. Editar `db/setup_db.sql` (cambiar `CAMBIAR_PASSWORD`) y ejecutarlo como root:
   `mariadb -u root -p < db/setup_db.sql`
3. Entorno Python (3.11+):
   ```
   python -m venv .venv
   .venv\Scripts\activate
   pip install -r requirements.txt
   ```
4. `copy config\app.example.ini config\app.ini` y poner la contraseña de la BD.
5. Crear tablas y primer administrador: `python -m tapiceria.tools.init_db` (con `PYTHONPATH=src`).
6. Arrancar: `python -m tapiceria.main` (con `PYTHONPATH=src`).

## Pruebas
```
pytest                                   # unitarias (sin BD)
set TAPICERIA_TEST_PASSWORD=...          # + integración contra tapiceria_test (se vacía en cada ejecución)
pytest
```

## Trabajo en equipo
Una rama por módulo (`feature/<modulo>`) y PR hacia `main`. `config/app.ini` no se sube a git.

## Dependencias y licencias
| Paquete | Licencia |
|---|---|
| PySide6-Essentials | LGPL-3.0 |
| PyMySQL | MIT |
| argon2-cffi | MIT |
| ReportLab | BSD |
| openpyxl | MIT |
| pytest | MIT |
| PyInstaller | GPL-2.0 + excepción |
| MariaDB Server | GPL-2.0 |
