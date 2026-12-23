"""Cálculo de un trabajo de tapicería: tela, espuma, herrajes, mano de obra y margen (Python puro).

Las medidas van en centímetros y los importes, sin IVA. La mano de obra es lo que se cobra por pieza: se
suma tal cual, y el margen se aplica solo a los materiales.
"""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field, replace
from decimal import ROUND_CEILING, ROUND_HALF_UP, Decimal, InvalidOperation
from typing import ClassVar

from ..core.errors import ValidationError
from .product import MAX_PRICE
from .tax import HUNDRED, round2

MAX_CM = Decimal("9999.9")
MAX_PIECES = 5000          # piezas de tela en un trabajo; de sobra, y evita cálculos eternos por una errata
MAX_MARGIN = Decimal("95")


def number(value, label: str, places: str = "0.1", maximum: Decimal = MAX_CM, zero: bool = False) -> Decimal:
    try:
        d = Decimal(str(value))
    except InvalidOperation:
        raise ValidationError(f"{label}: escriba un número.") from None
    if not d.is_finite():
        raise ValidationError(f"{label}: escriba un número.")
    d = d.quantize(Decimal(places), rounding=ROUND_HALF_UP)
    if d < 0 or (d == 0 and not zero):
        raise ValidationError(f"{label}: debe ser mayor que cero.")
    if d > maximum:
        raise ValidationError(f"{label}: es demasiado grande.")
    return d


def whole(value, label: str, maximum: int = 999) -> int:
    d = number(value, label, "0.001", Decimal(maximum))
    if d != d.to_integral_value():
        raise ValidationError(f"{label}: debe ser un número entero.")
    return int(d)


def _up(value: Decimal) -> Decimal:
    """Cantidad de material a la milésima, siempre hacia arriba para que no falte."""
    return value.quantize(Decimal("0.001"), rounding=ROUND_CEILING)


def _ceil(value: Decimal) -> int:
    return int(value.to_integral_value(rounding=ROUND_CEILING))


def _cm(value: Decimal) -> str:
    return f"{value:f}".replace(".", ",") + " cm"


# ---------------------------------------------------------------- fórmulas
@dataclass(frozen=True)
class Piece:
    """Pieza de tela, con sus márgenes de costura. El alto sigue el largo del rollo y no se gira."""
    width: Decimal
    height: Decimal
    count: int = 1
    name: str = ""


def fabric_length(pieces: list[Piece], usable_width: Decimal, pattern_repeat: Decimal = Decimal(0)) -> Decimal:
    """Metros de tela. Coloca las piezas en filas, de la más alta a la más baja. Con dibujo, cada fila ocupa
    repeticiones completas para que case."""
    rows: list[list[Decimal]] = []                       # [ancho libre, alto]
    for p in sorted(pieces, key=lambda p: (-p.height, -p.width)):
        if p.width > usable_width:
            raise ValidationError(f"La pieza «{p.name or 'sin nombre'}» mide {_cm(p.width)} de ancho y la tela solo "
                                  f"{_cm(usable_width)}. Divídala en dos piezas o elija una tela más ancha.")
        for _ in range(p.count):
            row = next((r for r in rows if r[0] >= p.width), None)
            if row is None:
                rows.append([usable_width - p.width, p.height])
            else:
                row[0] -= p.width
    heights = (_ceil(h / pattern_repeat) * pattern_repeat if pattern_repeat else h for _, h in rows)
    return _up(sum(heights, Decimal(0)) / HUNDRED)


def foam_weight(length: Decimal, width: Decimal, thickness: Decimal, density: Decimal) -> Decimal:
    return length * width * thickness / Decimal(1_000_000) * density


def foam_cost(length: Decimal, width: Decimal, thickness: Decimal, density: Decimal,
              price_per_kg: Decimal) -> Decimal:
    return round2(foam_weight(length, width, thickness, density) * price_per_kg)


