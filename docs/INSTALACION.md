# Tapicerías Perales — Instalación y puesta en marcha

Despliegue típico (hasta 10 usuarios en red local):

```
 PC servidor                         PCs de los usuarios (hasta 10)
 ┌───────────────────────┐          ┌────────────────────────┐
 │ MariaDB (puerto 3306) │◄── LAN ──│ TapiceriaERP.exe        │
 │ + TapiceriaERP.exe    │          │ config\app.ini (host=IP)│
 │ + carpeta de copias   │          └────────────────────────┘
 └───────────────────────┘
```

Todo el software es libre (ver [LICENCIAS.md](LICENCIAS.md)). No hay servicios en la nube ni cuotas.

## 1. Requisitos
- Windows 10/11 de 64 bits en todos los equipos (el ejecutable lleva Python y Qt incluidos).
- **MariaDB Server 10.6 o superior** en el equipo servidor (probado con 13.0). Descarga gratuita en mariadb.org.
- Para generar el ejecutable desde el código (opcional): Python 3.11 o superior.

## 2. Instalar MariaDB en el servidor
1. Ejecute el instalador de MariaDB, anote la contraseña de `root` y deje el puerto 3306.
2. Para que los demás PCs se conecten, abra `my.ini` (carpeta `data` de MariaDB), sección `[mysqld]`, y ponga:
   ```
   bind-address=0.0.0.0
   ```
   Reinicie el servicio *MariaDB*.
3. Cortafuegos de Windows del servidor: permita **TCP 3306 de entrada solo desde su red local**
   (por ejemplo `192.168.1.0/24`). No exponga nunca ese puerto a Internet.

> El tráfico entre los PCs y la base de datos va sin cifrar dentro de la LAN. Si la red no es de confianza,
> configure TLS en MariaDB (documentación oficial de MariaDB, «Securing connections»).

## 3. Crear la base de datos y el usuario
1. Copie la carpeta `TapiceriaERP` al servidor (por ejemplo `C:\TapiceriaERP`).
2. Edite `db\setup_db.sql`: cambie `CAMBIAR_PASSWORD` por una contraseña propia y, si quiere, sustituya `'%'` por su
   red (`'192.168.1.%'`) para limitar desde dónde puede entrar el usuario.
3. Ejecute (en **símbolo del sistema**; PowerShell no admite `<`):
   ```
   cd C:\TapiceriaERP
   "C:\Program Files\MariaDB 13.0\bin\mariadb.exe" -u root -p < db\setup_db.sql
   ```
   o desde PowerShell: `cmd /c '"C:\Program Files\MariaDB 13.0\bin\mariadb.exe" -u root -p < db\setup_db.sql'`

## 4. Configurar la aplicación
1. Copie `config\app.example.ini` a `config\app.ini` y edítelo:
   ```ini
   [database]
   host = 127.0.0.1        ; en el servidor. En los demás PCs: la IP del servidor
   port = 3306
   name = tapiceria
   user = tapiceria
   password = su_contraseña
   [backup]
   folder = D:\CopiasTapiceria   ; mejor en otro disco o unidad de red
   keep = 14
   auto_hours = 24               ; SOLO en el servidor; en los demás PCs ponga 0
   ```
2. `app.ini` contiene la contraseña de la base de datos: restrinja su acceso (propiedades → Seguridad) o
   no lo deje legible por usuarios que no deban verlo.

## 5. Crear las tablas y el administrador
Abra un símbolo del sistema en la carpeta de la aplicación:
```
TapiceriaERP-Admin.exe init-db     (pide usuario, nombre y contraseña del primer administrador)
TapiceriaERP-Admin.exe check       (comprueba configuración, conexión, herramientas y carpeta de copias)
```
Todo debe salir `[ OK ]`. Un `[AVISO]` sobre `mariadb-dump` significa que ese equipo no podrá hacer copias
(instale MariaDB o indique su carpeta en `[backup] bin_dir`).

Instalación desatendida: defina `TAPICERIA_ADMIN_USER`, `TAPICERIA_ADMIN_NAME` y `TAPICERIA_ADMIN_PASSWORD`
antes de ejecutar `init-db`.

