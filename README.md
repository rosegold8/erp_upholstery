<div align="center">

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/img/logo-dark.svg">
  <source media="(prefers-color-scheme: light)" srcset="docs/img/logo-light.svg">
  <img src="docs/img/logo-light.svg" width="380" alt="Tapicerías Perales — ERP Artesanal">
</picture>

<p>
  <strong>Un ERP de escritorio hecho a medida para un taller de tapicería real.</strong><br />
  <em>Sin cuotas mensuales. Sin nube obligatoria. Al céntimo con tu gestoría.</em>
</p>

<!-- Badges dinámicas de estado, CI y repositorio (clicables) -->
<p>
  <a href="https://github.com/rosegold8/erp_upholstery/actions/workflows/pruebas.yml"><img src="https://img.shields.io/github/actions/workflow/status/rosegold8/erp_upholstery/pruebas.yml?branch=main&style=flat-square&logo=githubactions&logoColor=white&label=Pruebas%20CI" alt="Estado de pruebas CI" /></a>
  <a href="https://github.com/rosegold8/erp_upholstery/actions/workflows/instalador.yml"><img src="https://img.shields.io/github/actions/workflow/status/rosegold8/erp_upholstery/instalador.yml?style=flat-square&logo=windows11&logoColor=white&label=.EXE" alt="Estado del instalador Windows" /></a>
  <a href="pyproject.toml"><img src="https://img.shields.io/badge/Version-1.11.0-D6AA60?style=flat-square&logo=semanticrelease&logoColor=white&labelColor=1F242D" alt="Versión 1.11.0" /></a>
  <a href="docs/LICENCIAS.md"><img src="https://img.shields.io/badge/License-Free_software-26633B?style=flat-square&logo=opensourceinitiative&logoColor=white" alt="100% Software Libre" /></a>
</p>

<!-- Badges interactivas del stack y versiones exactas -->
<p>
  <a href="pyproject.toml"><img src="https://img.shields.io/badge/Python-%3E%3D3.11_(CI_3.13)-3776AB?style=flat-square&logo=python&logoColor=white" alt="Python >=3.11" /></a>
  <a href="requirements.txt"><img src="https://img.shields.io/badge/PySide6_(Qt)-%3E%3D6.7-41CD52?style=flat-square&logo=qt&logoColor=white" alt="PySide6 >=6.7" /></a>
  <a href=".github/workflows/pruebas.yml"><img src="https://img.shields.io/badge/MariaDB-10.6_%E2%80%93_11.8-003545?style=flat-square&logo=mariadb&logoColor=white" alt="MariaDB 10.6 - 11.8" /></a>
  <a href="tests/"><img src="https://img.shields.io/badge/Pytest-%3E%3D8.0_%C2%B7_420_tests-0A9EDC?style=flat-square&logo=pytest&logoColor=white" alt="Pytest 420 tests" /></a>
  <a href="docs/ARQUITECTURA.md"><img src="https://img.shields.io/badge/Seguridad-AES--256--GCM_%2B_Argon2id-7A2234?style=flat-square&logo=letsencrypt&logoColor=white" alt="AES-256-GCM y Argon2id" /></a>
  <a href="packaging/"><img src="https://img.shields.io/badge/Empaquetado-PyInstaller_%2B_NSIS-0078D4?style=flat-square&logo=windows&logoColor=white" alt="PyInstaller y NSIS" /></a>
</p>

<!-- Botones CTA principales -->
<p>
  <a href="#empezar-rápido"><img alt="Empezar rápido" src="https://img.shields.io/badge/Empezar_r%C3%A1pido-7A2234?style=for-the-badge&logo=rocket&logoColor=white" height="36" /></a>
  <a href="https://github.com/rosegold8/erp_upholstery/actions/workflows/instalador.yml"><img alt="Descargar instalador" src="https://img.shields.io/badge/Instalador_Windows-D6AA60?style=for-the-badge&logo=windows11&logoColor=1F242D" height="36" /></a>
  <a href="docs/ARQUITECTURA.md"><img alt="Arquitectura" src="https://img.shields.io/badge/Arquitectura-1F242D?style=for-the-badge&logo=diagramsdotnet&logoColor=white" height="36" /></a>
  <a href="docs/proyecto/ESTADO.md"><img alt="Hoja de ruta 2.0" src="https://img.shields.io/badge/Hoja_de_ruta_2.0-26633B?style=for-the-badge&logo=roadmapdotsh&logoColor=white" height="36" /></a>
</p>

<p>
  <sub>
    <a href="#antes-y-después">Antes y después</a> &middot;
    <a href="#cómo-funciona-explicado-sin-tecnicismos">Cómo funciona</a> &middot;
    <a href="#qué-incluye">20 módulos</a> &middot;
    <a href="#historia-y-hoja-de-ruta">Historia y roadmap</a> &middot;
    <a href="#ingeniería-bajo-el-capó">Ingeniería</a> &middot;
    <a href="#preguntas-frecuentes">FAQ</a>
  </sub>
