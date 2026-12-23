"""Rollos y retales de tela, cortes y material que reserva un pedido (Python puro)."""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, replace
from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal

from ..core.errors import ConflictError, ValidationError
from .estimates import Estimate, Fabric, FoamKg, FoamSheet, number
from .product import Product
from .stock import QTY

KIND_LABELS = {"rollo": "Rollo", "retal": "Retal"}
MAX_M = Decimal("99999.999")


@dataclass(frozen=True)
class Lot:
    """Rollo o retal. `quantity` son los metros que cuenta en las existencias y `length_m`, su largo real: en
    un rollo coinciden; un retal más estrecho cuenta en proporción a su superficie."""
    product_id: int = 0
    width_cm: Decimal = Decimal(0)
    length_m: Decimal = Decimal(0)
    quantity: Decimal = Decimal(0)
    kind: str = "rollo"
    supplier_lot: str = ""
    location: str = ""
    parent_id: int | None = None
    created_at: datetime | None = None
    product_name: str = ""
    id: int | None = None

    @property
    def code(self) -> str:
        return f"{'T' if self.kind == 'retal' else 'R'}{self.id or 0:04d}"

    def counted(self, length: Decimal) -> Decimal:
        """Metros de existencias que corresponden a ese largo de este rollo o retal."""
        if length == self.length_m:
            return self.quantity                           # entero: sin restos por redondeo
        return (self.quantity * length / self.length_m).quantize(QTY, rounding=ROUND_HALF_UP)

    def after(self, delta: Decimal) -> "Lot":
        """El mismo, tras sumar o restar metros de existencias."""
        quantity = self.quantity + delta
        if quantity < 0:
            raise ConflictError(f"En {self.code} solo quedan {metres(self.quantity)}.")
        length = (quantity if self.length_m == self.quantity or not self.quantity
                  else (self.length_m * quantity / self.quantity).quantize(QTY, rounding=ROUND_HALF_UP))
        return replace(self, quantity=quantity, length_m=length)


def metres(value: Decimal) -> str:
    return (f"{value:.3f}".rstrip("0").rstrip(".") or "0").replace(".", ",") + " m"


def clean_label(value: str | None, label: str) -> str:
    text = " ".join((value or "").split())
    if len(text) > 60:
        raise ValidationError(f"{label}: use 60 caracteres como máximo.")
    return text


def clean_lot(lot: Lot) -> Lot:
    if lot.kind not in KIND_LABELS:
        raise ValidationError("Elija si es un rollo o un retal.")
    return replace(lot, supplier_lot=clean_label(lot.supplier_lot, "Lote"),
                   location=clean_label(lot.location, "Ubicación"), width_cm=number(lot.width_cm, "Ancho"))


def pick_lots(lots: list[Lot], quantity: Decimal, name: str) -> list[tuple[Lot, Decimal]]:
    """De dónde sale una cantidad cuando nadie elige: el rollo más pequeño que la cubra entera; si no hay, los
    rollos por antigüedad y, al final, los retales."""
    lots = [x for x in lots if x.quantity > 0]
    enough = [x for x in lots if x.kind == "rollo" and x.quantity >= quantity]
    if enough:
        return [(min(enough, key=lambda x: (x.quantity, x.id)), quantity)]
    out, left = [], quantity
    for lot in sorted(lots, key=lambda x: (x.kind == "retal", x.id)):
        take = min(lot.quantity, left)
        if take:
            out.append((lot, take))
            left -= take
    if left:
        raise ConflictError(f"No hay bastante «{name}»: quedan {metres(quantity - left)} entre todos los rollos y se "
                            f"piden {metres(quantity)}. Registre antes la entrada del material.")
    return out


# ---------------------------------------------------------------- cortes
@dataclass(frozen=True)
class Cut:
    """Lo que se corta de un rollo o retal y qué se hace con el sobrante."""
    length: Decimal = Decimal(0)                 # metros cortados
    remnant_width: Decimal = Decimal(0)          # cm; 0 = no se guarda retal
    remnant_length: Decimal = Decimal(0)         # m
    waste: Decimal = Decimal(0)                  # metros de lo cortado que se tiran
    location: str = ""                           # dónde se guarda el retal


@dataclass(frozen=True)
class CutResult:
    used: Decimal
    waste: Decimal
    remnant: Lot | None


def cut_lot(lot: Lot, cut: Cut) -> CutResult:
    """Reparte un corte entre lo gastado, la merma y el retal, en metros de existencias."""
    length = number(cut.length, "Metros que corta", "0.001", MAX_M)
    if length > lot.length_m:
        raise ConflictError(f"En {lot.code} solo quedan {metres(lot.length_m)} de largo.")
    total = lot.counted(length)
    waste_length = number(cut.waste, "Merma", "0.001", MAX_M, zero=True)
    remnant = None
    if cut.remnant_width or cut.remnant_length:
        width = number(cut.remnant_width, "Ancho del retal")
        rem = number(cut.remnant_length, "Largo del retal", "0.001", MAX_M)
        if width > lot.width_cm or rem > length:
            raise ValidationError("El retal no puede ser más grande que el trozo cortado. Revise el ancho y el largo.")
        qty = (total * width * rem / (lot.width_cm * length)).quantize(QTY, rounding=ROUND_HALF_UP)
        if qty <= 0:
            raise ValidationError("El retal es demasiado pequeño para guardarlo. Déjelo como merma.")
        remnant = Lot(lot.product_id, width, rem, qty, "retal", lot.supplier_lot,
                      clean_label(cut.location, "Ubicación"), lot.id)
    kept = remnant.quantity if remnant else Decimal(0)
    waste = lot.counted(waste_length) if waste_length <= length else total + 1
    if kept + waste > total:
        raise ValidationError("El retal y la merma suman más de lo que ha cortado. Revise las cantidades.")
    return CutResult(total - kept - waste, waste, remnant)


# ---------------------------------------------------------------- reservas
@dataclass(frozen=True)
class Reservation:
    sales_document_id: int
    product_id: int
    on_invoice: bool             # el material sale al facturar, no al gastarlo en el taller
    quantity: Decimal
    order_number: str = ""
    product_name: str = ""
    unit: str = ""
    stock: Decimal = Decimal(0)
    reserved: Decimal = Decimal(0)               # por todos los pedidos

    @property
    def missing(self) -> Decimal:
        """Lo que falta comprar para cubrir todos los pedidos de este material."""
        return max(self.reserved - self.stock, Decimal(0))


_UNITS = {Fabric: "m", FoamKg: "kg", FoamSheet: "ud"}


def order_needs(lines, estimates: dict[int, Estimate], products: dict[int, Product]) -> dict[tuple[int, bool], Decimal]:
    """(producto, sale al facturar) -> cantidad. Un material presupuestado en otra unidad que la de su producto no
    se reserva, porque no se puede comparar con las existencias."""
    out: dict[tuple[int, bool], Decimal] = defaultdict(Decimal)
    for ln in lines:
        if ln.product_id and products[ln.product_id].kind == "producto":
            out[(ln.product_id, True)] += ln.quantity
        if ln.estimate_id:
            for c in estimates[ln.estimate_id].components:
                p = products.get(c.product_id)
                if p and p.kind == "producto" and p.unit == _UNITS.get(type(c.calc), p.unit):
                    out[(p.id, False)] += c.quantity
    return {k: q for k, q in out.items() if q > 0}
