# Dependencias y licencias

Todo el software usado es libre o de código abierto; **no hay licencias de pago, suscripciones ni servicios de
terceros**. Datos extraídos de los metadatos de los paquetes instalados (versiones del momento de la compilación;
`python packaging/collect_licenses.py --markdown` regenera la tabla).

## Incluidas en el ejecutable (dependencias de ejecución)
| Paquete | Versión | Uso | Licencia |
|---|---|---|---|
| PySide6-Essentials (Qt para Python) | 6.12.1 | Interfaz gráfica | LGPL-3.0 (también GPL-2.0/3.0) |
| shiboken6 | 6.12.1 | Enlaces de PySide6 | LGPL-3.0 (también GPL-2.0/3.0) |
| PyMySQL | 1.2.4 | Conexión a MariaDB | MIT |
| argon2-cffi | 25.1.0 | Cifrado (hash) de contraseñas | MIT |
| argon2-cffi-bindings | 26.2.0 | Soporte de argon2-cffi | MIT |
| cryptography | 51.0.1 | Cifrado de las copias de seguridad | Apache-2.0 o BSD-3-Clause |
| cffi | 2.1.1 | Soporte de argon2 y cryptography | MIT-0 |
| pycparser | 3.12 | Soporte de cffi | BSD-3-Clause |
| ReportLab | 5.1.3 | Informes y documentos PDF | BSD |
| Pillow | 13.0.0 | Imágenes (requerido por ReportLab) | MIT-CMU (HPND) |
| charset-normalizer | 3.5.3 | Requerido por ReportLab | MIT |
| openpyxl | 3.1.5 | Informes Excel | MIT |
| et_xmlfile | 2.0.0 | Requerido por openpyxl | MIT |
| Chivo Mono (fuente) | peso 850 | Títulos de presupuestos, pedidos y facturas | OFL-1.1 |
| IBM Plex Mono (fuente) | Regular y Bold | Texto de presupuestos, pedidos y facturas | OFL-1.1 |
| Figtree (fuente) | Regular, SemiBold y Bold | Texto del programa | OFL-1.1 |
| Outfit (fuente) | SemiBold | Títulos del programa | OFL-1.1 |
| Python (intérprete incluido) | 3.14 | Lenguaje | PSF-2.0 |

## Solo para desarrollar y generar el ejecutable (no se distribuyen)
| Paquete | Versión | Uso | Licencia |
|---|---|---|---|
| PyInstaller | 6.22.3 | Generar el ejecutable | GPL-2.0-o-posterior **con excepción de bootloader**: los programas generados pueden distribuirse con cualquier licencia |
| pyinstaller-hooks-contrib | 2026.11 | Ganchos de PyInstaller | Apache-2.0 / GPL-2.0 |
| altgraph · pefile · setuptools | 0.17.5 · 2024.8.26 · 84.2.1 | Soporte de PyInstaller | MIT |
| pywin32-ctypes | 0.2.3 | Soporte de PyInstaller (Windows) | BSD-3-Clause |
| NSIS | 3.13 | Generar el instalador de Windows | zlib/libpng (compresión LZMA bajo CPL-1.0 y bzip2 bajo su licencia BSD); permite usarlo y distribuir los instaladores generados sin condiciones, también en un negocio |
| pytest | 9.2.0 | Pruebas | MIT |
| pypdf | 6 | Leer los PDF en las pruebas | BSD-3-Clause |
| pluggy · iniconfig | 1.7.0 · 2.3.1 | Soporte de pytest | MIT |
| packaging | 26.4 | Utilidades | Apache-2.0 o BSD-2-Clause |
| colorama | 0.4.6 | Soporte de pytest | BSD-3-Clause |
| Pygments | 2.21.0 | Soporte de pytest | BSD-2-Clause |

## Se instala aparte
| Software | Uso | Licencia |
|---|---|---|
| MariaDB Server (incluye `mariadb`, `mariadb-dump`) | Base de datos y copias de seguridad | GPL-2.0 |

## Notas de cumplimiento
- **LGPL (Qt/PySide6)**: el ejecutable se genera en *modo carpeta*: las bibliotecas Qt están como ficheros
  independientes dentro de `_internal\` y pueden sustituirse por otra versión compatible. El código fuente de
  PySide6/Qt está disponible en el sitio del proyecto (code.qt.io). Este programa no modifica Qt.
- **GPL (MariaDB, PyInstaller)**: MariaDB se usa como programa independiente a través de la red y de la línea de
  comandos (no se enlaza con el código). PyInstaller solo se usa para compilar; su excepción de bootloader permite
  distribuir el resultado sin condiciones GPL.
- **OFL (fuentes)**: están en `src/tapiceria/reports/fonts` y `src/tapiceria/ui/fonts` con su licencia. Se pueden distribuir con el programa e
  incrustar en los PDF. `ChivoMono-ExtraBold.ttf` se obtuvo de la fuente variable de Google Fonts fijando el peso en 850,
  y las de Figtree y Outfit, igual, en 400, 600 y 700.
- Los textos completos de las licencias de las dependencias incluidas se copian en `licenses\` dentro del paquete,
  junto con `THIRD_PARTY_NOTICES.txt`.
