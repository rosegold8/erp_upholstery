# Tapicerías Perales — Arquitectura

## Capas
```
 ui/            PySide6: ventanas, formularios, atajos. Nunca contiene SQL ni reglas de negocio.
   │ llama a
 services/      Casos de uso. Cada uno abre UNA transacción (`with uow:`) y comprueba permisos por rol.
   │ usan
 domain/        Python puro, sin BD: IVA y totales (Decimal), validadores (NIF/CIF/NIE…), estados.
 repositories/  SQL parametrizado (PyMySQL). Sin lógica de negocio.
   │
 MariaDB        InnoDB, utf8mb4, READ COMMITTED.
```
Los servicios reciben una *fábrica de unidades de trabajo*: en producción abre una conexión MariaDB; en las pruebas
unitarias es un doble en memoria con rollback simulado, así que la lógica se prueba sin base de datos.

## Estructura de carpetas
```
config/app.example.ini        plantilla de configuración (app.ini real fuera de git)
db/schema.sql  seed.sql       esquema completo y datos iniciales
db/migrations/NNNN_tema.sql   cambios del esquema, en orden (una publicada no se edita)
db/setup_db.sql               crea BD y usuario (una vez, como root)
docs/                         INSTALACION.md · LICENCIAS.md · ARQUITECTURA.md
packaging/                    tapiceria.spec (PyInstaller) · build.ps1 / build.sh · licencias · icono
src/tapiceria/
├─ main.py · cli.py           aplicación de escritorio · TapiceriaERP-Admin (init-db, migrate, check, backup)
├─ core/                      config, db (conexión + UnitOfWork), errors, models, permissions, security, crypto
├─ domain/                    tax, validators, party, product, stock, sales, purchases, accounting, reports, company, changes,
│                             billing, expenses, attachments, ledger, books, bank, estimates, rolls,
│                             furniture, work, profit, home
├─ repositories/              users, audit, company, billing, parties, products, stock, sales, purchases, payments, backups,
│                             expenses, attachments, ledger, bank, estimates, rolls, furniture, work_orders
├─ services/                  auth, parties, catalog, inventory, sales, billing, purchases, accounting, reports, backup, company,
│                             expenses, attachments, ledger, treasury, estimates, furniture, work_orders, home
├─ reports/                   document_pdf (facturas) · pdf_report · excel_report (informes)
├─ tools/                     init_db (instalación inicial) · migrations
└─ ui/                        login, main_window, users/parties/products/inventory/sales/purchases/
                              expenses/accounting/treasury/ledger/reports/backup/company/home _view · widgets
tests/unit/                   lógica de negocio sin BD (rápidas)
tests/integration/            contra MariaDB real: SQL, transacciones, concurrencia, copias reales
```

