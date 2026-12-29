"""Datos inventados. En el programa real llegarían de los servicios."""
from collections import namedtuple
FASES = ("Recepción", "Desmontaje", "Estructura", "Espumado", "Tapizado", "Acabado", "Entrega")
Encargo = namedtuple("Encargo", "id cliente pieza mueble tela color fase fecha dias importe metros horas")
ENCARGOS = [
    Encargo("OT-0148", "Ana Ejemplo", "Butaca orejera", "butaca", "Terciopelo petróleo", "#1f5a68", 4, "30 dic", 2, 346.50, 4.5, 9.5),
    Encargo("OT-0147", "Hotel Inventado", "12 cabeceros", "cabecero", "Bouclé crudo", "#ddd2bd", 2, "15 ene", 18, 1824.00, 19.2, 14),
    Encargo("OT-0146", "Luis Muestra", "Sofá tres plazas", "sofa", "Lana mostaza", "#d9a02b", 3, "8 ene", 11, 919.00, 14, 12),
    Encargo("OT-0145", "Restaurante El Ficticio", "8 sillas de comedor", "silla", "Piel teja", "#b24d2f", 1, "20 ene", 23, 600.00, 5.6, 3),
    Encargo("OT-0144", "Carla Supuesta", "Chaise longue", "chaise", "Pana oliva", "#6d7339", 5, "23 dic", -5, 780.00, 7, 16),
    Encargo("OT-0143", "Estudio Ficción", "Banco corrido", "banco", "Lino rosa palo", "#dba79c", 0, "28 ene", 31, 1260.00, 11, 0.5),
    Encargo("OT-0142", "Marta Imaginaria", "Descalzadora", "descalzadora", "Terciopelo burdeos", "#74203a", 6, "28 dic", 0, 169.00, 2, 6),
]
# número, tipo, fecha, encargo, total con IVA, estado
VENTAS = [("F-2026-0062", "Factura", "28 dic", 6, 81.80, "Cobrada"), ("F-2026-0061", "Adelanto", "27 dic", 0, 251.56, "Cobrada"), ("PD-2026-0052", "Pedido", "27 dic", 0, 419.27, "En taller"),
          ("PR-2026-0088", "Presupuesto", "27 dic", 5, 1524.60, "Aceptado"), ("F-2026-0060", "Adelanto", "23 dic", 2, 667.19, "Cobrada"),
          ("PD-2026-0051", "Pedido", "22 dic", 2, 1111.99, "En taller"), ("F-2026-0059", "Adelanto", "22 dic", 1, 1324.22, "Pendiente"),
          ("PD-2026-0050", "Pedido", "21 dic", 1, 2207.04, "En taller"), ("PD-2026-0049", "Pedido", "19 dic", 3, 726.00, "En taller"),
          ("PR-2026-0087", "Presupuesto", "18 dic", 3, 726.00, "Aceptado"), ("F-2026-0058", "Adelanto", "16 dic", 4, 566.28, "Cobrada"),
          ("PD-2026-0048", "Pedido", "15 dic", 4, 943.80, "Atrasado"), ("PR-2026-0086", "Presupuesto", "14 dic", 1, 2207.04, "Aceptado"),
          ("PR-2026-0085", "Presupuesto", "12 dic", 0, 419.27, "Aceptado"), ("PD-2026-0047", "Pedido", "10 dic", 6, 204.49, "Entregado")]
SECCIONES = ("Inicio", "Ventas", "Taller", "Almacén", "Cuentas")


def euros(v, dec=True):
    s = f"{v:,.2f}" if dec else f"{v:,.0f}"
    return s.replace(",", "·").replace(".", ",").replace("·", ".") + " €"


def plazo(e):
    if e.dias < 0:
        return f"{-e.dias} días de retraso"
    return "Se entrega hoy" if e.dias == 0 else f"Faltan {e.dias} días"
