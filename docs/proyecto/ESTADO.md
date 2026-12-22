# Estado del proyecto

Versión publicada: **1.0.0**. Fase actual: **1, núcleo de datos y seguridad**.
La **1.1.0** está programada y pendiente de integrar, de generar su instalador en Windows y de publicar.
Se actualiza en el mismo PR que cierra o empieza una tarea.

## Avisos
- **No emitir facturas reales con la 1.0.0** ni con la 1.1.0 hasta terminar FAC-01 y FAC-02: falta el domicilio del
  cliente en el PDF y los datos del cliente no quedan fijos al emitir.
- El registro de cambios (SEG-04) se guarda en la base, pero todavía no hay una pantalla para consultarlo.

## Fases
Una fase se cierra cuando pasan todas las pruebas, no quedan fallos graves y se cumple su criterio.

| Fase | Criterio de avance | Estado |
|---|---|---|
| 0. Decisiones y requisitos | Base de datos decidida y requisitos aprobados | Cerrada el 22/12/2026 |
| 1. Núcleo de datos y seguridad | Una base 1.0.0 se actualiza sin perder datos y una copia cifrada se restaura | En revisión |
| 2. Facturación y gastos | Factura completa, inalterable y revisada por la gestoría | Por empezar |
| 3. Contabilidad, fiscalidad y tesorería | Un trimestre real coincide al céntimo con la gestoría | Por empezar |
| 4. Operativa de tapicería | Un encargo real recorre todo el programa y muestra su margen | Por empezar |
| 5. Entrega de la 2.0 | Instalar, actualizar y restaurar solo con el manual | Por empezar |
| 6. Asistentes (opcional) | Responden bien y no cambian nada sin confirmación | Por empezar |

## Tareas de la fase 1, en orden
| N.º | Tarea | Requisitos | Cambia el esquema | Estado |
|---|---|---|---|---|
| 1 | Pruebas automáticas en cada PR, con MariaDB | CAL-01 | No | En revisión |
| 2 | Migraciones, copia previa y aviso de versión | NUC-01, NUC-02, NUC-03 | Sí | En revisión |
| 3 | Pantalla de datos de la empresa | NUC-04 | Sí | En revisión |
| 4 | Registro de cambios con valor anterior y nuevo | SEG-04 | Sí | En revisión |
| 5 | Copias cifradas y clave de recuperación | SEG-01, SEG-02 | No | En revisión |
| 6 | Cifrado de datos sensibles | SEG-03 | Se aplica al crear las cuentas bancarias, en la fase 3 | Aplazada |

## Decisiones
| Fecha | Decisión |
|---|---|
| 22/12/2026 | Seguir con MariaDB; se descarta SQLite |
| 22/12/2026 | Mano de obra por pieza, tela siempre del taller y un ordenador ampliable |
| 22/12/2026 | Adelanto del 60 % al aceptar el encargo, con su propia factura |
| 22/12/2026 | La clave de cifrado se guarda en la base para copiar sin preguntar; protege los ficheros de copia, no el servidor |
| 22/12/2026 | Los gastos y las facturas recibidas van antes que la contabilidad |

Las preguntas abiertas están en [REQUISITOS.md](REQUISITOS.md#preguntas-abiertas).

## Reparto por agentes
| Agente | Se ocupa de |
|---|---|
| 1 Orquestador | Este documento y el orden de las tareas |
| 2 Requisitos | `REQUISITOS.md` |
| 3 Arquitecto | `docs/ARQUITECTURA.md` |
| 4 Base de datos | `db/`, migraciones y repositorios |
| 5 Seguridad y copias | NUC-02, SEG-01 a SEG-04 |
| 6 Pruebas | `tests/` y CAL-01 |
| 7 Revisor | Lista de revisión de `CLAUDE.md` |
| 8 Contable | CON |
| 9 Fiscal | FIS |
| 10 Facturación | FAC |
| 11 Tesorería | TES |
| 12 Presupuestos | PRE |
| 13 Inventario | INV |
| 14 Órdenes de trabajo | OT |
| 15 Clientes y muebles | MUE |
| 16 Compras | GAS, COM |
| 17 Informes | INF |
| 18 Interfaz | INT y las pantallas de cada módulo |
| 19 Empaquetado | ENT-01, ENT-02 |
| 20 Documentación | ENT-03 y el resto de `docs/` |