Después entre como administrador y:
1. Rellene **Datos de la empresa** (nombre fiscal, NIF, domicilio, logotipo, web, IBAN y condiciones de pago): aparecen en presupuestos y facturas.
2. Active el cifrado de las copias (apartado 7).

## 6. Instalar en los puestos de los usuarios

### Con el instalador (recomendado)
Ejecute `TapiceriaERP-Setup-<versión>.exe` (pide permisos de administrador; instala en `C:\Program Files\Tapiceria ERP`):
1. El asistente (en español) pregunta la carpeta y los **datos de conexión a MariaDB**: servidor (IP del servidor), puerto, base de datos, usuario y contraseña.
2. Marque **«Este PC es el servidor»** solo en el servidor (activa las copias automáticas); en los puestos déjelo sin marcar.
3. Crea `config\app.ini` con esos datos, los accesos directos (menú Inicio y escritorio) y la entrada en *Aplicaciones instaladas*. En el menú Inicio hay un acceso **«Comprobar la instalación»** que ejecuta `check`.
4. La carpeta `backups` queda con permiso de escritura para los usuarios del equipo; `config\app.ini` solo lo modifica un administrador.

**Actualizar:** ejecute el instalador nuevo encima; **conserva** `config\app.ini` y `backups` (no vuelve a preguntar la conexión). Después actualice la base de datos (apartado 16).
El programa se llama **Tapicerías Perales** (antes, Tapicería ERP). La carpeta, los ejecutables y la base de datos conservan su nombre para que
las actualizaciones encuentren la instalación anterior. El nombre que sale en las facturas se cambia en *Datos de la empresa*.

**Desinstalar:** *Aplicaciones instaladas* → Tapicerías Perales. Borra el programa pero **conserva** `config\app.ini` y `backups` (sus datos).

**Instalación silenciosa** (varios PCs, sin ventanas; el parámetro `/D=` debe ir el último):
```
TapiceriaERP-Setup-1.0.0.exe /S /HOST=192.168.1.10 /PORT=3306 /DBNAME=tapiceria /DBUSER=tapiceria /DBPASS=su_contraseña /D=C:\TapiceriaERP
TapiceriaERP-Setup-1.0.0.exe /S /HOST=127.0.0.1 /DBPASS=su_contraseña /SERVER=1     (en el servidor)
```
Sin `/DBPASS=` en una instalación nueva se cancela con código de salida 3. Desinstalar en silencio: `"C:\Program Files\Tapiceria ERP\uninstall.exe" /S`.

> El instalador no está firmado con certificado de código: Windows SmartScreen puede avisar de «editor desconocido» (*Más información → Ejecutar de todas formas*). Compruebe antes su huella con `Get-FileHash` y el archivo `.sha256` que lo acompaña.
> El instalador **no** instala MariaDB: el servidor se prepara según los apartados 2 a 5.

### A mano (sin instalador)
1. Copie la carpeta `TapiceriaERP` a cada PC y cree su `config\app.ini` con `host` = IP del servidor y `auto_hours = 0`.
2. Cree un acceso directo a `TapiceriaERP.exe`. Compruebe con `TapiceriaERP-Admin.exe check`.
3. Entre como administrador → **Usuarios** y cree las cuentas. Cada usuario cambiará su contraseña en el primer acceso.

| Rol | Puede |
|---|---|
| Administrador | Todo, incluidos datos de la empresa, usuarios, actualizar la base de datos, rectificar facturas y copias de seguridad |
| Vendedor | Clientes, catálogo (consulta), existencias (consulta), presupuestos, pedidos y facturas |
| Almacén | Productos, inventario, proveedores y compras |
| Contabilidad | Cobros, pagos, saldos, informes; consulta de ventas y compras; rectificar facturas |

## 7. Copias de seguridad y restauración
- **Automáticas**: el programa copia al arrancar, cada 15 minutos si toca y al cerrar, si `auto_hours > 0`
  (solo en el servidor). Se conservan las últimas `keep`; las manuales y las 5 previas a una restauración o actualización se tratan aparte.