</p>

<br />

<img src="docs/img/hero.png" width="880" alt="Tapicerías Perales ERP: cálculo de tela con dibujo de 32 cm, espuma por densidad, reserva de rollo, huella SHA-256 Veri*Factu y margen real por hora." />

<p>
  <strong>20 módulos conectados &middot; 11 migraciones SQL &middot; 420 pruebas automáticas &middot; 0 € en licencias</strong><br />
  <sub>Funciona en red local (de 1 a 10 ordenadores) con instalador de Windows verificado automáticamente en cada cambio de versión.</sub>
</p>

<table aria-label="Accesos rápidos de Tapicerías Perales">
<tr>
<td width="33%" align="center">
  <strong><a href="docs/INSTALACION.md">Guía de instalación</a></strong><br />
  <sub>Servidor, puestos en red, copias cifradas y atajos</sub>
</td>
<td width="33%" align="center">
  <strong><a href="docs/ARQUITECTURA.md">Arquitectura y datos</a></strong><br />
  <sub>Capas limpias, contratos entre módulos y seguridad</sub>
</td>
<td width="33%" align="center">
  <strong><a href="docs/proyecto/ESTADO.md">Estado hacia la 2.0</a></strong><br />
  <sub>Fases completadas, decisiones y próximos hitos</sub>
</td>
</tr>
</table>

</div>

---

## El flujo completo en una línea

La mayoría de programas de facturación tratan una tela estampada como si fuera una caja de tornillos. **Tapicerías Perales** entiende el oficio real y conecta todo el taller en una sola tubería sin reescribir datos dos veces:

```text
presupuesto (tela + espuma) -> pedido (reserva + adelanto 60 %) -> taller (7 fases) -> factura (SHA-256) -> banco (Norma 43) -> rentabilidad
```

---

## Antes y después

<p align="center">
  <img src="docs/img/antes-despues.png" width="880" alt="Comparativa antes y después en un encargo de 6 sillas: de cálculos a ojo y líos de IVA a 3,84 m exactos, reserva automática, adelanto del 60 % y margen real en euros por hora." />
</p>

Imagina un encargo habitual: **retapizar 6 sillas de comedor** con una tela de `140 cm` de ancho cuyo dibujo se repite cada `32 cm`. Sin un ERP específico, calculas `6 × 60 cm = 3,60 m` y te quedas corto al casar el estampado; cobras una señal hoy y el IVA se descuadra al entregar. Aquí el programa redondea cada fila a repeticiones completas (`3,84 m`), reserva ese rollo en el almacén, emite la factura del adelanto del `60 %` y, al terminar, te dice exactamente cuánto dinero limpio dejó cada hora de taller.

---

## Cómo funciona (explicado sin tecnicismos)

### 1. El recorrido de un encargo, de la tela al banco

<p align="center">
  <img src="docs/img/recorrido-encargo.png" width="880" alt="Cuatro pasos del encargo: presupuesto inteligente, rollos y muebles con fotos, facturación blindada con adelanto del 60 % y conciliación bancaria con rentabilidad." />
</p>

Todo ocurre sobre una única base de datos local **MariaDB**. Al aceptar un presupuesto y convertirlo en pedido, se crea automáticamente una orden de trabajo por cada mueble y se reserva su tela. Cuando el tapicero corta material en el taller, ese consumo se descuenta **una sola vez** (nunca se duplica al facturar).

### 2. Cálculo interno privado vs. factura limpia para el cliente

<p align="center">
  <img src="docs/img/calculo-y-factura.png" width="880" alt="A la izquierda el cálculo privado del taller con metros de tela, espuma y margen del 40 %; a la derecha las facturas de adelanto del 60 % y factura final sin duplicar IVA." />
</p>

El programa calcula el margen real sobre el precio de venta (`precio = coste / (1 − margen)`) y la espuma por volumen y densidad (`30 kg/m³`). El generador de PDF —con identidad propia en tonos **crema y mostaza**— solo lee las líneas públicas: **tu coste y tu margen jamás pueden filtrarse en el presupuesto que recibe el cliente**.

---

## Por qué se construyó así (4 problemas reales, 4 soluciones)

### #1: «Me falta tela al casar el dibujo y no sé qué retales me quedan»
- **El problema:** Las telas estampadas desperdician centímetros entre repeticiones y los trozos sobrantes acaban olvidados en una estantería.
- **La solución:** La calculadora textil ajusta automáticamente cada pieza al ancho útil y al rapport del dibujo. Al cortar un rollo, el sobrante se archiva como **retal** con sus medidas reales (calculando su equivalencia en superficie) o como merma.