## Módulos y dónde viven
| # | Módulo | Servicio | Idea clave |
|---|---|---|---|
| 1 | Autenticación y roles | `auth` | argon2id, bloqueo a los 5 fallos, cambio forzado de contraseña, auditoría |
| 2 | Clientes y proveedores | `parties` | NIF/CIF/NIE validados, código automático, baja lógica |
| 3 | Catálogo | `catalog` | IVA 0/4/10/21, productos y servicios, categorías |
| 4 | Inventario | `inventory` | `apply_movement` es la única vía para tocar el stock; libro de movimientos |
| 5 | Ventas y facturación | `sales` | presupuesto → pedido → factura; rectificativas parciales; adelantos; numeración sin huecos |
| 6 | Compras | `purchases` | pedido → recepción parcial/total; recepción atómica con stock y coste |
| 7 | Contabilidad | `accounting` | cobros/pagos imputados sin exceder lo pendiente; anulación con motivo; extractos |
| 8 | Informes | `reports` | un `Report` neutro → PDF (ReportLab) y Excel (openpyxl) |
| 9 | Copias de seguridad | `backup` | mariadb-dump verificado, restauración con copia previa y recuperación; cifrado opcional |
| 10 | Empresa | `company` | datos fiscales y logotipo; `get_company(uow)` los da a los documentos |
| 12 | Registro de facturas | `billing` | datos fijos al emitir y huella encadenada; `BillingService.verify` busca alteraciones |
| 13 | Gastos | `expenses` | facturas recibidas y recibos, sin duplicados; porcentajes deducibles; bienes de inversión |
| 15 | Libros contables | `ledger` | asientos calculados de los documentos; cierre que los fija y bloquea el periodo; libros registro |
| 16 | Tesorería | `treasury` | extractos Norma 43, Excel y CSV; conciliación confirmada por una persona; previsión |
| 17 | Presupuestos de tapicería | `estimates` | tela por piezas y dibujo, espuma, herrajes, mano de obra por pieza, margen y seguimiento |
| 18 | Rollos, retales y reservas | `inventory` | lote, ancho y ubicación; cortes con retal y merma; material reservado por los pedidos |
| 19 | Muebles | `furniture` | ficha por cliente, trabajos anteriores y fotos de antes y después |
| 20 | Órdenes de trabajo | `work_orders` | una por trabajo del pedido emitido; fases, tiempos, material gastado y tablero |
| 14 | Adjuntos | `attachments` | PDF y fotos dentro de la base; los permisos los comprueba el servicio que lo usa |
| 11 | Migraciones | `tools/migrations` | cada fichero se aplica una vez, con copia previa y vuelta atrás |
| 12 | Inicio | `home` | Las cifras salen de los mismos servicios que llenan cada lista; «Último hoy» lee `audit_log` según el permiso de cada persona |

## Reglas que garantiza el diseño
- **Facturas sin huecos**: el borrador no tiene número. Al emitir, la fila de la serie se bloquea y se incrementa en la
  *misma transacción* que el stock y el estado del pedido; si algo falla, el contador también se deshace.
  Clave única `(tipo, serie, año, número)`; orden cronológico obligatorio; facturas emitidas inmutables
  (se corrigen con rectificativa).
- **Stock atómico**: bloqueo de la fila del producto (`FOR UPDATE`) y orden fijo de bloqueo para evitar interbloqueos.
  Probado con hilos concurrentes: nunca hay sobreventa.
- **Dinero** en `DECIMAL(12,2)`/`Decimal`; redondeo ROUND_HALF_UP por línea; el total es la suma de líneas redondeadas.
- **Sin borrados** de datos con histórico: baja lógica (`active`) o anulación con motivo.
- **Auditoría** en `audit_log` de las operaciones importantes (quién, qué, cuándo). En datos fiscales, precios e importes, la columna
  `changes` guarda en JSON `{campo: [anterior, nuevo]}` (`domain/changes.diff`).
- **Versión del esquema**: `schema_version` guarda las migraciones aplicadas. Una base con tablas y sin ella es de la
  1.0.0. El programa solo trabaja si coincide con sus ficheros. El inicio de sesión debe funcionar siempre con el esquema
  anterior, porque quien administra entra antes de actualizar.
- **Vuelta atrás**: MariaDB confirma cada cambio de estructura al instante; por eso las restauraciones y migraciones van
  dentro de `BackupService.run_protected` o `_protected`, que copian antes y restauran si algo falla.
- **Copias cifradas** (`core/crypto.py`): el gzip del volcado se cifra con AES-256-GCM en bloques de 1 MiB numerados, así
  que se detecta cualquier cambio, recorte o reordenación. La clave (160 bits aleatorios) está en `settings.backup_key`.
  Si no se puede leer, la copia falla en vez de hacerse sin cifrar.
- **Mensajes de error en español** (`core/errors.py`) mostrados tal cual al usuario.

