# Estado del proyecto

Versión publicada: **1.0.0**. Fase actual: **4, operativa de tapicería**; de la 3 quedan los impuestos.
La **1.1.0** (fase 1), la **1.2.0** (facturación), la **1.3.0** (gastos), la **1.4.0** (diseño de factura), la **1.5.0** (contabilidad), la **1.6.0** (tesorería), la **1.7.0** (presupuestos de tapicería), la **1.8.0** (rollos y reservas), la **1.9.0** (muebles), la **1.10.0** (órdenes de trabajo), la **1.11.0** (rentabilidad), la **1.12.0** (revisión del código y reglas de datos), la **1.13.0** (aspecto nuevo, etapa 1), la **1.14.0** (la 1.12.0 unida al aspecto nuevo), la **1.15.0** (interfaz, etapa 2), la **1.15.1** (arregla la lista de movimientos, vacía desde la 1.14.0, y el error al abrir Libros contables e Informes, de la 1.15.0), la **1.16.0** (interfaz, etapa 3), la **1.17.0** (interfaz, etapa 4: Inicio) y la **1.18.0** (interfaz, etapa 5: formularios) están programadas. El instalador se genera y se prueba en GitHub; falta usarlo en el taller y publicar.
Se actualiza en el mismo PR que cierra o empieza una tarea.

## Avisos
- **No emitir facturas reales con la 1.0.0 ni con la 1.1.0.** Con la 1.2.0, antes de la primera factura real la gestoría
  debe revisar un ejemplo de cada tipo: normal, simplificada, adelanto, final y rectificativa.
- **Revisar el IVA de los productos dados de alta con la 1.0.0 a la 1.2.0.** Los formularios mostraban y guardaban 0 % en
  vez del tipo real. Corregido en la 1.3.0, pero los productos, presupuestos y pedidos ya guardados no se cambian solos.
- El registro de facturas (FAC-07) se guarda en el equipo. **No se envía nada a la Agencia Tributaria** y el PDF solo
  reserva el hueco del QR.
- Los 400 € de la factura simplificada siguen en `domain/sales.py` hasta que existan los parámetros por fecha (FIS-01).
- Los informes de IVA usan la fecha de la factura. Si la entrega cae en otro trimestre, hay que decidir con la gestoría en
  cuál se declara: queda para la fase 3 (FIS), que ya dispone de `sales_documents.operation_date`.
- **Revisar los importes escritos con punto antes de la 1.18.0.** En un Windows en español, «12.50» se guardaba como
  1.250,00. Desde la 1.18.0 el punto y la coma valen igual; lo ya guardado no se cambia solo.
- La gestoría debe revisar el plan de cuentas y la cuenta de cada categoría de gasto antes del primer cierre.
- La cuenta 400 solo recoge facturas registradas. Lo recibido en pedidos sin factura aparece en el saldo del proveedor,
  no en los libros.
- La lectura de Norma 43, Excel y CSV se ha probado con ficheros de ejemplo. Falta probarla con un extracto real del banco.
- **El material de un trabajo sale del almacén al anotarlo en su orden**, no al facturar. Lo que no se anote no se descuenta.
- El margen propuesto del 40 % es el del ejemplo C, no un dato del taller: hay que ajustarlo.
- El registro de cambios (SEG-04) se guarda en la base, pero todavía no hay una pantalla para consultarlo.

## Revisión del código (1.12.0)
Repositorios y servicios comparten una base común, se ha quitado el código muerto y los tests se han reducido a lo
delicado. La migración `0012` hace que la base rechace recepciones, repartos de trabajo, documentos y estados del banco
incoherentes. Las cifras están en [docs/revision/OPTIMIZACION.md](../revision/OPTIMIZACION.md).

Fallos conocidos y sin corregir, pendientes de decisión:
- Tras rectificar entera la factura final de un pedido con adelanto, el pedido sigue «facturado» y no se puede volver a
  facturar; una factura suelta no descuenta el adelanto.
- Cobros y pagos > Movimientos enseña solo 500 y no tiene filtro de fechas ni buscador.
- Dos equipos que editan la misma ficha a la vez: gana el último que guarda, sin avisar.
- El bloqueo al restaurar una copia no alcanza a los demás equipos.
- Una migración cortada a medias no se recupera sola.
- El límite de la factura simplificada y los tipos de IVA no tienen fecha de vigencia.
- Una factura directa puede gastar material reservado.

## Fases
Una fase se cierra cuando pasan todas las pruebas, no quedan fallos graves y se cumple su criterio.