def per_sheet(length: Decimal, width: Decimal, sheet_length: Decimal, sheet_width: Decimal) -> int:
    """Piezas iguales que salen de una plancha, todas en el mismo sentido (el mejor de los dos)."""
    return int(max((sheet_length // length) * (sheet_width // width),
                   (sheet_length // width) * (sheet_width // length)))


def price_from_margin(cost: Decimal, margin_pct: Decimal) -> Decimal:
    """Precio para que el margen sea ese porcentaje del precio de venta, no del coste."""
    return round2(cost / (1 - margin_pct / HUNDRED))


# ---------------------------------------------------------------- materiales
class Calc:
    """Cómo se obtiene la cantidad de un material para `n` muebles iguales."""
    kind: ClassVar[str]
    unit: ClassVar[str]

    def clean(self) -> "Calc":
        raise NotImplementedError

    def quantity(self, n: int) -> Decimal:
        raise NotImplementedError

    def to_json(self) -> str:
        return json.dumps(asdict(self), default=str, ensure_ascii=False)


@dataclass(frozen=True)
class Fabric(Calc):
    """Tela a partir de las piezas de un mueble."""
    kind: ClassVar[str] = "tela"
    unit: ClassVar[str] = "m"
    pieces: tuple[Piece, ...] = ()
    usable_width: Decimal = Decimal(0)
    pattern_repeat: Decimal = Decimal(0)

    def clean(self) -> "Fabric":
        if not self.pieces:
            raise ValidationError("Añada al menos una pieza de tela, con su ancho y su alto.")
        pieces = []
        for i, p in enumerate(self.pieces, start=1):
            name = (p.name or "").strip()[:80]
            label = f"Pieza {i}" + (f" ({name})" if name else "")
            pieces.append(Piece(number(p.width, f"{label}, ancho"), number(p.height, f"{label}, alto"),
                                whole(p.count, f"{label}, unidades"), name))
        return Fabric(tuple(pieces), number(self.usable_width, "Ancho útil de la tela"),
                      number(self.pattern_repeat, "Repetición del dibujo", zero=True))

    def quantity(self, n: int) -> Decimal:
        if sum(p.count for p in self.pieces) * n > MAX_PIECES:
            raise ValidationError(f"Son más de {MAX_PIECES} piezas de tela. Revise las unidades.")
        return fabric_length([replace(p, count=p.count * n) for p in self.pieces], self.usable_width,
                             self.pattern_repeat)


@dataclass(frozen=True)
class FoamKg(Calc):
    """Espuma que se paga por kilo."""
    kind: ClassVar[str] = "espuma_kg"
    unit: ClassVar[str] = "kg"
    length: Decimal = Decimal(0)
    width: Decimal = Decimal(0)
    thickness: Decimal = Decimal(0)
    density: Decimal = Decimal(0)
    count: int = 1

    def clean(self) -> "FoamKg":
        return FoamKg(number(self.length, "Largo de la espuma"), number(self.width, "Ancho de la espuma"),
                      number(self.thickness, "Grosor de la espuma"), number(self.density, "Densidad"),
                      whole(self.count, "Piezas por mueble"))

    def quantity(self, n: int) -> Decimal:
        return _up(foam_weight(self.length, self.width, self.thickness, self.density) * self.count * n)


@dataclass(frozen=True)
class FoamSheet(Calc):
    """Espuma que se paga por plancha. Cuenta la parte de plancha que se gasta, no planchas enteras."""
    kind: ClassVar[str] = "espuma_plancha"
    unit: ClassVar[str] = "plancha"
    length: Decimal = Decimal(0)
    width: Decimal = Decimal(0)
    sheet_length: Decimal = Decimal(0)
    sheet_width: Decimal = Decimal(0)
    count: int = 1

    def clean(self) -> "FoamSheet":
        c = FoamSheet(number(self.length, "Largo de la espuma"), number(self.width, "Ancho de la espuma"),
                      number(self.sheet_length, "Largo de la plancha"),
                      number(self.sheet_width, "Ancho de la plancha"), whole(self.count, "Piezas por mueble"))
        if not per_sheet(c.length, c.width, c.sheet_length, c.sheet_width):
            raise ValidationError("La pieza de espuma no cabe en la plancha. Revise las medidas.")
        return c

    def quantity(self, n: int) -> Decimal:
        return _up(Decimal(self.count * n) / per_sheet(self.length, self.width, self.sheet_length, self.sheet_width))


@dataclass(frozen=True)
class PerPiece(Calc):
    """Herrajes, tela con los metros ya sabidos y cualquier otro material: una cantidad por mueble."""
    kind: ClassVar[str] = "unidades"
    unit: ClassVar[str] = "ud"
    each: Decimal = Decimal(1)

    def clean(self) -> "PerPiece":
        return PerPiece(number(self.each, "Cantidad por mueble", "0.001", Decimal("99999")))

    def quantity(self, n: int) -> Decimal:
        return self.each * n


CALCS = {c.kind: c for c in (Fabric, FoamKg, FoamSheet, PerPiece)}


def calc_from_json(kind: str, text: str) -> Calc:
    data = json.loads(text)
    pieces = data.pop("pieces", None)
    values = {k: int(v) if k == "count" else Decimal(v) for k, v in data.items()}
    if pieces is not None:
        values["pieces"] = tuple(Piece(Decimal(p["width"]), Decimal(p["height"]), int(p["count"]), p["name"])
                                 for p in pieces)
    return CALCS[kind](**values)


@dataclass(frozen=True)
class Component:
    description: str
    unit_cost: Decimal
    calc: Calc
    product_id: int | None = None
    quantity: Decimal = Decimal(0)         # para todos los muebles de la línea
    cost: Decimal = Decimal("0.00")


# ---------------------------------------------------------------- trabajo completo
@dataclass(frozen=True)
class PieceType:
    name: str = ""
    labour_price: Decimal = Decimal("0.00")
    active: bool = True
    id: int | None = None


def clean_piece_type(p: PieceType) -> PieceType:
    name = " ".join((p.name or "").split())
    if not name or len(name) > 80:
        raise ValidationError("Escriba el nombre del tipo de pieza, de 80 caracteres como máximo.")
    return replace(p, name=name, labour_price=number(p.labour_price, "Mano de obra", "0.01", MAX_PRICE, zero=True))


@dataclass(frozen=True)
class Estimate:
    """Un trabajo del presupuesto: `quantity` muebles iguales. Da lugar a una línea del documento."""
    description: str = ""
    quantity: int = 1
    labour_price: Decimal = Decimal("0.00")        # por mueble
    margin_pct: Decimal = Decimal("40")            # sobre el precio de los materiales
    components: tuple[Component, ...] = field(default=())
    fixed_price: Decimal | None = None             # precio por mueble puesto a mano
    piece_type_id: int | None = None
    materials_cost: Decimal = Decimal("0.00")
    unit_price: Decimal = Decimal("0.00")
    id: int | None = None

    @property
    def total(self) -> Decimal:
        return round2(self.unit_price * self.quantity)

    @property
    def labour_total(self) -> Decimal:
        return round2(self.labour_price * self.quantity)

    @property
    def margin(self) -> Decimal:
        """Lo que queda tras pagar los materiales y cobrar la mano de obra. Negativo: se pierde dinero."""
        return self.total - self.labour_total - self.materials_cost

    @property
    def real_margin_pct(self) -> Decimal | None:
        sold = self.total - self.labour_total
        return round2(self.margin * HUNDRED / sold) if sold > 0 else None

    @property
    def markup_pct(self) -> Decimal | None:
        """El mismo margen, contado sobre el coste."""
        return round2(self.margin * HUNDRED / self.materials_cost) if self.materials_cost else None


def clean_margin(value) -> Decimal:
    return number(value, "Margen sobre el precio", "0.01", MAX_MARGIN, zero=True)


def clean_estimate(e: Estimate) -> Estimate:
    """Valida y calcula cantidades, coste y precio."""
    description = " ".join((e.description or "").split())
    if not description or len(description) > 200:
        raise ValidationError("Describa el trabajo, con 200 caracteres como máximo. Es lo que leerá el cliente.")
    n = whole(e.quantity, "Número de muebles")
    labour = number(e.labour_price, "Mano de obra por mueble", "0.01", MAX_PRICE, zero=True)
    margin = clean_margin(e.margin_pct)
    parts = []
    for c in e.components:
        text = " ".join((c.description or "").split())
        if not text or len(text) > 200:
            raise ValidationError("Cada material necesita una descripción de 200 caracteres como máximo.")
        unit_cost = number(c.unit_cost, f"Coste de «{text}»", "0.01", MAX_PRICE, zero=True)
        calc = c.calc.clean()
        qty = calc.quantity(n)
        parts.append(replace(c, description=text, unit_cost=unit_cost, calc=calc, quantity=qty,
                             cost=round2(qty * unit_cost)))
    materials = sum((c.cost for c in parts), Decimal("0.00"))
    if e.fixed_price is None:
        fixed, price = None, round2(price_from_margin(materials, margin) / n + labour)
    else:
        fixed = price = number(e.fixed_price, "Precio por mueble", "0.01", MAX_PRICE, zero=True)
    if price > MAX_PRICE:
        raise ValidationError("El precio es demasiado grande. Revise las medidas y los costes.")
    return replace(e, description=description, quantity=n, labour_price=labour, margin_pct=margin,
                   components=tuple(parts), fixed_price=fixed, materials_cost=materials, unit_price=price)