## Esquema de datos (resumen; el SQL completo está en `db/schema.sql`)
```
users ─────────────┐ audit_log
customers ──< sales_documents >── sales_document_lines >── products ──< stock_movements
   │              │ (parent_id: presupuesto→pedido→factura→rectificativa)        │
   └──< payments >┤                                                       categories
suppliers ──< purchase_orders ──< purchase_order_lines >── products
   │              └──< goods_receipts ──< goods_receipt_lines
   ├──< supplier_invoices ──< supplier_invoice_lines ──< fixed_assets
   │        └── supplier_invoice_orders ── purchase_orders      expense_categories · attachments
   └──< payments (cobro: customer_id · pago: supplier_id, exactamente uno)
number_series (serie, año, último número) · settings · company_logo · schema_version · backups_log
accounts ──< journal_lines >── journal_entries >── fiscal_periods (cierres)
bank_accounts ──< bank_transactions ──< payments (bank_transaction_id) · bank_transactions ── journal_entries
customers ──< furniture_items ──< sales_document_lines (furniture_id) · furniture_items ──< attachments (entity, entity_id)
products ──< stock_lots ──< stock_movements (lot_id) · sales_documents ──< stock_reservations >── products
sales_document_lines ── work_orders ──< work_order_stages · work_time_entries · work_order_materials >── products, stock_lots
piece_types ──< estimate_items ──< estimate_components >── products · estimate_items ──< sales_document_lines (estimate_id)
v_customer_balance · v_supplier_balance   (vistas de saldo)
```

## Pruebas
`pytest` ejecuta las unitarias; con `TAPICERIA_TEST_PASSWORD` definido añade las de integración contra la base
`tapiceria_test` (¡se vacía en cada ejecución!). Cubren cálculo de IVA, stock, numeración sin huecos,
atomicidad con rollback, concurrencia, copia y restauración reales con `mariadb-dump`.

## Ampliación hacia la versión 2.0
Las fases 1 y 2, la contabilidad y la tesorería de la fase 3 y los presupuestos, los rollos, los muebles, las órdenes de trabajo y la rentabilidad de la fase 4 ya están programados. El resto es diseño.

Los códigos remiten a [los requisitos](proyecto/REQUISITOS.md). Los nombres de tablas y servicios son los que deben
usar los módulos nuevos; si uno cambia, se corrige aquí en el mismo PR.

### Decisiones
| Decisión | Motivo | Consecuencia |
|---|---|---|
| **MariaDB**, no SQLite (22/12/2026) | Todo lo construido la usa, tiene decimales exactos y admite varios equipos | Hay que instalar un servidor; el instalador debe ayudar (ENT-02) |
| **Migraciones propias en SQL numerado**, sin Alembic | El proyecto no usa ORM; evita una dependencia | MariaDB confirma cada cambio de estructura al instante, así que una migración no se puede deshacer con rollback: siempre se hace antes una copia (NUC-02) |
| **Fotos y adjuntos dentro de la base** | Funcionan en red y entran solos en la copia | Las imágenes se reducen a 1600 px de lado mayor; se vigila el tamaño de las copias |
| **Libros registro antes que asientos** | Bastan en estimación directa simplificada | Los asientos se generan de los mismos documentos y no se teclean dos veces |
| **Parámetros fiscales con vigencia** | Los porcentajes y umbrales cambian de un año a otro | Nunca se leen de una constante, sino por fecha |

### Módulos nuevos
| Módulo | Servicio | Tablas nuevas | Usa | Fase |
|---|---|---|---|---|
| Migraciones | `migrations` (en `tools/`) | `schema_version` | `backup` | 1 |
| Empresa | `company` | `company_logo`; usa `settings` | | 1 |
| Facturación | `sales` (ampliado), `billing` | `invoice_parties`, `billing_records`, `billing_chain` | `company` | 2 |
| Gastos | `expenses` | `supplier_invoices`, `supplier_invoice_lines`, `supplier_invoice_orders`, `expense_categories`, `fixed_assets` | `purchases` | 2 |
| Adjuntos | `attachments` | `attachments` | | 2 |
| Contabilidad | `ledger` | `accounts`, `journal_entries`, `journal_lines`, `fiscal_periods` | `sales`, `expenses`, `payments` | 3 |
| Fiscal | `taxes` | `tax_parameters` | `sales`, `expenses` | 3 |
| Tesorería | `treasury` | `bank_accounts`, `bank_transactions`; con las remesas, `sepa_mandates` | `accounting`, `ledger` | 3 |
| Presupuestos | `estimates` | `piece_types`, `estimate_items`, `estimate_components` | `sales`, `catalog` | 4 |
| Rollos y retales | `inventory` (ampliado) | `stock_lots`, `stock_reservations` | `estimates` | 4 |
| Muebles | `furniture` | `furniture_items` | `parties`, `attachments` | 4 |
| Órdenes de trabajo | `work_orders` | `work_orders`, `work_order_stages`, `work_time_entries`, `work_order_materials` | `sales`, `inventory`, `furniture` | 4 |

