# Propuesta de cambios visuales

**Sin aprobar y sin aplicar al programa.** Los datos de las capturas son inventados.
Qué cambiaría en el programa, por etapas y con sus riesgos: [plan de impacto](../revision/IMPACTO_FRONTEND.md).

## Tres diseños nuevos (PySide6)
Se recomienda **Muestrario**.

| Patrón | Muestrario (recomendada) | Hilo |
|---|---|---|
| ![Patrón](patron_inicio_qhd.png) | ![Muestrario](muestrario_inicio_qhd.png) | ![Hilo](hilo_inicio_qhd.png) |
| ![Patrón, ventas](patron_ventas_qhd.png) | ![Muestrario, ventas](muestrario_ventas_qhd.png) | ![Hilo, ventas](hilo_ventas_qhd.png) |

Para probarlas en Windows 11 con Python 3.11 o posterior, haga doble clic en `ejecutar.bat`, o ejecute `python demo.py`.
La primera vez descarga PySide6. Las teclas 1, 2 y 3 cambian de propuesta y `Ctrl+K` abre el buscador. Inicio y Ventas
funcionan; lo demás es de muestra. Las letras tienen licencia OFL (carpeta `fuentes`).

Está pensada para pantallas QHD y comprobada en UHD al 150 %. No se ha medido en Windows 11.

## Un primer paso más pequeño
Mejorar las pantallas actuales: columnas, botones en español, importes a la derecha, colores y menú agrupado.

| Antes | Propuesto |
|---|---|
| ![Ventas antes](revision/antes_ventas.png) | ![Ventas propuesto](revision/despues_ventas.png) |
| ![Productos antes](revision/antes_productos.png) | ![Productos propuesto](revision/despues_productos.png) |