### #2: «Cobro una señal del 60 % hoy y el resto dentro de un mes»
- **El problema:** Por ley, un anticipo devenga IVA en el momento en que se cobra. Si luego emites la factura completa sin descontarlo bien, pagas IVA por duplicado o rompes la numeración.
- **La solución:** Al aceptar el encargo se emite la factura del adelanto con su IVA, y la factura final añade líneas negativas automáticas por cada tipo de IVA ya facturado. ¿Hubo que corregir solo 1 silla de 3? Emitimos una **rectificativa parcial** eligiendo si el material vuelve o no al almacén.

### #3: «Tengo miedo a perder datos o a que una actualización rompa el taller»
- **El problema:** Actualizar software de escritorio suele ser arriesgado cuando ya hay años de facturas y clientes dentro.
- **La solución:** Cada migración de base de datos hace primero una copia automática y vuelve atrás si algo falla. Además, cada instalador de Windows se fabrica en GitHub Actions y **se prueba automáticamente instalando una `1.0.0` real, actualizándola a la versión nueva y verificando que no se pierde ni un dato**.

### #4: «No quiero cuotas mensuales ni subir los datos de mis clientes a internet»
- **El problema:** Los ERP en la nube cobran por usuario cada mes y dejan de funcionar si falla la conexión.
- **La solución:** Todo corre en los ordenadores de tu propio taller con **100 % software libre** (`Python`, `PySide6`, `MariaDB`, `ReportLab`, `openpyxl`, `NSIS`). Tus copias de seguridad se cifran con `AES-256-GCM` y una clave de recuperación que solo tienes tú.

---

## Qué incluye

Hoy la versión **`1.11.0`** integra **20 módulos** en producción de desarrollo:

| Área | Módulos | Qué te resuelve cada día |
|---|---:|---|
| **Oficio y taller** | 4 módulos | Presupuestos textiles y de espuma · Rollos, lotes, retales y reservas · Ficha de muebles con fotos *antes/después* · Órdenes de trabajo en 7 fases con cronómetro y tablero |
| **Ventas y compras** | 5 módulos | Presupuesto → pedido → factura sin huecos · Series completa (`F`) y simplificada (`FS` ≤ 400 €) · Adelantos 60 % y rectificativas parciales · Huella encadenada `SHA-256` (Veri\*Factu) · Compras y comparador de precios por proveedor |
| **Cuentas y banco** | 5 módulos | Facturas recibidas sin duplicados y gastos con PDF/foto adjunta · Bienes de inversión amortizables · Libros registro, diario, mayor y cierre de periodos · Extractos bancarios (**Norma 43**, Excel, CSV) con previsión 30/60/90 días · Rentabilidad real por encargo y `€/hora` |
| **Núcleo y seguridad** | 6 módulos | Roles y contraseñas `Argon2id` · Datos fiscales y logotipo · Auditoría con valor anterior/nuevo · Copias cifradas `AES-256-GCM` · 11 migraciones automáticas con vuelta atrás · Informes PDF y Excel |

---

## Historia y hoja de ruta

<p align="center">
  <img src="docs/img/evolucion-roadmap.png" width="880" alt="Evolución del proyecto en tres etapas: v1.0.0 el origen, v1.11.0 especialización artesanal actual, y v2.0 con cierre fiscal y asistentes opcionales." />
</p>

- **Cómo empezó (`v1.0.0`):** Nació para jubilar el papel y Excel con 9 módulos generales (usuarios, clientes/proveedores, catálogo, stock simple, ventas, compras, cobros, informes y copias) y un primer instalador de Windows.
- **Cómo está ahora (`v1.11.0` — Fase 4 completada):** Tras 17 Pull Requests integrados y 11 migraciones SQL, incorpora toda la operativa artesanal de tapicería, facturación encadenada, contabilidad, tesorería bancaria y pruebas automáticas de actualización desde la `1.0.0`.
- **Hacia dónde va (`v2.0` y más allá):**
  1. **Cierre fiscal (Fase 3 — rama `feature/fase-3-impuestos`):** Parámetros con fecha de vigencia, resúmenes para contrastar con la gestoría de los modelos **303, 130, 390, 347, 111 y 115**, calendario con avisos a 15 días y remesas **SEPA** con IBAN cifrado.
  2. **Lanzamiento `v2.0` llave en mano (Fase 5):** Instalador guiado en equipos limpios (MariaDB incluida), manual práctico paso a paso y flujo **100 % por teclado** (un presupuesto de 5 líneas sin tocar el ratón).
  3. **Asistentes inteligentes seguros (Fase 6 — opcional):** Desactivados por defecto, con usuario de base de datos de **solo lectura**, confirmación humana obligatoria para cualquier borrador y aviso transparente de privacidad y coste.