### Contratos entre módulos
Un módulo usa a otro a través de estas funciones y nunca escribe en sus tablas. Las que reciben `uow` se ejecutan
dentro de la transacción de quien llama, igual que hoy `apply_movement`.

```python
# Migraciones: cada db/migrations/NNNN_tema.sql se aplica una vez y en orden.
pending(conn) -> list[Migration]
migrate(database, backups, actor) -> list[Migration]     # copia previa; si falla, restaura
run_protected(actor, work, what)                         # BackupService: lo mismo para cualquier operación

# Empresa y facturación
get_company(uow) -> Company                              # nombre fiscal, NIF, domicilio…
freeze_parties(uow, document_id, issuer, customer)       # al emitir: copia emisor y cliente
append_billing_record(uow, doc, issuer, kind, now) -> str    # kind: alta | anulacion; devuelve la huella
rectify(actor, invoice_id, reason, quantities, restock) -> int   # quantities: {id de línea: cantidad}; None = todo
issue_advance(actor, order_id, pct, method, remember) -> SalesDocument   # method: registra el cobro; remember: fija el %
options(actor, doc_id) -> (acciones, paso siguiente)      # lo que admite el documento y permite el rol
for_pdf(actor, doc_id) -> (SalesDocument, cabecera)      # lo emitido, con sus datos fijos

# Contabilidad
collect(uow, actor, payment, today) -> int               # cobro; pay(...) para un pago
insert_manual(uow, actor, entry, today) -> int           # asiento manual
ensure_open(uow, *dates)                                 # error si alguna fecha está en un periodo cerrado

# Fiscal: cálculo puro, sin base de datos; `params` ya viene resuelto para la fecha
get_param(uow, key, on_date) -> Decimal
model_303(output_vat, input_vat, params) -> Model303
model_130(income, expenses, previous_payments, params) -> Model130

# Inventario
apply_movement(uow, user_id, product_id, tipo, cantidad, ..., lot_id=None, new_lot=None)
reserve_order(uow, order) / release_order(uow, order_id)     # al emitir el pedido / al facturarlo o anularlo
check_reserved(uow, product, cantidad, order_id)             # ReservedStockError si gasta lo de otro pedido

cut_from_lot(uow, actor, lot_id, cut, reason, use_reserved, order_id, ref_type, ref_id) -> CutResult

# Órdenes de trabajo: las llama Ventas
open_work_orders(uow, order) / cancel_work_orders(uow, order_id, now)    # al emitir el pedido / al anularlo
uow.work.already_out(order_id) -> {producto: cantidad}       # lo que la factura ya no debe sacar

# Tapicería: cálculo puro
store_estimates(uow, lines, current) -> list[DocLine]     # al guardar un borrador
fabric_length(pieces, usable_width, pattern_repeat) -> Decimal   # metros
price_from_margin(cost, margin_pct) -> Decimal
```

### Reglas nuevas
- **Datos fijos al emitir** (FAC-02): el PDF de una factura emitida se genera desde `invoice_parties`, no desde la
  ficha del cliente. El logotipo no se fija. Las facturas emitidas con versiones anteriores a la 1.2.0 se copian con los datos actuales durante la migración y quedan
  marcadas como «reconstruidas», porque los originales no se guardaron; no entran en la cadena de huellas.
