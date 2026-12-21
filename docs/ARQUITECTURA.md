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
db/setup_db.sql               crea BD y usuario (una vez, como root)
docs/                         INSTALACION.md · LICENCIAS.md · ARQUITECTURA.md
packaging/                    tapiceria.spec (PyInstaller) · build.ps1 / build.sh · licencias · icono
src/tapiceria/
├─ main.py · cli.py           aplicación de escritorio · TapiceriaERP-Admin (init-db, check, backup)
├─ core/                      config, db (conexión + UnitOfWork), errors, models, permissions, security
├─ domain/                    tax, validators, party, product, stock, sales, purchases, accounting, reports
├─ repositories/              users, audit, parties, products, stock, sales, purchases, payments, backups
├─ services/                  auth, parties, catalog, inventory, sales, purchases, accounting, reports, backup
├─ reports/                   document_pdf (facturas) · pdf_report · excel_report (informes)
├─ tools/init_db.py           instalación inicial
└─ ui/                        login, main_window, users/parties/products/inventory/sales/purchases/
                              accounting/reports/backup _view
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
| 9 | Copias de seguridad | `backup` | mariadb-dump verificado, restauración con copia previa y recuperación |

## Reglas que garantiza el diseño
- **Facturas sin huecos**: el borrador no tiene número. Al emitir, la fila de la serie se bloquea y se incrementa en la
  *misma transacción* que el stock y el estado del pedido; si algo falla, el contador también se deshace.
  Clave única `(tipo, serie, año, número)`; orden cronológico obligatorio; facturas emitidas inmutables
  (se corrigen con rectificativa).
- **Stock atómico**: bloqueo de la fila del producto (`FOR UPDATE`) y orden fijo de bloqueo para evitar interbloqueos.
  Probado con hilos concurrentes: nunca hay sobreventa.
- **Dinero** en `DECIMAL(12,2)`/`Decimal`; redondeo ROUND_HALF_UP por línea; el total es la suma de líneas redondeadas.
- **Sin borrados** de datos con histórico: baja lógica (`active`) o anulación con motivo.
- **Auditoría** en `audit_log` de las operaciones importantes (quién, qué, cuándo).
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
number_series (serie, año, último número) · settings · backups_log
v_customer_balance · v_supplier_balance   (vistas de saldo)
```

## Pruebas
`pytest` ejecuta las unitarias; con `TAPICERIA_TEST_PASSWORD` definido añade las de integración contra la base
`tapiceria_test` (¡se vacía en cada ejecución!). Cubren cálculo de IVA, stock, numeración sin huecos,
atomicidad con rollback, concurrencia, copia y restauración reales con `mariadb-dump`.
