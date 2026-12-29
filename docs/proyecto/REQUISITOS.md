# Requisitos y criterios de aceptación

Estado: **aprobados el 22/12/2026**.

Cada requisito tiene un código que se cita en las ramas, las pruebas y los PR. «Propuesto» señala un valor elegido
como punto de partida que se confirma con el uso real del taller. Los requisitos de los módulos ya terminados en la
versión 1.0.0 no se repiten: los cubren sus pruebas.

## Preguntas abiertas

| Código | Pregunta | Afecta a | Supuesto mientras tanto |
|---|---|---|---|
| P-01 | ¿Estimación directa simplificada o normal? (gestoría) | CON | Simplificada: primero los libros registro |
| P-02 | ¿IVA trimestral o régimen anual desde 2027? (gestoría) | FIS | Trimestral |
| P-06 | ¿Se cobra a clientes con recibo domiciliado? | TES | No; las remesas SEPA quedan al final |

### Respondidas
| Código | Respuesta | Fecha |
|---|---|---|
| P-03 | La mano de obra se cobra por pieza | 22/12/2026 |
| P-04 | Se cobra un adelanto del 60 % al aceptar el encargo y el resto después | 22/12/2026 |
| P-05 | La tela la pone siempre el taller | 22/12/2026 |
| P-07 | Un ordenador, con posibilidad de añadir más | 22/12/2026 |

## Fase 1. Núcleo de datos y seguridad

| Código | Requisito | Se acepta cuando |
|---|---|---|
| NUC-01 | Migraciones numeradas del esquema | Una base 1.0.0 con datos se actualiza y conserva todas sus filas e importes; ejecutarlo dos veces no cambia nada |
| NUC-02 | Copia previa a cada migración | Si una migración falla, la base vuelve al estado anterior y la aplicación explica qué ha pasado |
| NUC-03 | Aviso de versión | Con un esquema más nuevo o más antiguo que el programa, no se puede trabajar y se indica cómo resolverlo |
| NUC-04 | Pantalla de datos de la empresa | El administrador guarda nombre fiscal, NIF válido, domicilio, teléfono, correo y logotipo, y aparecen en el siguiente PDF |
| SEG-01 | Copias cifradas | Una copia cifrada no se puede leer sin la clave, y con ella se restaura en otro equipo |
| SEG-02 | Clave de recuperación | Al activar el cifrado se obliga a guardar la clave fuera del equipo; se avisa de que sin ella la copia es irrecuperable |
| SEG-03 | Cifrado de datos sensibles | El IBAN se guarda cifrado y solo se muestra completo a quien tiene permiso |
| SEG-04 | Registro de cambios | Los cambios de datos fiscales, precios e importes guardan quién, cuándo, valor anterior y nuevo |
| CAL-01 | Pruebas automáticas en cada PR | Un PR con una prueba fallida queda marcado en rojo; se ejecutan también las de integración con MariaDB |

## Fase 2. Facturación y gastos

| Código | Requisito | Se acepta cuando |
|---|---|---|
| FAC-01 | Factura completa | El PDF incluye número, fecha, nombre, NIF y domicilio de emisor y cliente, base, tipo y cuota por cada tipo de IVA |
| FAC-02 | Datos fijos al emitir | Tras cambiar la ficha del cliente o de la empresa, una factura emitida antes sale con los datos originales |
| FAC-03 | Control antes de emitir | No se emite una factura si faltan datos fiscales obligatorios, y se dice cuáles |
| FAC-04 | Rectificativa parcial | Una factura de 3 sillas se rectifica por 1; la suma de rectificativas nunca supera lo facturado |
| FAC-05 | Rectificativa sin devolución de material | Al rectificar se elige si el material vuelve al almacén |
| FAC-06 | Adelantos | Al cobrar el adelanto se emite su factura con IVA, y la factura final lo descuenta sin duplicar base ni cuota (ejemplo D). El programa propone el 60 % del total con IVA; el porcentaje se cambia en los ajustes y en cada encargo |
| FAC-07 | Registro de facturación encadenado | Cada factura y anulación genera un registro con huella SHA-256 que incluye la anterior; alterar uno se detecta |
| FAC-08 | Preparación para Veri\*Factu | La huella coincide con los ejemplos oficiales de la Agencia Tributaria y el PDF reserva sitio para el QR |
| FAC-09 | Datos de pago y entrega | El PDF lleva el IBAN, las condiciones de pago, la web y, si no coincide con la de la factura, la fecha de entrega; una factura emitida conserva los que tenía |
| GAS-01 | Facturas recibidas | Se registra número del proveedor, fecha, bases y cuotas por tipo, y se vincula a cero, uno o varios pedidos |
| GAS-02 | Gastos sin pedido | Se registran luz, alquiler, seguros o cuota de autónomos con su categoría y su porcentaje deducible |
| GAS-03 | Sin duplicados | No se admite dos veces el mismo número de factura del mismo proveedor en el mismo año |
| GAS-04 | Documento adjunto | Se guarda el PDF o la foto de la factura, se abre desde su ficha y entra en la copia de seguridad |
| GAS-05 | Bienes de inversión | Una máquina se marca como inversión con su fecha, su valor y su porcentaje anual de amortización |
| COM-01 | Comparación de precios | Para un material se ven los precios por proveedor con su fecha, del más barato al más caro |