- **Factura completa o simplificada** (FAC-03): `fiscal_type` es F1, F2, R1 o R5. Una y otra van en series separadas
  (`F`/`FS`, `R`/`RS`), como exige el [RD 1619/2012, art. 7.1.a](https://www.boe.es/eli/es/rd/2012/11/30/1619). El límite
  de 400 € se compara con el pedido entero, no con cada adelanto.
- **Rectificativas** (FAC-04): cada línea guarda en `source_line_id` la que rectifica. Su importe es la diferencia entre
  acumulados, así que la suma de parciales coincide al céntimo. Se guardan en positivo y restan en informes, PDF y registro.
- **Adelantos** (FAC-06): el adelanto es una factura de la serie normal, vinculada al pedido y sin movimiento de
  existencias. La factura final lleva una línea negativa por cada tipo de IVA ya facturado, con `advance_id`. El servicio
  las recalcula al guardar y al emitir. Un adelanto ya descontado no se rectifica antes que su factura final.
- **Huella encadenada** (FAC-07): se calcula en la misma transacción que asigna el número, con la fila de
  `billing_chain` bloqueada, y es siempre lo último de la transacción. El repositorio no tiene funciones para modificar ni
  borrar registros. No se quita el permiso en MariaDB porque restaurar una copia lo necesita: un cambio hecho por fuera se
  detecta, no se impide.
- **El material sale una sola vez** (OT-03): `work_order_materials` guarda qué parte de lo gastado cubría la reserva de los
  trabajos (`from_shop`) y cuál la de una línea de venta (`from_line`). Al facturar, a cada producto se le resta su
  `from_line`. Si el pedido presupuestó ese material dentro de un trabajo, lo gastado es del trabajo y la línea de venta sale
  entera. Orden de bloqueo: pedido, orden de trabajo y producto.
- **Rollos** (INV-01): con `products.by_roll`, `products.stock` sigue siendo el total y `stock_lots` lo reparte.
  `apply_movement` actualiza los dos en la misma transacción. Una entrada crea un rollo; una salida sin rollo indicado sale
  del más pequeño que la cubra. Los rollos solo se cambian con la fila de su producto bloqueada.
- **Retales** (INV-02): `length_m` es el largo real y `quantity`, los metros que cuenta: ancho × largo del retal entre el
  ancho del rollo. Guardar un retal o dividir un rollo no cambia las existencias; lo gastado y la merma, sí.
- **Reservas** (INV-03): `stock_reservations.on_invoice` separa lo que sale al facturar (línea con producto) de lo que se
  gasta en el taller (trabajo de tapicería). Lo que gasta una orden de trabajo se descuenta de la reserva de su pedido.
  Disponible = existencias − reservado. Un material presupuestado en otra unidad que la de su producto no se reserva.
- **Pagos a proveedores**: se debe lo facturado, más lo recibido en pedidos sin factura registrada. Un pago se imputa a
  la factura o, si aún no ha llegado, al pedido; al registrarla, los pagos del pedido pasan a contar en ella. Si un pedido
  está en varias facturas, sus pagos anteriores cuentan en la primera.
- **Facturas recibidas** (GAS-01 a GAS-03): se corrigen con registro del cambio o se anulan con motivo; no se borran. La
  clave única `(proveedor, año, número normalizado)` impide duplicados. Orden de bloqueo: proveedor, factura, pedidos y pagos.
- **Porcentajes deducibles** (GAS-02): se copian de la categoría a la línea, así que cambiarlos no altera lo registrado. El
  IVA no deducible suma al coste. Un recibo sin factura no deduce IVA. La fecha de registro decide el periodo.
- **Adjuntos** (GAS-04): se identifica el tipo por el contenido (PDF, JPG o PNG). Máximo 5 MB, porque al restaurar cada
  fichero viaja en una sola orden y MariaDB admite 16 MB de fábrica.
- **Asientos** (CON-02): los de un periodo abierto no se guardan: `LedgerService` los calcula de facturas, gastos, cobros,
  pagos y bienes de inversión, así que no pueden descuadrarse de ellos. `journal_entries` tiene los manuales y, de los
  periodos cerrados, todos.
- **Cierre** (CON-03): guarda los asientos numerados. Desde entonces, `ensure_open` rechaza cualquier fecha de ese periodo:
  debe llamarlo **todo servicio nuevo que registre, corrija o anule algo con efecto contable**. Comparte un bloqueo con el
  cierre, que espera a que terminen los demás. No se puede saltar un final de año, porque diciembre lleva la regularización.
  Solo un administrador reabre, de uno en uno y con motivo.
- **Conciliación** (TES-01): `payments.bank_transaction_id` enlaza uno o varios cobros o pagos con un movimiento, y siempre
  suman su importe. Un cobro conciliado no se anula sin deshacer antes la conciliación. Lo que no es de un cliente ni de un
  proveedor genera un asiento manual. La huella del movimiento impide importarlo dos veces.
- **Cálculo de tapicería** (PRE): cada trabajo es una línea del documento con `estimate_id`. El servicio recalcula el precio
  desde el cálculo y no acepta el que llegue. Un cálculo guardado no se modifica: al editar se guarda otro, porque el
  presupuesto, el pedido y la factura comparten el mismo. Los materiales guardan el coste del día. El coste y el margen no
  llegan al PDF, que solo lee las líneas.
- **Muebles** (MUE): `sales_document_lines.furniture_id` une el trabajo con el mueble y pasa del presupuesto al pedido y a la
  factura. El mueble debe ser del cliente del documento. Las fotos son adjuntos con `label` «antes» o «despues».
- **Órdenes de trabajo** (OT): hay una por línea de pedido con cálculo o con mueble. La fase actual es la primera sin terminar
  ni omitir. Cada persona tiene un contador como máximo; `minutes` vacío es que está en marcha. Lo anotado o corregido a mano
  lleva motivo y queda en el registro de cambios. El material guarda el coste del día para la rentabilidad (INF-01).
- **Rentabilidad** (INF-01): `WorkOrdersRepository.profits` da, por trabajo entregado, el importe de su línea del pedido, el
  material gastado al coste del día y los minutos. Si la línea vende un producto, suma el coste actual de lo que sale al
  facturar. Si lo facturado, menos lo rectificado, no coincide con el pedido, el informe lo avisa y no reparte la diferencia.
- **Adelantos en los libros**: van a la cuenta 438 y pasan a ingresos con la factura final.

### Permisos nuevos
| Permiso | Administrador | Vendedor | Almacén | Contabilidad |
|---|---|---|---|---|
| `empresa.editar`, `sistema.migrar` | Sí | | | |
| `gastos.ver`, `gastos.editar` | Sí | | | Sí |
| `fiscal.ver`, `tesoreria.editar`, `asientos.editar` | Sí | | | Sí |
| `contabilidad.reabrir` | Sí | | | |
| `trabajos.ver` | Sí | Sí | Sí | |
| `trabajos.editar` | Sí | Sí | Sí | |
| `presupuestos.ver_margen` | Sí | Sí | | Sí |

Quien trabaja en solitario usa el rol de administrador y no nota estos permisos.

### Orden de las migraciones
`0001` esquema de la 1.0.0 (se marca como aplicada en las bases existentes) · `0002` empresa y registro de cambios ·
`0003` facturación (datos fijos, adelantos, rectificativas y huella) · `0004` gastos y adjuntos · `0005` datos de pago y fecha de entrega · `0006` contabilidad · `0007` tesorería ·
`0008` presupuestos de tapicería · `0009` rollos y reservas · `0010` muebles · `0011` órdenes de trabajo · `0012` reglas de datos que también vigila la base ·
después, sin número todavía: parámetros fiscales.
