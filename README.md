# Tapicerías Perales

ERP de escritorio para una tapicería (hasta 10 usuarios en red local). Python + PySide6 + MariaDB.
Todo software libre, sin licencias de pago ni servicios de terceros.

**Módulos**: autenticación y roles · clientes y proveedores · catálogo · inventario · ventas y facturación
(numeración sin huecos, adelantos, rectificativas parciales y registro encadenado) · compras · gastos y facturas recibidas con adjuntos · contabilidad básica · informes PDF/Excel · copias de seguridad cifradas ·
datos de la empresa.

## Documentación
- [Instalación y puesta en marcha](docs/INSTALACION.md) — servidor, puestos, copias, actualización, atajos
- [Arquitectura](docs/ARQUITECTURA.md) — capas, estructura de carpetas, esquema de datos, reglas
- [Dependencias y licencias](docs/LICENCIAS.md)
- [Requisitos](docs/proyecto/REQUISITOS.md) y [estado del proyecto](docs/proyecto/ESTADO.md) — plan hacia la versión 2.0
- [Reglas de trabajo](CLAUDE.md)

## Empezar rápido (desarrollo)
```powershell
python -m venv .venv ; .\.venv\Scripts\activate
pip install -r requirements.txt
copy config\app.example.ini config\app.ini          # y editar la contraseña
# crear la BD (como root, en cmd):  mariadb -u root -p < db\setup_db.sql
$env:PYTHONPATH = "src"
python -m tapiceria.tools.init_db                    # tablas + primer administrador
python -m tapiceria.main                             # arrancar la aplicación
pytest                                               # pruebas unitarias
```

## Claude Code con ponytail (opcional)
El repositorio activa [ponytail](https://github.com/DietrichGebert/ponytail), un complemento de Claude Code que pide el mínimo
código necesario. Necesita Node.js. Se instala una vez en cada copia del repositorio, desde su carpeta:
```powershell
claude plugin marketplace add "DietrichGebert/ponytail#v5.4.0" --scope project
claude plugin install ponytail@ponytail --scope project
```
Para no usarlo en su equipo: `claude plugin disable ponytail@ponytail --scope local`.

## Generar el ejecutable y el instalador de Windows
```powershell
.\packaging\build.ps1             # → dist\TapiceriaERP\ y dist\TapiceriaERP-<versión>-win64.zip
.\packaging\build_installer.ps1   # → dist\TapiceriaERP-Setup-<versión>.exe (necesita NSIS, software libre)
```

## Trabajo en equipo
`main` siempre estable. Una rama corta por tarea (`feature/<tema>`) y Pull Request hacia `main` con las pruebas en verde.
`config/app.ini` no se sube a git (contiene la contraseña de la BD).
