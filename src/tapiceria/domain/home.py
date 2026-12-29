"""Lo que cuenta la pantalla de Inicio, en palabras (Python puro)."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal

from .reports import money, qty
from .sales import LABELS
from .work import WorkOrder

MONTHS = ("enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "octubre",
          "noviembre", "diciembre")

# qué se cuenta en «Último hoy» y el permiso de la pantalla de la que sale
EVENTS = {
    "venta_emision": "ventas.ver", "adelanto_emision": "ventas.ver", "presupuesto_aceptado": "ventas.ver",
    "factura_rectificada": "ventas.ver", "venta_anulacion": "ventas.ver",
    "cobro": "contabilidad.ver", "pago": "contabilidad.ver",
    "compra_envio": "compras.ver", "compra_recepcion": "compras.ver", "gasto_alta": "gastos.ver",
    "orden_fase": "trabajos.ver", "orden_material": "trabajos.ver",
    "stock_entrada": "stock.ver", "stock_salida": "stock.ver", "tela_corte": "stock.ver",
}


@dataclass(frozen=True)
class Event:
    """Algo que ha pasado. Los campos que no tienen que ver con él van vacíos."""
    at: datetime
    action: str
    detail: str = ""
    doc_type: str = ""
    number: str = ""
    party: str = ""
    amount: Decimal | None = None
    product: str = ""
    unit: str = ""
    work: str = ""

    def text(self) -> str:
        label = LABELS.get(self.doc_type, "Documento")
        o = "a" if self.doc_type in ("factura", "rectificativa") else "o"
        who = f", {self.party}" if self.party else ""
        total = f", {money(self.amount)}" if self.amount is not None else ""
        doc = f"{label} {self.number}".strip()
        match self.action:
            case "venta_emision":
                return f"{doc} emitid{o}{who}{total}"
            case "adelanto_emision":
                return f"Factura de adelanto {self.number} emitida{who}{total}"
            case "presupuesto_aceptado":
                return f"{doc} aceptado{who}{total}"
            case "factura_rectificada":
                return f"{doc} emitida{who}"
            case "venta_anulacion":
                return f"{doc} anulad{o}{who}"
            case "cobro":
                return f"Cobro registrado{who}{total}"
            case "pago":
                return f"Pago registrado{who}{total}"
            case "compra_envio":
                return f"Pedido de compra {self.number} enviado{who}{total}"
            case "compra_recepcion":
                return f"Material recibido del pedido {self.number}{who}"
            case "gasto_alta":
                return f"Gasto registrado{who}{total}"
            case "orden_fase":                         # detalle: «OT0001 Tapizado»
                return f"{self.work}: terminada la fase {self.detail.partition(' ')[2].lower()}"
            case "orden_material":                     # detalle: «OT0001 Lino crudo: 2.000»
                return f"{self.work}: gastado {self.detail.partition(' ')[2].rpartition(':')[0]}"
            case "stock_entrada":
                return f"Entrada en el almacén: {self.product}, {qty(Decimal(self.detail))} {self.unit}"
            case "stock_salida":
                return f"Salida del almacén: {self.product}, {qty(Decimal(self.detail))} {self.unit}"
            case "tela_corte":
                return f"Corte de {self.product}"
        return self.detail


def day_text(day: date) -> str:
    return f"{day.day} de {MONTHS[day.month - 1]}"


def greeting(now: datetime) -> str:
    return "Buenos días" if 6 <= now.hour < 14 else "Buenas tardes" if 14 <= now.hour < 21 else "Buenas noches"


def work_name(w: WorkOrder) -> str:
    return w.furniture_name or w.description


def headline(works: list[WorkOrder], today: date) -> tuple[str, str]:
    """(lo más importante del taller, una frase que lo explica). `works`: los abiertos, el más urgente primero."""
    late = [w for w in works if w.is_late(today)]
    soon = [w for w in works if w.is_due_soon(today)]
    if late:
        rest = len(late) - 1
        return ("hay un trabajo atrasado" if not rest else f"hay {len(late)} trabajos atrasados",
                f"«{work_name(late[0])}» debía salir el {day_text(late[0].promised_on)}"
                + (f", y hay {rest} más con retraso." if rest else "."))
    if soon:
        first = soon[0]
        when = "hoy" if first.promised_on == today else f"el {day_text(first.promised_on)}"
        return "el taller va a tiempo", f"La próxima entrega es «{work_name(first)}», {when}."
    if works:
        return "el taller va a tiempo", "No hay entregas prometidas para los próximos 7 días."
    return "no hay trabajos en el taller", "Cada trabajo aparece aquí al emitir su pedido."
