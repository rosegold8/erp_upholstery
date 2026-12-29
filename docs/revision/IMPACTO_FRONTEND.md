# Nuevo diseño de la interfaz: plan de impacto

**Propuesta sin aprobar. Este documento no cambia el programa.** Parte de la versión 1.12.0 de esta rama y de la
[propuesta visual](../propuestas-diseno/LEEME.md). Se toma como base **Muestrario**, el diseño recomendado; la elección
final sigue pendiente.

## En resumen
- **Qué se gana:** al abrir el programa se ve el taller: cada encargo con el color de su tela, su fase y su plazo.
  Es la pantalla que se enseñaría a RRHH.
- **Qué cuesta:** cambia la capa `ui/` por etapas. Facturas, impuestos, existencias y contabilidad no se tocan.
- **Qué falta en los datos:** el programa no guarda el color de la tela ni la forma del mueble. Hace falta una
  migración pequeña.
- **Por dónde empezar:** por la etapa 1. No cambia la base de datos, mejora todas las pantallas y sirve para
  cualquiera de los tres diseños.

![Muestrario, inicio](../propuestas-diseno/muestrario_inicio_qhd.png)

## Impacto por zona
| Zona | Hoy | Con el nuevo diseño | Impacto |
|---|---|---|---|
| Menú | 16 secciones en una lista | 5 grupos y un menú de ajustes | Medio |
| Inicio | No existe; se abre la primera sección permitida | Mosaico de encargos abiertos | Alto, pantalla nueva |
| Ventas | Tabla y una fila de botones | Tabla con muestra de tela y ficha lateral con la acción que toca | Alto |
| Resto de pantallas | Aspecto por defecto de Qt | Mismas funciones, con tema, letra y tablas nuevas | Bajo en cada una |
| Buscador `Ctrl+K` | No existe | Ir a una sección o a un encargo sin ratón; ayuda a cumplir INT-01 | Medio, pieza nueva |
| Servicios y repositorios | Sin consulta para Inicio | Una consulta de lectura nueva | Bajo |
| Base de datos | Sin color de tela ni forma del mueble | Dos columnas | Bajo, con migración |
| Dinero, facturas y existencias | | | Ninguno |

### Las 16 secciones, agrupadas
| Grupo | Secciones |
|---|---|
| Inicio | Mosaico (nueva) |
| Ventas | Ventas y facturación, Clientes |
| Taller | Órdenes de trabajo, Muebles |
| Almacén | Productos, Inventario, Compras, Proveedores |
| Cuentas | Gastos, Contabilidad, Tesorería, Libros contables, Informes |
| Ajustes | Datos de la empresa, Usuarios, Copias de seguridad |

## Etapas
Cada etapa es un PR que se puede integrar y usar sin la siguiente.

| Etapa | Qué incluye | Archivos principales | Base de datos |
|---|---|---|---|
| 1. Base visual | Tema y letra en un solo sitio, botones en español, importes a la derecha, columnas que no cortan nombres | `ui/theme.py` (nuevo), `widgets.py`, `main.py`, vistas con tablas o colores propios, `tapiceria.spec` | No |
| 2. Navegación | Menú agrupado, buscador `Ctrl+K`, secciones que se crean al abrirlas | `main_window.py`, `ui/palette.py` (nuevo) | No |
| 3. Inicio | Mosaico con color, forma, fase y plazo | `ui/home_view.py` y `ui/drawings.py` (nuevos), `products_view.py`, `estimate_dialog.py`, servicio y repositorio | Sí, siguiente número libre |
| 4. Ventas | Ficha lateral y acción principal según el estado | `sales_view.py`, dividido en lista y ficha | No |

El código de `docs/propuestas-diseno/demo.py` es una maqueta: sirve de referencia, no se copia entero. Los archivos
nuevos se mantienen por debajo de 900 líneas.

### Un arreglo casi gratis para la etapa 1
Quedan diálogos con «OK», «Save» o «Cancel», y las preguntas salen con «Yes». Qt ya trae su traducción
(`qtbase_es.qm`): al cargarla en `main.py` pasan a «Aceptar», «Guardar», «Cancelar» y «Sí» sin tocar cada diálogo. Está
comprobado con PySide6 6.12.1 en Linux; falta comprobar que el ejecutable de Windows incluye ese fichero.