| Fase | Criterio de avance | Estado |
|---|---|---|
| 0. Decisiones y requisitos | Base de datos decidida y requisitos aprobados | Cerrada el 22/12/2026 |
| 1. Núcleo de datos y seguridad | Una base 1.0.0 se actualiza sin perder datos y una copia cifrada se restaura | Programada; la actualización de una 1.0.0 se prueba en cada instalador nuevo |
| 2. Facturación y gastos | Factura completa, inalterable y revisada por la gestoría | Programada; falta la revisión de la gestoría |
| 3. Contabilidad, fiscalidad y tesorería | Un trimestre real coincide al céntimo con la gestoría | Contabilidad y tesorería programadas; los impuestos esperan a la gestoría |
| 4. Operativa de tapicería | Un encargo real recorre todo el programa y muestra su margen | Programada; falta pasar un encargo real |
| 5. Entrega de la 2.0 | Instalar, actualizar y restaurar solo con el manual | Por empezar |
| 6. Asistentes (opcional) | Responden bien y no cambian nada sin confirmación | Por empezar |

## Tareas de la fase 1, en orden
| N.º | Tarea | Requisitos | Cambia el esquema | Estado |
|---|---|---|---|---|
| 1 | Pruebas automáticas en cada PR, con MariaDB | CAL-01 | No | Integrada |
| 2 | Migraciones, copia previa y aviso de versión | NUC-01, NUC-02, NUC-03 | Sí | Integrada |
| 3 | Pantalla de datos de la empresa | NUC-04 | Sí | Integrada |
| 4 | Registro de cambios con valor anterior y nuevo | SEG-04 | Sí | Integrada |
| 5 | Copias cifradas y clave de recuperación | SEG-01, SEG-02 | No | Integrada |
| 6 | Cifrado de datos sensibles | SEG-03 | Se aplica al guardar IBAN de clientes, con las remesas | Aplazada |

## Tareas de la fase 2, en orden
| N.º | Tarea | Requisitos | Cambia el esquema | Estado |
|---|---|---|---|---|
| 1 | Factura completa, datos fijos y control antes de emitir | FAC-01, FAC-02, FAC-03 | Sí (`0003`) | Integrada |
| 2 | Rectificativas parciales, con o sin devolución | FAC-04, FAC-05 | Sí (`0003`) | Integrada |
| 3 | Adelantos | FAC-06 | Sí (`0003`) | Integrada |
| 4 | Registro encadenado y hueco para el QR | FAC-07, FAC-08 | Sí (`0003`) | Integrada |
| 5 | Facturas recibidas, gastos, inversiones y adjuntos | GAS-01 a GAS-05 | Sí (`0004`) | Integrada |
| 6 | Comparación de precios | COM-01 | No | Integrada |
| 7 | Diseño de los documentos, datos de pago, web y fecha de entrega | FAC-01, FAC-09 | Sí (`0005`) | Integrada |

## Tareas de la fase 3, en orden
| N.º | Tarea | Requisitos | Cambia el esquema | Estado |
|---|---|---|---|---|
| 1 | Libros registro, asientos, diario, mayor y cierre | CON-01, CON-02, CON-03 | Sí (`0006`) | Integrada |
| 2 | Conciliación con el banco y previsión de cobros y pagos | TES-01, TES-02 | Sí (`0007`) | Integrada |
| 3 | Parámetros por fecha, resúmenes de modelos y calendario | FIS-01 a FIS-07 | Sí | En espera de P-01 y P-02; lo avanzado está en la rama `feature/fase-3-impuestos` |
| 4 | Remesas SEPA e IBAN de clientes cifrado | TES-03, SEG-03 | Sí | Solo si se cobra con recibo domiciliado (P-06) |

## Tareas de la fase 4, en orden
| N.º | Tarea | Requisitos | Cambia el esquema | Estado |
|---|---|---|---|---|
| 1 | Presupuestos: tela, espuma, mano de obra, margen y seguimiento | PRE-01 a PRE-05 | Sí (`0008`) | Integrada |
| 2 | Rollos, retales y reservas | INV-01 a INV-03 | Sí (`0009`) | Integrada |
| 3 | Muebles y fotos | MUE-01, MUE-02 | Sí (`0010`) | Integrada |
| 4 | Órdenes de trabajo, tiempos, consumos y tablero | OT-01 a OT-04 | Sí (`0011`) | Integrada |
| 5 | Rentabilidad por encargo y por tipo de trabajo | INF-01 | No | Integrada |

