# Tapicería ERP — Arquitectura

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
├─ domain/                    tax, validators, party, product, stock, sales, purchases, accounting, reports, company, changes
├─ repositories/              users, audit, company, parties, products, stock, sales, purchases, payments, backups
├─ services/                  auth, parties, catalog, inventory, sales, purchases, accounting, reports, backup, company
├─ reports/                   document_pdf (facturas) · pdf_report · excel_report (informes)
├─ tools/                     init_db (instalación inicial) · migrations
└─ ui/                        login, main_window, users/parties/products/inventory/sales/purchases/
                              accounting/reports/backup/company _view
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
| 5 | Ventas y facturación | `sales` | presupuesto → pedido → factura; rectificativas; numeración sin huecos |
| 6 | Compras | `purchases` | pedido → recepción parcial/total; recepción atómica con stock y coste |
| 7 | Contabilidad | `accounting` | cobros/pagos imputados sin exceder lo pendiente; anulación con motivo; extractos |
| 8 | Informes | `reports` | un `Report` neutro → PDF (ReportLab) y Excel (openpyxl) |
| 9 | Copias de seguridad | `backup` | mariadb-dump verificado, restauración con copia previa y recuperación; cifrado opcional |
| 10 | Empresa | `company` | datos fiscales y logotipo; `get_company(uow)` los da a los documentos |
| 11 | Migraciones | `tools/migrations` | cada fichero se aplica una vez, con copia previa y vuelta atrás |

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
   └──< payments (cobro: customer_id · pago: supplier_id, exactamente uno)
number_series (serie, año, último número) · settings · company_logo · schema_version · backups_log
v_customer_balance · v_supplier_balance   (vistas de saldo)
```

## Pruebas
`pytest` ejecuta las unitarias; con `TAPICERIA_TEST_PASSWORD` definido añade las de integración contra la base
`tapiceria_test` (¡se vacía en cada ejecución!). Cubren cálculo de IVA, stock, numeración sin huecos,
atomicidad con rollback, concurrencia, copia y restauración reales con `mariadb-dump`.

## Ampliación hacia la versión 2.0
La fase 1 (migraciones y empresa) ya está programada. El resto es diseño.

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
| Facturación | `sales` (ampliado) | `invoice_parties`, `billing_records` | `company` | 2 |
| Gastos | `expenses` | `supplier_invoices`, `supplier_invoice_lines`, `supplier_invoice_orders`, `expense_categories`, `fixed_assets` | `purchases` | 2 |
| Adjuntos | `attachments` | `attachments` | | 2 |
| Contabilidad | `ledger` | `accounts`, `journal_entries`, `journal_lines`, `fiscal_periods` | `sales`, `expenses`, `payments` | 3 |
| Fiscal | `taxes` | `tax_parameters` | `sales`, `expenses` | 3 |
| Tesorería | `treasury` | `bank_accounts`, `bank_transactions`, `sepa_mandates` | `payments` | 3 |
| Presupuestos | `estimates` | `estimate_items` | `sales`, `catalog` | 4 |
| Rollos y retales | `inventory` (ampliado) | `stock_lots`, `stock_reservations` | | 4 |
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
freeze_parties(uow, document_id)                         # al emitir: copia emisor y cliente
append_billing_record(uow, document_id, kind) -> str     # kind: alta | anulacion; devuelve la huella
rectify(actor, invoice_id, lines, reason, restock) -> int    # lines: {id de línea: cantidad}

# Gastos
vat_deductible(uow, date_from, date_to) -> list[(tipo, base, cuota)]

# Fiscal: cálculo puro, sin base de datos; `params` ya viene resuelto para la fecha
get_param(uow, key, on_date) -> Decimal
model_303(output_vat, input_vat, params) -> Model303
model_130(income, expenses, previous_payments, params) -> Model130

# Inventario
apply_movement(uow, user_id, product_id, tipo, cantidad, ..., lot_id=None)
reserve(uow, product_id, cantidad, work_order_id) / release(uow, work_order_id)

# Tapicería: cálculo puro
fabric_length(pieces, usable_width, pattern_repeat) -> Decimal   # metros
foam_cost(length, width, thickness, density, price_per_kg) -> Decimal
price_from_margin(cost, margin_pct) -> Decimal
```

### Reglas nuevas
- **Datos fijos al emitir** (FAC-02): el PDF de una factura emitida se genera desde `invoice_parties`, no desde la
  ficha del cliente. Las facturas emitidas con la 1.0.0 se copian con los datos actuales durante la migración y quedan
  marcadas como «reconstruidas», porque los originales no se guardaron.
- **Adelantos** (FAC-06): el adelanto es una factura de la serie normal, vinculada al pedido y sin movimiento de
  existencias. La factura final lleva una línea negativa por cada tipo de IVA ya facturado.
- **Huella encadenada** (FAC-07): se calcula en la misma transacción que asigna el número, con la última huella
  bloqueada. `billing_records` solo admite altas: el usuario de la aplicación no tendrá permiso para modificar ni borrar.
- **El material sale una sola vez** (OT-03): si una factura procede de una orden de trabajo, su emisión no mueve las
  existencias de las líneas que esa orden ya consumió.
- **Rollos** (INV-01): `products.stock` sigue siendo el total y `stock_lots` lo reparte. `apply_movement` actualiza los
  dos en la misma transacción.
- **Pagos a proveedores**: hoy se imputan al pedido; desde la fase 2 se imputan a la factura recibida. La migración
  crea una factura «pendiente de completar» por cada pedido con referencia de factura.
- **Asientos** (CON-02): se generan a partir de los documentos y guardan su origen. Un periodo cerrado los bloquea.

### Permisos nuevos
| Permiso | Administrador | Vendedor | Almacén | Contabilidad |
|---|---|---|---|---|
| `empresa.editar`, `sistema.migrar` | Sí | | | |
| `gastos.ver`, `gastos.editar` | Sí | | | Sí |
| `fiscal.ver`, `tesoreria.editar`, `asientos.editar` | Sí | | | Sí |
| `trabajos.ver` | Sí | Sí | Sí | |
| `trabajos.editar` | Sí | Sí | Sí | |
| `presupuestos.ver_margen` | Sí | Sí | | Sí |

Quien trabaja en solitario usa el rol de administrador y no nota estos permisos.

### Orden de las migraciones
`0001` esquema de la 1.0.0 (se marca como aplicada en las bases existentes) · `0002` empresa y registro de cambios ·
`0003` datos fijos y huella · `0004` gastos y adjuntos · `0005` parámetros fiscales y contabilidad · `0006` tesorería ·
`0007` rollos y reservas · `0008` muebles y órdenes de trabajo · `0009` presupuestos de tapicería.
