# Revisión del código 1.12.0: antes y después

Propuesta para quien lleva el desarrollo. «Antes» es el commit `3b0ce90` y «después», esta rama.

## En resumen
- **La base de datos se protege mejor.** Se han cerrado fallos de transacciones y la migración `0012` añade reglas.
- **Se repite menos.** Repositorios y servicios comparten una base; las pantallas, sus piezas comunes. La capa de
  repositorios baja un 20 %.
- **Hay menos que mantener en las pruebas.** Quedan las de dinero, impuestos, existencias, numeración, concurrencia,
  migraciones, copias, cifrado, acceso y lectura del banco, y una por pantalla.
- **La reducción total de la aplicación es modesta: un 4,7 % de líneas.** El programa ya tenía las capas bien
  separadas; la ganancia está en la seguridad de los datos y en tener cada cosa en un solo sitio.

## Gráficos
![Líneas por capa](lineas_por_capa.svg)

![Pruebas](pruebas.svg)

![Reglas en la base de datos](reglas_bd.svg)

## Tabla comparativa
| Medida | Antes | Después | Cambio |
|---|---:|---:|---:|
| Líneas de código (src) | 16.057 | 15.299 | −4,7 % |
| Líneas sin blancos ni comentarios | 13.841 | 13.094 | −5,4 % |
| Archivos (src) | 102 | 105 | +2,9 % |
| Archivo más largo (líneas) | 703 | 674 | −4,1 % |
| Funciones | 1.154 | 1.123 | −2,7 % |
| Clases | 175 | 178 | +1,7 % |
| Objetos (llamadas que crean una clase propia) | 808 | 795 | −1,6 % |
| Constantes de módulo | 156 | 163 | +4,5 % |
| Tablas de datos | 44 | 44 | igual |
| Vistas | 2 | 2 | igual |
| Valores atómicos (columnas) | 364 | 364 | igual |
| Relaciones (claves foráneas) | 66 | 66 | igual |
| Restricciones CHECK | 15 | 19 | +26,7 % |
| Restricciones UNIQUE | 18 | 18 | igual |
| Índices | 12 | 13 | +8,3 % |
| Casos de pytest | 573 | 394 | −31,2 % |
| Funciones test_ | 420 | 290 | −31,0 % |
| Líneas en tests/ | 8.219 | 6.571 | −20,1 % |
| Archivos en tests/ | 60 | 49 | −18,3 % |

Las tres clases nuevas y las constantes de más salen de las bases comunes y de las consultas que antes se copiaban.

## Fallos corregidos
| Qué podía pasar | Cómo se evita ahora |
|---|---|
| Rectificar un adelanto a la vez que se emitía la factura final del pedido | La rectificación bloquea antes el pedido |
| Un bloqueo, un duplicado o un corte de la base salía como error técnico | Se deshace todo y se explica en español cómo seguir |
| Un borrador nuevo o derivado podía colarse como adelanto o cambiar de cliente | El servicio no lo permite |
| El porcentaje de adelanto se guardaba aunque la factura fallara | Va en la misma transacción |
| Cancelar órdenes de trabajo con datos ya leídos por otro | Cada orden se bloquea y se vuelve a leer |
| Una copia de seguridad a medias con un corte de luz | Se fuerza la escritura en disco antes de renombrar |
| Un CSV del banco con «;» y muchas comas se rechazaba | Se prueban los separadores posibles |
| Los desplegables de productos solo cargaban 1.000 | El límite sube a 10.000 |
| Un error inesperado cerraba la acción sin decir nada | Sale un aviso |

## Lo que se pierde y lo que queda
- Al recortar pruebas, los listados, permisos sueltos y formatos ya no se comprueban solos. Si uno se rompe, lo dirá
  antes una persona que la integración.
- Siguen sin corregir los fallos anotados en [ESTADO.md](../proyecto/ESTADO.md#revisión-del-código-1120).
- Las pantallas no cambian de aspecto.

## Cómo se ha comprobado
- `pytest` con MariaDB: 573 casos antes de tocar nada, 575 tras las correcciones (con sus 2 pruebas nuevas) y antes
  de recortar, y 394 en verde después.
- La aplicación se ha arrancado en un contenedor aislado, sin pantalla, con datos inventados: se abren las 16
  secciones y se pulsan sus botones. De 72 capturas comunes con las de antes, 69 son idénticas y 3 cambian en fechas,
  claves aleatorias o rutas.
- No se ha probado en Windows ni con datos del taller.