## Fase 3. Contabilidad, fiscalidad y tesorería

| Código | Requisito | Se acepta cuando |
|---|---|---|
| CON-01 | Libros registro | Ventas e ingresos, compras y gastos, y bienes de inversión se exportan a Excel y cuadran con sus documentos |
| CON-02 | Plan contable y asientos | Cada venta, compra, cobro y pago genera un asiento con debe igual a haber |
| CON-03 | Diario, mayor y cierre | El balance de sumas y saldos cuadra; un periodo cerrado no admite cambios |
| FIS-01 | Parámetros por fecha | Cambiar un porcentaje desde una fecha no altera los periodos anteriores |
| FIS-02 | Resumen para el 303 | Un trimestre real coincide al céntimo con el cálculo de la gestoría |
| FIS-03 | Resumen para el 130 | Acumula desde enero y descuenta los pagos anteriores; coincide con el cálculo de la gestoría |
| FIS-04 | Resumen anual (390) | La suma de los cuatro trimestres coincide con el total anual |
| FIS-05 | Operaciones con terceros (347) | Lista a quienes superan 3.005,06 € al año, IVA incluido, con su desglose trimestral |
| FIS-06 | Calendario | Avisa 15 días antes de cada plazo (propuesto) |
| FIS-07 | Retenciones (111 y 115) | Solo aparecen si se ha registrado alguna factura con retención |
| TES-01 | Conciliación | Se importa el extracto del banco y se propone el cobro o pago que coincide en importe y fecha; confirma la persona |
| TES-02 | Previsión | Se ven cobros y pagos previstos a 30, 60 y 90 días (propuesto) |
| TES-03 | Remesas SEPA | El fichero se valida contra el esquema oficial y el banco lo acepta |

El ERP calcula los importes. La presentación de los modelos la hace la persona titular o su gestoría.

## Fase 4. Operativa de tapicería

| Código | Requisito | Se acepta cuando |
|---|---|---|
| PRE-01 | Metros de tela | Calcula los metros a partir de las piezas, el ancho útil y la repetición del dibujo (ejemplo A) |
| PRE-02 | Espuma | Calcula el coste con las medidas, la densidad y el precio por kilo o por plancha (ejemplo B) |
| PRE-03 | Mano de obra y herrajes | Cada tipo de pieza tiene su precio de mano de obra, que se puede ajustar en el presupuesto; los herrajes se suman por unidad |
| PRE-04 | Margen | Muestra coste, margen y precio (ejemplo C); el PDF del cliente nunca enseña el coste ni el margen |
| PRE-05 | Seguimiento | Lista los presupuestos sin respuesta desde hace más de 15 días (ajustable) |
| INV-01 | Rollos y lotes | Cada rollo tiene tela, lote, ancho, metros y ubicación; la suma de rollos es la existencia de la tela |
| INV-02 | Retales | Al cortar, el sobrante se guarda como retal con sus medidas o se descarta como merma |
| INV-03 | Reserva | Un encargo aceptado reserva tela; lo reservado no aparece como disponible |
| OT-01 | Fases | Recepción, desmontaje, estructura, espumado, tapizado, acabado y entrega; se puede omitir alguna con motivo |
| OT-02 | Tiempos | Sirven para conocer el coste real, no para calcular el precio. Se inicia y se detiene un contador por fase, y se corrige a mano dejando constancia |
| OT-03 | Consumos | El material gastado se descuenta de las existencias una sola vez, aunque después se facture |
| OT-04 | Tablero | Se ven los encargos por fase y los que superan su fecha prometida |
| MUE-01 | Ficha del mueble | Cada mueble pertenece a un cliente y muestra sus trabajos anteriores |
| MUE-02 | Fotos | Se guardan fotos de antes y después, se ven en la ficha y entran en la copia de seguridad |
| INF-01 | Rentabilidad | Por encargo y por tipo de trabajo: ingreso, material real, horas reales y margen |