- **Manual**: *Copias de seguridad → Crear copia ahora* (solo administrador).
- **Programada sin abrir la aplicación** (Programador de tareas de Windows, a diario a las 23:00):
  ```
  schtasks /Create /TN "Copia Tapiceria" /SC DAILY /ST 23:00 /TR "C:\TapiceriaERP\TapiceriaERP-Admin.exe backup"
  ```
  (la tarea debe ejecutarse con un usuario que pueda leer `config\app.ini` y escribir en la carpeta de copias).
- **Cópielas fuera del servidor** (disco externo, NAS, otra oficina). Una copia en el mismo disco no protege de un fallo del disco.
- **Restaurar**: pida que **todos cierren la aplicación** → *Copias de seguridad → Restaurar la seleccionada…* →
  escriba `RESTAURAR`. Antes se guarda el estado actual (copia «previa a restauración») y, si algo falla, se recupera solo.
  Al terminar, la aplicación se cierra y hay que iniciar sesión de nuevo. Si la copia es de una versión anterior, el
  programa pedirá actualizar la base al volver a entrar.

### Cifrar las copias (recomendado)
Una copia sin cifrar contiene todos sus datos y los de sus clientes, y la puede leer quien la consiga.
1. *Copias de seguridad → Cifrado…* muestra su **clave de recuperación** (9 grupos de 4 caracteres).
2. Guárdela **fuera del equipo**: en papel, en un gestor de contraseñas o en una memoria USB. No la deje junto a las copias.
3. Escriba los dos últimos grupos para confirmar que la tiene. Desde entonces, las copias acaban en `.sql.gz.enc`.

- **Sin la clave, una copia cifrada es irrecuperable** si el equipo se estropea. Mientras el programa funcione, puede
  volver a verla con el mismo botón.
- Las copias anteriores siguen sin cifrar: bórrelas cuando ya no las necesite.
- **Restaurar en otro equipo**: instale el programa, ejecute `init-db`, entre y use *Restaurar desde archivo…*; el
  programa le pedirá la clave.
- El cifrado protege los ficheros de copia. La base de datos del servidor no va cifrada: proteja también ese equipo.

## 8. Facturar
- **Antes de la primera factura**, complete *Datos de la empresa*: sin nombre, NIF y domicilio no se emite ninguna.
- **Datos del cliente**: por encima de 400 € (IVA incluido) hacen falta su NIF y su domicilio. Por debajo, si faltan, el
  programa avisa y emite una factura **simplificada**, con su propia serie (`FS`).
- **Adelanto**: emita el pedido, selecciónelo y pulse *Facturar adelanto…*. Se propone el 60 % del total. La factura final
  del pedido lo descuenta sola.
- **Fecha de entrega**: si entregó el trabajo un día distinto al de la factura, márquela en el borrador antes de emitir.
- **Devolución o error**: *Rectificar factura…* permite rectificar todo o solo una cantidad de cada línea, y elegir si el
  material vuelve al almacén.
- **Más acciones** reúne lo que se usa menos: aceptar, convertir, adelantos, rectificar, anular y eliminar.
- **Comprobar registro de facturas** (en *Más acciones*) avisa si alguien ha alterado una factura desde fuera del programa.
- Los datos de una factura emitida no cambian aunque después modifique la ficha del cliente o de la empresa.

El programa no envía facturas a la Agencia Tributaria. Consulte con su gestoría antes de emitir las primeras.

## 9. Presupuestar un trabajo de tapicería
1. La primera vez, en «Ventas y facturación», pulse «Tipos de pieza y mano de obra…». Añada sus piezas con lo que cobra por
   cada una y ajuste el margen que se propone.
2. En cada tela de «Productos», indique el ancho útil y la repetición del dibujo: se rellenarán solos.
3. Cree un presupuesto y pulse «Añadir trabajo de tapicería». Elija la pieza y cuántos muebles iguales son.
4. Añada los materiales. En la tela, escriba las piezas de **un** mueble con la costura incluida; el programa las coloca en
   el ancho y calcula los metros. No las gira. La espuma puede ir por kilo o por plancha.