> [!NOTE]
> **Antes de emitir la primera factura fiscal real:** La programación de las Fases 1, 2 y 4 (más contabilidad y tesorería) está completada. Queda pendiente la validación final de un juego de facturas de ejemplo y del plan de cuentas con la gestoría, así como pasar un primer encargo real completo en el taller.

---

## Ingeniería bajo el capó

<p align="center">
  <img src="docs/img/arquitectura-eli15.png" width="880" alt="Cuatro garantías técnicas: matemáticas exactas con Decimal, cadena SHA-256 en facturas, bloqueos atómicos en MariaDB y copias cifradas con auto-rollback." />
</p>

El código separa estrictamente **cuatro capas** para que las reglas del negocio se prueben en milisegundos sin base de datos y ningún botón pueda corromper las cuentas:

```text
ui/ (PySide6, cero SQL) -> services/ (permisos + 1 transacción UnitOfWork) -> domain/ (Python puro + Decimal) & repositories/ (SQL parametrizado) -> MariaDB
```

---

## Empezar rápido

<details open>
<summary><strong>1. Arrancar en desarrollo (Windows / PowerShell)</strong></summary>

```powershell
git clone https://github.com/rosegold8/erp_upholstery.git ; cd erp_upholstery
python -m venv .venv ; .\.venv\Scripts\activate
pip install -r requirements.txt
copy config\app.example.ini config\app.ini          # edita la contraseña de tu MariaDB
# Crear la base de datos una sola vez (como root):  mariadb -u root -p < db\setup_db.sql
$env:PYTHONPATH = "src"
python -m tapiceria.tools.init_db                    # tablas + primer administrador
python -m tapiceria.main                             # arrancar la aplicación
```

</details>

<details>
<summary><strong>2. Ejecutar las 420 pruebas (unitarias e integración con MariaDB)</strong></summary>

```powershell
# Pruebas unitarias puras (en memoria, sin base de datos)
pytest

# Pruebas completas (+ integración real; VACÍA la base tapiceria_test)
$env:TAPICERIA_TEST_PASSWORD = "tu_password" ; pytest
```

> Por seguridad, las pruebas destructivas solo se ejecutan si el nombre de la base de datos termina en `_test`.

</details>

<details>
<summary><strong>3. Generar el ejecutable y el instalador de Windows (.exe)</strong></summary>

```powershell
.\packaging\build.ps1             # -> dist\TapiceriaERP\ y dist\TapiceriaERP-1.11.0-win64.zip
.\packaging\build_installer.ps1   # -> dist\TapiceriaERP-Setup-1.11.0.exe + .sha256 (requiere NSIS)
```

> **Recomendado:** en GitHub, ve a **Actions → Instalador → Run workflow** para construirlo en un Windows limpio y probar automáticamente la actualización desde una `1.0.0`. El script aborta si detecta un `config\app.ini` local para que nunca se empaquete una contraseña.

</details>

---

## Preguntas frecuentes

**¿Necesita internet o suscripción mensual para trabajar?**
No. Todo corre en tu ordenador (o en una red local de hasta 10 puestos). Todas las librerías son software libre auditado en [`docs/LICENCIAS.md`](docs/LICENCIAS.md).

**¿Envía las facturas automáticamente a Hacienda?**
Todavía no. El sistema guarda el registro encadenado `SHA-256` en local y reserva el espacio del código QR en el PDF para estar listo para **Veri\*Factu**, pero no transmite nada fuera del equipo.

**¿Por qué MariaDB y no un archivo simple como SQLite?**
Porque MariaDB permite trabajar desde varios ordenadores a la vez bloqueando filas concretas (`SELECT ... FOR UPDATE`) para que nunca se vendan dos veces los mismos metros de un rollo, y opera con `DECIMAL(12,2)` exactos.

**¿Qué pasa si quiero contribuir o revisar las reglas del código?**
`main` se mantiene siempre estable. Cada tarea vive en una rama corta `feature/<tema>` con sus pruebas en verde y Pull Request revisado según [`CLAUDE.md`](CLAUDE.md). Nunca se sube `config/app.ini` ni datos fiscales reales.

---

## Documentación

- **[Instalación y puesta en marcha](docs/INSTALACION.md)** — servidor, puestos, copias cifradas, banco, actualización y atajos de teclado.
- **[Arquitectura](docs/ARQUITECTURA.md)** — capas, carpetas, esquema de tablas, contratos internos y reglas de datos.
- **[Requisitos y fórmulas](docs/proyecto/REQUISITOS.md)** — criterios de aceptación y ejemplos matemáticos resueltos a mano.
- **[Estado del proyecto](docs/proyecto/ESTADO.md)** — diario de fases, avisos operativos y registro de decisiones.
- **[Dependencias y licencias](docs/LICENCIAS.md)** · **[Reglas de trabajo](CLAUDE.md)**.