## Interfaz nueva, en orden
Ninguna etapa cambia el esquema ni los cálculos. Cada una se revisa en Windows antes de empezar la siguiente.

| N.º | Etapa | Requisitos | Estado |
|---|---|---|---|
| 1 | Base visual y textos: colores, letras, menú por grupos, tablas y nombres | INT-02 | Integrada; falta verla en Windows |
| 2 | Ventas y Compras: paso siguiente y acciones según el documento | | Integrada; falta verla en Windows |
| 3 | Avisos de copias de seguridad y listas vacías | | Integrada; falta verla en Windows |
| 4 | Pantalla de inicio | INT-03 | Integrada; falta verla en Windows |
| 5 | Formularios | INT-01 | Programada; falta verla en Windows |
| 6 | Buscador general (opcional) | | Sin decidir |

## Decisiones
| Fecha | Decisión |
|---|---|
| 29/12/2026 | El programa se abre siempre en claro, en gris y mostaza; el modo oscuro se decide después de la etapa 5 de la interfaz |
| 29/12/2026 | La sección «Contabilidad» pasa a llamarse «Cobros y pagos»; los asientos siguen en «Libros contables» |
| 24/12/2026 | El instalador se genera en GitHub y no en el equipo del taller: así siempre sale del código integrado y se prueba antes |
| 23/12/2026 | El margen de un trabajo es su precio sin IVA menos el material real. Las horas se enseñan aparte, como margen por hora, porque no hay empleados ni un coste por hora decidido |
| 23/12/2026 | Las órdenes de trabajo se crean solas al emitir el pedido, una por trabajo; no se dan de alta a mano |
| 23/12/2026 | La tela de un encargo se corta desde su orden, no desde Inventario, para que cuente en su coste |
| 23/12/2026 | Se puede facturar antes de terminar la orden: el cobro no depende de las fases |
| 23/12/2026 | El mueble se elige en la línea del documento, así que un encargo puede llevar varios y el trabajo sale en cada ficha |
| 23/12/2026 | Un mueble con trabajos no cambia de cliente: si cambia de dueño, se abre otra ficha |
| 23/12/2026 | El material se reserva al emitir el pedido, aunque no haya bastante, para ver lo que falta comprar |
| 23/12/2026 | Gastar material reservado para otro pedido pide confirmación; facturar no, porque lo entregado hay que cobrarlo |
| 23/12/2026 | Un retal más estrecho que la tela cuenta en las existencias en proporción a su superficie |
| 23/12/2026 | La mano de obra por pieza es lo que se cobra al cliente; el margen se aplica solo a los materiales |
| 23/12/2026 | La espuma por plancha cuenta la parte de plancha gastada, no planchas enteras |
| 23/12/2026 | De las cuentas bancarias solo se guardan las cuatro últimas cifras: bastan para no equivocarse de extracto |
| 23/12/2026 | Ningún movimiento del banco se concilia solo, aunque la coincidencia sea exacta |
| 23/12/2026 | Contabilidad y tesorería avanzan sin las respuestas de la gestoría; los impuestos esperan a P-01 y P-02 |
| 23/12/2026 | Los asientos de un periodo abierto se calculan de sus documentos; al cerrarlo se guardan numerados |
| 23/12/2026 | Una sola cuenta 400 para proveedores y acreedores, y una 213 para los bienes de inversión |
| 22/12/2026 | Seguir con MariaDB; se descarta SQLite |
| 22/12/2026 | Mano de obra por pieza, tela siempre del taller y un ordenador ampliable |
| 23/12/2026 | Diseño de presupuestos, pedidos y facturas elegido: crema y mostaza, letra monoespaciada y logotipo a la izquierda |
| 23/12/2026 | El IBAN propio que se imprime en las facturas no se cifra: lo ve cualquiera que reciba una. SEG-03 se aplica a los demás |
| 22/12/2026 | Adelanto del 60 % al aceptar el encargo, con su propia factura |
| 22/12/2026 | La clave de cifrado se guarda en la base para copiar sin preguntar; protege los ficheros de copia, no el servidor |
| 22/12/2026 | Sin datos completos del cliente y hasta 400 €, la factura sale simplificada y en su propia serie (`FS`) |
| 22/12/2026 | Las facturas no se anulan: se rectifican. Por eso el registro solo recibe altas |
| 22/12/2026 | Un pedido sin factura registrada se sigue debiendo por lo recibido; no se crean facturas «pendientes de completar» |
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