5. Abajo verá el coste, el margen y el precio. Con «Poner yo el precio» decide usted, y el programa avisa si pierde dinero.

El cliente solo ve la descripción y el precio. El material se descuenta del almacén desde la orden de trabajo: vea el apartado 12.

En el desplegable de estados, «Presupuestos sin respuesta» muestra los que llevan demasiados días sin contestar.

## 10. Rollos, retales y material reservado
1. En «Productos», abra cada tela y marque «Se guarda por rollos». Necesita la unidad «m» y el ancho útil. Lo que ya tenga
   pasa a un primer rollo; repártalo con «Dividir…» y ponga lote y ubicación con «Editar datos…».
2. Cada entrada o compra recibida crea un rollo nuevo.
3. La tela de un encargo se corta desde su orden de trabajo (apartado 12). Para un corte suelto, vaya a «Inventario»,
   «Rollos y retales», elija el rollo y pulse «Cortar…». Indique si guarda un retal o tira algo. Un retal más estrecho cuenta
   como menos metros de tela.
4. «Recontar…» corrige los metros de un rollo cuando no coinciden con los reales.

Al emitir un pedido, su material queda reservado y deja de estar disponible. «Material reservado» muestra en naranja lo que falta
comprar. Si va a gastar lo que está reservado para otro pedido, el programa lo pregunta antes.

## 11. Muebles y fotos
1. En «Muebles», cree la ficha de cada mueble con su cliente. También puede crearla desde un presupuesto: seleccione la línea y
   pulse «Mueble de la línea…».
2. En la ficha, añada fotos de antes y de después. Se guardan al momento, reducidas a un tamaño razonable, y entran en la copia
   de seguridad. Pulse dos veces una foto para verla grande.
3. «Trabajos» muestra los presupuestos, pedidos y facturas que llevan ese mueble en alguna línea.

## 12. Órdenes de trabajo
Al emitir un pedido se crea una orden por cada línea con trabajo de tapicería o con mueble. No hay que darlas de alta.

1. «Órdenes de trabajo» muestra un tablero con los encargos en la fase en que están. Pulse dos veces uno para abrirlo.
2. Marque «Prometido para el» y ponga la fecha. Si se pasa, el encargo sale en naranja.
3. Al acabar cada fase, pulse «Terminar». Si una no hace falta, «Omitir fase…» le pide el motivo.
4. Para medir el tiempo, elija la fase y pulse «Iniciar contador». Puede cerrar la ventana: sigue contando hasta que lo detenga,
   termine la fase o empiece otra. «Corregir tiempo…» y «Anotar tiempo a mano…» piden un motivo. El tiempo no cambia el precio.
5. En «Material», pulse «Gastar material…». Sale del almacén en ese momento y no vuelve a salir al facturar. Si se equivoca,
   use «Devolver al almacén».

Al terminar la entrega, la orden pasa a «Entregadas». Al anular el pedido, se anula también la orden.

**Saber cuánto gana:** en «Informes», «Rentabilidad de los trabajos» muestra el ingreso, el material, el margen y las horas de
cada encargo entregado, o el total por tipo de pieza. El margen es lo que queda tras pagar el material: con él se pagan sus
horas y los gastos generales. Debajo de la tabla avisa si a algún trabajo le falta anotar material o tiempo.

## 13. Registrar gastos
- **Gastos → Nuevo gasto**: elija el proveedor (si es nuevo, créelo antes en *Proveedores*), el número, la fecha y añada
  una línea por cada tipo de IVA. Si no tiene factura, elija *Recibo sin factura*: ese IVA no se deduce.
- **De un pedido**: selecciónelo en la ficha y pulse *Traer importes del pedido*. Una factura puede incluir varios pedidos.
- **PDF o foto**: *Adjuntar…* los guarda dentro de la base, así que entran en las copias de seguridad.
- **Porcentajes deducibles**: se ponen en *Categorías…* y se pueden cambiar en cada línea. De fábrica están al 100 %:
  repáselos con su gestoría, sobre todo luz, teléfono y vehículo.