### Ejemplos de cálculo

Los importes no llevan IVA, salvo en el ejemplo D. Son casos inventados que se sustituirán por encargos reales.

**A. Tela con dibujo.** Una silla necesita 2 piezas de 60 cm de alto y 65 cm de ancho, márgenes de costura incluidos.
La tela tiene 140 cm de ancho útil y el dibujo se repite cada 32 cm.
- Caben 2 piezas a lo ancho (2 × 65 = 130 cm), así que una silla ocupa 1 fila.
- Cada fila se redondea a repeticiones completas: 60 / 32 = 1,875, es decir, 2 repeticiones o 64 cm.
- Para 6 sillas: 6 filas × 64 cm = **3,84 m**. Sin dibujo serían 6 × 60 cm = 3,60 m.

**B. Espuma por densidad.** Un asiento de 50 × 50 × 8 cm con espuma de 30 kg/m³ a 9,00 €/kg.
- Volumen: 0,50 × 0,50 × 0,08 = 0,02 m³. Peso: 0,02 × 30 = 0,6 kg.
- Coste: 0,6 × 9,00 = **5,40 €** por asiento, y 32,40 € por 6 asientos.

**C. Margen sobre el precio.** Un encargo cuesta 300,00 € y se busca un margen del 40 % sobre el precio de venta.
- Precio: 300,00 / (1 − 0,40) = **500,00 €**. El margen es de 200,00 €.
- Son 300,00 € de materiales. La mano de obra por pieza es lo que se cobra al cliente: se suma después, sin margen.
- No es lo mismo que recargar un 40 % sobre el coste, que daría 420,00 €. El programa muestra siempre cuál usa.

**D. Adelanto del 60 %.** Un encargo de 500,00 € más 21 % de IVA suma 605,00 €.
- Factura del adelanto: 605,00 × 60 % = **363,00 €**, con base 300,00 € e IVA 63,00 €.
- Factura final: base 500,00 − 300,00 = 200,00 €, IVA 105,00 − 63,00 = 42,00 €, a pagar **242,00 €**.
- Las dos facturas suman 605,00 €. El IVA del adelanto corresponde al trimestre en que se cobra.
- Normativa: el IVA se devenga [al cobrar el anticipo](https://sede.agenciatributaria.gob.es/Sede/iva/calculo-iva-repercutido-clientes/que-momento-tengo-que-repercutir-iva.html)
  y hay que [expedir factura](https://sede.agenciatributaria.gob.es/Sede/iva/facturacion-registro/facturacion-iva/obligacion-facturar.html).

## Fase 5. Entrega de la versión 2.0

| Código | Requisito | Se acepta cuando |
|---|---|---|
| ENT-01 | Actualización | El instalador actualiza una 1.0.0 en uso, migra la base y conserva configuración y copias |
| ENT-02 | Instalación en un equipo limpio | Una persona sin conocimientos técnicos deja el ERP funcionando solo con el manual, MariaDB incluida |
| ENT-03 | Manual de usuario | Cada tarea habitual tiene sus pasos: presupuestar, facturar, cobrar, registrar un gasto y restaurar una copia |
| INT-01 | Uso con teclado | Un presupuesto de 5 líneas se crea sin tocar el ratón |
| INT-02 | Lectura | Todo texto y todo resalte tiene un contraste de al menos 4,5 a 1. El programa se abre en claro aunque Windows esté en oscuro, y la interfaz está entera en español |
| INT-03 | Inicio | Cada cifra coincide con la lista que abre, cada rol ve solo lo que su permiso permite y todo cabe en una ventana de 1100 × 700 |

## Fase 6. Asistentes (opcional)

| Código | Requisito | Se acepta cuando |
|---|---|---|
| ASI-01 | Solo lectura | El asistente de consultas no puede modificar datos: usa un usuario de base de datos sin permiso de escritura |
| ASI-02 | Confirmación | Un borrador creado por un asistente no se emite ni se envía sin que lo confirme una persona |
| ASI-03 | Privacidad y coste | Antes de activarlo se muestra qué datos salen del equipo y cuánto puede costar; viene desactivado |

## Fuera de alcance

Nóminas, tela aportada por el cliente, tienda en línea, presentación automática de impuestos y aplicación móvil.