### Datos que faltan para la etapa 3
| Dato | Propuesta | Si está vacío |
|---|---|---|
| Color de la tela | Columna en `products` | Tono neutro |
| Forma del mueble | Columna en `piece_types`, elegida de una lista | Dibujo genérico |

El color de un encargo sale de la tela de su presupuesto. Si lleva varias, se usa la de más metros. Un encargo sin
presupuesto de tapicería sale en tono neutro.

## Permisos: lo que el diseño no puede enseñar
En la maqueta el tamaño de cada muestra depende del importe. Con los permisos actuales eso daría pistas de precios a quien
no puede ver ventas.

| Rol | Inicio |
|---|---|
| Administrador y vendedor | Mosaico con tamaño según el importe |
| Almacén | Mosaico con todas las muestras iguales y sin importes: no tiene `ventas.ver` |
| Contabilidad | Se abre Ventas: no tiene `trabajos.ver` |

El servicio decide qué datos devuelve; no basta con ocultarlos en la pantalla.

## Rendimiento
Ventana de 2560×1440 en Linux, sin tarjeta gráfica. **No es una comparación directa:** la maqueta tiene dos pantallas y no
usa base de datos; el programa carga 16 secciones. El programa se midió en la 1.11.0.

| Medida | Programa actual | Maqueta Muestrario | Límite propuesto |
|---|---:|---:|---:|
| Memoria | 149 MB | 95 MB | No superar 149 MB |
| Arranque | 1,59 s | 0,27 s | No superar 1,59 s |
| Redibujar toda la ventana | 7 ms | 31 ms | 50 ms |

- Muestrario tarda más en dibujarse que el programa actual. Se compensa redibujando solo la zona que cambia y sin
  animaciones continuas.
- Hoy se crean todas las secciones al iniciar sesión. Crearlas al abrirlas debería bajar el arranque y la memoria; no se
  ha medido cuánto.
- La letra, Familjen Grotesk, ocupa 88 KB y es libre (OFL). Al incluirla hay que añadirla a `docs/LICENCIAS.md`.
- Estos límites se tienen que medir en un equipo modesto con Windows 11 antes de cerrar la etapa 1.

## Riesgos
| Riesgo | Cómo se controla |
|---|---|
| 10 archivos de pruebas de integración usan la ventana principal o su menú y pueden fallar en la etapa 2 | Se adaptan en el mismo PR, sin quitar comprobaciones |
| La rama `feature/fase-3-impuestos` también cambia el esquema, `main_window.py` y `widgets.py` | Decidir qué va primero antes de la etapa 2; solo una rama a la vez cambia el esquema |
| Quien ya usa el programa no encuentra una sección | El buscador admite los nombres actuales y se conservan los atajos |
| Poco contraste sobre telas claras u oscuras | El texto cambia entre claro y oscuro según el color; se prueba con contraste mínimo de 4,5:1 |
| Muchos encargos abiertos no caben en el mosaico | Se enseñan los más urgentes y un acceso al resto en Taller |
| Pantallas pequeñas | Se prueba a 1280×720, QHD y UHD al 150 % |

## Cuándo se da por bueno
- [ ] Las 16 secciones se abren con cada rol y conservan sus acciones.
- [ ] Un presupuesto de 5 líneas se crea sin ratón (INT-01).
- [ ] Almacén no recibe importes desde el servicio de Inicio, y hay una prueba que lo comprueba.
- [ ] Una base 1.12.0 con datos se actualiza y se puede iniciar sesión antes de hacerlo.
- [ ] No queda ningún botón en inglés ni ningún nombre cortado sin forma de leerlo entero.
- [ ] Se cumplen los límites de rendimiento en Windows 11.
- [ ] Pasan todas las pruebas, unitarias y de integración.

## Qué hay que decidir
1. Qué diseño se aplica. Recomendación: **Muestrario**.
2. Si se aprueba la etapa 1 por separado. Recomendación: **sí**, porque sirve para los tres.
3. Si los impuestos se integran antes que la etapa 2. Recomendación: **sí, si la gestoría responde pronto**; si no, sigue
   el diseño y esa rama se adapta después.