- **Máquinas y mobiliario**: marque la línea como *bien de inversión* e indique su porcentaje anual de amortización.
- **Errores**: abra el gasto y corríjalo, o use *Anular…*. El programa no admite dos veces la misma factura.
- **Comparar precios** está en *Compras*. Los informes *Gastos por periodo* y *Bienes de inversión*, en *Informes*.

**Compruebe el IVA de sus productos** si los dio de alta con una versión anterior a la 1.3.0: el formulario guardaba 0 %.

## 14. Libros contables
Las ventas, los gastos, los cobros, los pagos y la amortización se anotan solos. En «Libros contables» se consultan:

1. **Consultar**: sumas y saldos, resultado, diario, mayor de una cuenta y los libros registro de ventas, gastos y bienes de
   inversión. Elija las fechas y expórtelos a PDF o Excel para la gestoría.
2. **Asientos manuales**: lo que no nace de un documento, como el dinero que aporta o retira (cuenta 550), los impuestos
   pagados o los saldos iniciales.
3. **Cierre**: cuando la gestoría haya revisado un periodo, ciérrelo. Desde entonces no se puede registrar, corregir ni anular
   nada con fecha de ese periodo. Una factura que llegue tarde se registra con la fecha de hoy. Solo un administrador puede
   reabrirlo.
4. **Plan de cuentas**: cree o cambie cuentas. La cuenta de cada tipo de gasto se elige en Gastos › Categorías.

La amortización del año aparece el 31 de diciembre.

## 15. Conciliar con el banco
En «Tesorería»:

1. Cree su cuenta en «Cuentas bancarias», con sus cuatro últimas cifras.
2. Descargue de la web del banco el extracto en **Norma 43** (también llamado Cuaderno 43). Si no lo ofrece, sirve un Excel
   (.xlsx) o un CSV con fecha, concepto e importe. Use siempre el mismo formato, para no repetir movimientos.
3. Pulse «Importar extracto…». Puede repetir fechas: lo que ya estaba no se duplica.
4. Elija un movimiento. Abajo aparece a qué puede corresponder, con «Coincide» si cuadran el importe y la fecha. Pulse
   «Confirmar lo elegido»; si el cobro o el pago no estaba registrado, se registra.
5. Comisiones, impuestos y dinero suyo: «Anotar en una cuenta…». «Deshacer» devuelve el movimiento a pendiente.

En «Previsión» verá lo que se espera cobrar y pagar a 30, 60 y 90 días.

## 16. Actualizar a una versión nueva
1. Que todos cierren la aplicación y haga una copia manual.
2. En el servidor, ejecute el instalador nuevo o sustituya la carpeta de la aplicación **conservando `config\app.ini`**.
3. Abra el programa y entre como administrador: si hace falta, le propondrá **actualizar la base de datos**. También
   puede ejecutar `TapiceriaERP-Admin.exe migrate`.
   Antes se hace una copia (necesita `mariadb-dump`). Si algo falla, se recupera el estado anterior y se explica el motivo.
4. Actualice el programa en los demás equipos.
5. `TapiceriaERP-Admin.exe check`.

Desde la 1.1.0, el programa no deja trabajar si su versión y la de la base de datos no coinciden. **La 1.0.0 no hace esa
comprobación**: actualice todos los equipos antes de volver a usarlos.

