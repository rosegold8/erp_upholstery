"""Producto, categoría y validación del catálogo (Python puro)."""
from __future__ import annotations

from dataclasses import dataclass, replace
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from ..core.errors import ValidationError

VAT_RATES = (Decimal("0"), Decimal("4"), Decimal("10"), Decimal("21"))
UNITS = ("ud", "m", "m2", "kg", "l", "h")
KINDS = ("producto", "servicio")
MAX_PRICE = Decimal("9999999.99")


@dataclass
class Category:
    name: str
    id: int | None = None
    active: bool = True


@dataclass
class Product:
    reference: str = ""
    name: str = ""
    description: str | None = None
    category_id: int | None = None
    category_name: str | None = None
    kind: str = "producto"
    unit: str = "ud"
    sale_price: Decimal = Decimal("0")
    cost_price: Decimal = Decimal("0")
    vat_rate: Decimal = Decimal("21")
    stock: Decimal = Decimal("0")
    min_stock: Decimal = Decimal("0")
    active: bool = True
    id: int | None = None
    usable_width_cm: Decimal | None = None      # solo telas; se proponen al presupuestar
    pattern_repeat_cm: Decimal | None = None
    by_roll: bool = False                       # tela que se guarda por rollos y retales
    reserved: Decimal = Decimal("0")            # por pedidos emitidos y sin facturar

    @property
    def available(self) -> Decimal:
        return self.stock - self.reserved

    @property
    def is_low_stock(self) -> bool:
        """Alerta: productos físicos cuyo disponible no cubre los pedidos o no supera el mínimo definido."""
        return self.kind == "producto" and (
            self.available < 0 or (self.min_stock > 0 and self.available <= self.min_stock))

    @classmethod
    def from_row(cls, row: dict) -> "Product":
        return cls(
            id=row["id"], reference=row["reference"], name=row["name"],
            description=row["description"], category_id=row["category_id"],
            category_name=row.get("category_name"), kind=row["kind"], unit=row["unit"],
            sale_price=row["sale_price"], cost_price=row["cost_price"],
            vat_rate=row["vat_rate"], stock=row["stock"], min_stock=row["min_stock"],
            active=bool(row["active"]), usable_width_cm=row["usable_width_cm"],
            pattern_repeat_cm=row["pattern_repeat_cm"], by_roll=bool(row["by_roll"]),
            reserved=row["reserved"],
        )


def _to_decimal(value, label: str, places: str, maximum: Decimal) -> Decimal:
    try:
        d = Decimal(str(value))
    except (InvalidOperation, ValueError):
        raise ValidationError(f"{label} no es un número válido.") from None
    if not d.is_finite() or d < 0:
        raise ValidationError(f"{label} no puede ser negativo.")
    d = d.quantize(Decimal(places), rounding=ROUND_HALF_UP)
    if d > maximum:
        raise ValidationError(f"{label} es demasiado grande.")
    return d


def _measure(value, label: str) -> Decimal | None:
    """Centímetros con un decimal; vacío o cero, sin medida."""
    return _to_decimal(value or 0, label, "0.1", Decimal("9999.9")) or None


def clean_product(p: Product) -> Product:
    """Normaliza y valida un producto. No toca el stock (lo gestiona Inventario)."""
    reference = (p.reference or "").strip().upper()
    if not reference:
        raise ValidationError("La referencia es obligatoria.")
    if len(reference) > 40 or " " in reference:
        raise ValidationError("La referencia no puede superar 40 caracteres ni llevar espacios.")
    name = (p.name or "").strip()
    if not name:
        raise ValidationError("El nombre del producto es obligatorio.")
    if len(name) > 150:
        raise ValidationError("El nombre no puede superar los 150 caracteres.")
    if p.kind not in KINDS:
        raise ValidationError("El tipo debe ser «producto» o «servicio».")
    if p.unit not in UNITS:
        raise ValidationError(f"Unidad no válida. Use una de: {', '.join(UNITS)}.")
    vat = _to_decimal(p.vat_rate, "El IVA", "0.01", Decimal("100"))
    if vat not in VAT_RATES:
        raise ValidationError("El IVA debe ser 0 %, 4 %, 10 % o 21 %.")
    min_stock = _to_decimal(p.min_stock, "El stock mínimo", "0.001", Decimal("999999999.999"))
    if p.kind == "servicio":
        min_stock = Decimal("0.000")  # los servicios no tienen stock
    width = _measure(p.usable_width_cm, "El ancho útil")
    if p.by_roll and (p.kind != "producto" or p.unit != "m" or not width):
        raise ValidationError("Para guardar una tela por rollos, su unidad debe ser «m» y hay que indicar el ancho útil.")
    return replace(
        p,
        reference=reference,
        name=name,
        description=(p.description or "").strip() or None,
        sale_price=_to_decimal(p.sale_price, "El precio de venta", "0.01", MAX_PRICE),
        cost_price=_to_decimal(p.cost_price, "El precio de coste", "0.01", MAX_PRICE),
        vat_rate=vat,
        min_stock=min_stock,
        usable_width_cm=width,
        by_roll=bool(p.by_roll),
        pattern_repeat_cm=_measure(p.pattern_repeat_cm, "La repetición del dibujo"),
    )


def clean_category_name(name: str) -> str:
    n = (name or "").strip()
    if not n:
        raise ValidationError("El nombre de la categoría es obligatorio.")
    if len(n) > 80:
        raise ValidationError("El nombre de la categoría no puede superar los 80 caracteres.")
    return n