## 17. Generar el ejecutable desde el código
```powershell
git clone https://github.com/rosegold8/erp_upholstery.git ; cd erp_upholstery
python -m venv .venv
.\.venv\Scripts\activate
.\packaging\build.ps1            # si C: está justo de espacio: .\packaging\build.ps1 -TempDir D:\temp
```
Resultado en `dist\`: la carpeta `TapiceriaERP\` y `TapiceriaERP-<versión>-win64.zip` (≈ 55 MB, 119 MB descomprimido).
El script instala las dependencias, compila con PyInstaller (modo carpeta, para que las bibliotecas Qt LGPL sigan
siendo sustituibles), copia `db`, `config`, `docs` y las licencias, y comprueba que los ejecutables arrancan.
En Linux o macOS: `./packaging/build.sh` (la aplicación es multiplataforma, aunque solo se ha probado el empaquetado en Windows).

### Generar el instalador
**En GitHub (recomendado):** en *Actions*, «Instalador», pulse *Run workflow*. También se ejecuta solo en los PR que cambian la
versión o el empaquetado. Genera el instalador en un Windows limpio, instala una 1.0.0, le pone la nueva encima y comprueba que
se conservan la configuración, las copias y los datos. El resultado se descarga al pie de la ejecución, en *Artifacts*.

**En su equipo:**
Se hace con **NSIS** (software libre, licencia zlib; no se instala: basta su zip portátil de nsis.sourceforge.io, por ejemplo en `D:\Tools\NSIS`).
```powershell
.\packaging\build.ps1                      # 1) la aplicación (dist\TapiceriaERP)
.\packaging\build_installer.ps1            # 2) dist\TapiceriaERP-Setup-<versión>.exe + .sha256 (≈ 35 MB)
.\packaging\build_installer.ps1 -Makensis D:\Tools\NSIS\makensis.exe    # si NSIS no está en el PATH
```
El script se niega a continuar si `dist\TapiceriaERP\config\app.ini` existe (llevaría una contraseña dentro del instalador).
`-TestUser` genera una variante sin permisos de administrador solo para pruebas automáticas (no se distribuye).

Desarrollo y pruebas:
```powershell
pip install -r requirements.txt
$env:PYTHONPATH = "src"; python -m tapiceria.main
pytest                                    # pruebas unitarias (sin base de datos)
$env:TAPICERIA_TEST_PASSWORD = "..."; pytest   # + integración contra la BD tapiceria_test (¡se vacía!)
```

## 18. Atajos de teclado
| Atajo | Acción |
|---|---|
| Ctrl+N / Ctrl+E / Supr | Nuevo / editar / dar de baja o eliminar borrador |
| Ctrl+S | Guardar (en formularios) |
| Ctrl+T | Añadir trabajo de tapicería (en un presupuesto) |
| Ctrl+F · F5 | Buscar · refrescar |
| Ctrl+Intro | Emitir (ventas) o enviar (compras) |
| Ctrl+P · Ctrl+E | PDF · Excel (en Informes; Ctrl+P también en Ventas) |
| F2 / F3 / F4 | Entrada, salida, ajuste de stock · en Cobros y pagos, F2 registra cobro/pago |
| Ctrl+R · Ctrl+G | Recibir mercancía · categorías |
| F9 · Ins | Generar informe · añadir línea |
| Ctrl+Q | Salir |

## 19. Problemas frecuentes
| Síntoma | Causa y solución |
|---|---|
| «No se puede conectar con la base de datos» | Servicio MariaDB parado, IP/puerto erróneos, `bind-address` sin cambiar o cortafuegos cerrado |
| «Access denied» | Usuario/contraseña de `app.ini` distintos de los de `setup_db.sql`, o el usuario no admite el equipo (`@'192.168.1.%'`) |
| «No se encuentra mariadb-dump» | Instale MariaDB en ese equipo o ponga `bin_dir` en `[backup]` |
| «La base de datos es de una versión anterior» | Entre como administrador y acepte la actualización, o ejecute `TapiceriaERP-Admin migrate` |
| «La base de datos es de una versión más nueva» | Instale en ese equipo la última versión del programa |
| «Esta copia se cifró con otra clave» | Use la clave que estaba activa cuando se hizo esa copia |
| «Faltan datos de su empresa» o «Falta en la ficha de…» al emitir | Complete los datos que indica el mensaje y vuelva a emitir |
| Las copias no se hacen en un PC | Normal si `auto_hours = 0`; actívelo solo en el servidor |
| «Ya hay una copia o restauración en curso» | Otra en marcha; si se quedó colgada, espere 30 min (el bloqueo caduca) o borre `.backup.lock` de la carpeta de copias |
| El instalador/compilador dice «No space left on device» | Libere espacio en `C:` o use `-TempDir` con otra unidad |
