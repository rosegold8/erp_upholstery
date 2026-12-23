"""Resúmenes fiscales y calendario (Python puro).

Calculan los importes para preparar los modelos; no presentan nada. Los porcentajes, límites y opciones
llegan siempre en `params`, ya resueltos para la fecha del periodo (`resolve`).
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation

from ..core.errors import ValidationError
from .expenses import ExpenseLine, FixedAsset, SupplierInvoice
from .tax import HUNDRED, round2

ZERO = Decimal("0.00")

# nombre -> (descripción, unidad)
PARAMETERS = {
    "simplified_invoice_max": ("Importe máximo de una factura simplificada, IVA incluido", "€"),
    "vat_annual": ("Declaro el IVA una vez al año", "sí/no"),
    "vat_asset_min": ("Valor desde el que una máquina es bien de inversión para el IVA", "€"),
    "irpf_simplified": ("Estoy en estimación directa simplificada (si no, normal)", "sí/no"),
    "irpf_instalments": ("Presento el pago fraccionado del IRPF (modelo 130)", "sí/no"),
    "instalment_pct": ("Porcentaje del pago fraccionado (modelo 130)", "%"),
    "provisions_pct": ("Gastos de difícil justificación (estimación simplificada)", "%"),
    "provisions_max": ("Máximo anual de gastos de difícil justificación", "€"),
    "low_income_1_max": ("Reducción del 130, tramo 1: rendimiento anterior hasta", "€"),
    "low_income_1_cut": ("Reducción del 130, tramo 1: importe por trimestre", "€"),
    "low_income_2_max": ("Reducción del 130, tramo 2: rendimiento anterior hasta", "€"),
    "low_income_2_cut": ("Reducción del 130, tramo 2: importe por trimestre", "€"),
    "low_income_3_max": ("Reducción del 130, tramo 3: rendimiento anterior hasta", "€"),
    "low_income_3_cut": ("Reducción del 130, tramo 3: importe por trimestre", "€"),
    "low_income_4_max": ("Reducción del 130, tramo 4: rendimiento anterior hasta", "€"),
    "low_income_4_cut": ("Reducción del 130, tramo 4: importe por trimestre", "€"),
    "operations_347_min": ("Operaciones con terceros (347): se declaran si superan", "€"),
    "cash_347_min": ("Cobros en efectivo (347): se declaran si superan", "€"),
    "alert_days": ("Días de antelación para avisar de un plazo", "días"),
}


@dataclass
class TaxParameter:
    name: str
    valid_from: date
    value: Decimal

    def text(self) -> str:
        unit = PARAMETERS[self.name][1]
        if unit == "sí/no":
            return "Sí" if self.value else "No"
        return f"{self.value:.2f} {unit}".replace(".", ",") if unit != "días" else f"{self.value:.0f} días"


def clean_parameter(p: TaxParameter) -> TaxParameter:
    if p.name not in PARAMETERS:
        raise ValidationError("El parámetro no existe.")
    label, unit = PARAMETERS[p.name]
    try:
        value = Decimal(str(p.value)).quantize(Decimal("0.01"))
    except InvalidOperation:
        raise ValidationError(f"«{label}»: escriba un número válido.") from None
    top = {"%": HUNDRED, "sí/no": Decimal(1), "días": Decimal(90)}.get(unit, Decimal("99999999"))
    if not 0 <= value <= top or (unit in ("sí/no", "días") and value != value.to_integral_value()):
        raise ValidationError(f"«{label}»: el valor debe estar entre 0 y {top}.")
    return TaxParameter(p.name, p.valid_from, value)


def resolve(parameters: list[TaxParameter], on: date) -> dict[str, Decimal]:
    """Valor de cada parámetro vigente en esa fecha."""
    out = {}
    for p in sorted(parameters, key=lambda p: p.valid_from):
        if p.valid_from <= on:
            out[p.name] = p.value
    return out


# ---------------------------------------------------------------- periodos y resultados
def quarter_of(d: date) -> int:
    return (d.month - 1) // 3 + 1


def quarter_range(year: int, quarter: int) -> tuple[date, date]:
    end = date(year + quarter // 4, quarter * 3 % 12 + 1, 1) - timedelta(days=1)
    return date(year, quarter * 3 - 2, 1), end


@dataclass
class Box:
    code: str                # número de casilla; vacío si el concepto no tiene una propia
    label: str
    amount: Decimal


@dataclass
class TaxModel:
    code: str
    title: str
    boxes: list[Box] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    def add(self, code: str, label: str, amount: Decimal) -> Decimal:
        self.boxes.append(Box(code, label, amount))
        return amount

    def get(self, code: str) -> Decimal:
        return next((b.amount for b in self.boxes if b.code == code), ZERO)


@dataclass
class Filing:
    model: str
    year: int
    quarter: int
    filed_on: date
    refund: bool
    filed: dict[str, Decimal]               # casillas presentadas
    computed: dict[str, Decimal]            # lo que calculaba el programa al registrarla


@dataclass
class SalesEntry:
    """Una factura o rectificativa y un tipo de IVA. Las rectificativas van en negativo."""
    document_id: int
    doc_type: str
    fiscal_type: str
    full_number: str
    issue_date: date
    operation_date: date | None
    customer_id: int
    name: str
    tax_id: str
    vat_rate: Decimal
    base: Decimal
    vat: Decimal

    @property
    def tax_date(self) -> date:
        """El impuesto se devenga con la entrega, aunque la factura se haga después."""
        return self.operation_date or self.issue_date


PurchaseEntry = tuple[SupplierInvoice, str, list[ExpenseLine]]      # factura, NIF, líneas


def _sum(values) -> Decimal:
    return sum(values, ZERO)


# ---------------------------------------------------------------- IVA (303 y 390)
RATE_BOXES = {Decimal(4): ("01", "03"), Decimal(10): ("04", "06"), Decimal(21): ("07", "09")}


@dataclass
class VatFigures:
    output: dict[Decimal, tuple[Decimal, Decimal]]       # tipo -> (base, cuota) de facturas
    corrections: tuple[Decimal, Decimal]                 # rectificativas emitidas, en negativo
    current: tuple[Decimal, Decimal]                     # deducible: gastos corrientes
    assets: tuple[Decimal, Decimal]                      # deducible: bienes de inversión
    refunds: tuple[Decimal, Decimal]                     # abonos de proveedores, en negativo
    untaxed: Decimal                                     # ventas sin IVA


def vat_figures(sales: list[SalesEntry], purchases: list[PurchaseEntry], params: dict) -> VatFigures:
    output: dict[Decimal, tuple[Decimal, Decimal]] = {}
    corrections, untaxed = (ZERO, ZERO), ZERO
    for e in sales:
        if not e.vat_rate:
            untaxed += e.base
        elif e.doc_type == "rectificativa":
            corrections = (corrections[0] + e.base, corrections[1] + e.vat)
        else:
            base, vat = output.get(e.vat_rate, (ZERO, ZERO))
            output[e.vat_rate] = (base + e.base, vat + e.vat)
    acc = {"current": (ZERO, ZERO), "assets": (ZERO, ZERO), "refunds": (ZERO, ZERO)}
    for inv, _, lines in purchases:
        for ln in lines:
            if inv.kind != "factura" or not ln.vat_rate or not ln.vat_pct:
                continue
            kind = ("refunds" if ln.base < 0 else
                    "assets" if ln.is_asset and ln.base >= params["vat_asset_min"] else "current")
            base, vat = acc[kind]
            acc[kind] = (base + round2(ln.base * ln.vat_pct / HUNDRED), vat + ln.deductible_vat)
    return VatFigures(dict(sorted(output.items())), corrections, untaxed=untaxed, **acc)


def _vat_rows(m: TaxModel, f: VatFigures, coded: bool) -> Decimal:
    """Añade lo devengado y lo deducible. Devuelve la diferencia."""
    code = lambda c: c if coded else ""
    for rate in sorted(set(RATE_BOXES) | set(f.output)):
        base, vat = f.output.get(rate, (ZERO, ZERO))
        boxes = RATE_BOXES.get(rate, ("", ""))
        m.add(code(boxes[0]), f"Ventas al {rate:.0f} %: base", base)
        m.add(code(boxes[1]), f"Ventas al {rate:.0f} %: cuota", vat)
    m.add(code("14"), "Facturas rectificativas: base", f.corrections[0])
    m.add(code("15"), "Facturas rectificativas: cuota", f.corrections[1])
    due = m.add(code("27"), "Total IVA devengado", _sum(v for _, v in f.output.values()) + f.corrections[1])
    m.add(code("28"), "Gastos corrientes: base", f.current[0])
    m.add(code("29"), "Gastos corrientes: cuota deducible", f.current[1])
    m.add(code("30"), "Bienes de inversión: base", f.assets[0])
    m.add(code("31"), "Bienes de inversión: cuota deducible", f.assets[1])
    m.add(code("40"), "Abonos de proveedores: base", f.refunds[0])
    m.add(code("41"), "Abonos de proveedores: cuota", f.refunds[1])
    deductible = m.add(code("45"), "Total a deducir", f.current[1] + f.assets[1] + f.refunds[1])
    if f.untaxed:
        m.notes.append(f"Hay ventas sin IVA por {f.untaxed} €. Compruebe con su gestoría si están exentas: "
                       "no están incluidas en estas casillas.")
    return due - deductible


def model_303(f: VatFigures, carried: Decimal) -> TaxModel:
    """`carried`: cuotas a compensar que vienen de periodos anteriores."""
    m = TaxModel("303", "IVA")
    result = m.add("46", "Resultado del régimen general", _vat_rows(m, f, True))
    m.add("110", "Pendiente de compensar de periodos anteriores", carried)
    used = m.add("78", "Se compensa en este periodo", min(carried, max(result, ZERO)))
    m.add("87", "Queda para periodos posteriores", carried - used)
    m.add("71", "Resultado (negativo: a compensar)", result - used)
    return m


def next_carry(boxes: dict[str, Decimal], refund: bool) -> Decimal:
    """Lo que se podrá compensar en el periodo siguiente. Si se pide la devolución, no se compensa."""
    return boxes["87"] + (ZERO if refund else max(-boxes["71"], ZERO))


def model_390(f: VatFigures, quarters: list[TaxModel]) -> TaxModel:
    m = TaxModel("390", "Resumen anual de IVA")
    total = m.add("", "Resultado del año", _vat_rows(m, f, False))
    parts = [q.get("46") for q in quarters]
    for n, value in enumerate(parts, start=1):
        m.add("", f"Resultado del trimestre {n} (casilla 46)", value)
    if _sum(parts) != total:
        m.notes.append("La suma de los trimestres no coincide con el año. Revise los parámetros.")
    return m


# ---------------------------------------------------------------- IRPF (130)
def irpf_figures(sales: list[SalesEntry], purchases: list[PurchaseEntry], assets: list[FixedAsset],
                 start: date, end: date) -> tuple[Decimal, Decimal]:
    """(ingresos, gastos) del periodo, con la amortización y sin los gastos de difícil justificación."""
    income = _sum(e.base for e in sales)
    expenses = _sum(ln.deductible_expense for _, _, lines in purchases for ln in lines)
    return income, expenses + _sum(a.deductible(start, end) for a in assets)


def provisions(net: Decimal, params: dict) -> Decimal:
    if not params["irpf_simplified"] or net <= 0:
        return ZERO
    return min(round2(net * params["provisions_pct"] / HUNDRED), params["provisions_max"])


def low_income_cut(prior_net: Decimal | None, params: dict) -> Decimal:
    if prior_net is not None:
        for n in range(1, 5):
            if prior_net <= params[f"low_income_{n}_max"]:
                return params[f"low_income_{n}_cut"]
    return ZERO


def model_130(income: Decimal, expenses: Decimal, previous: list[dict[str, Decimal]],
              prior_net: Decimal | None, params: dict) -> TaxModel:
    """Acumulado desde enero. `previous`: casillas de los trimestres anteriores del mismo año.
    `prior_net`: rendimiento neto del año anterior, si se conoce."""
    m = TaxModel("130", "Pago fraccionado del IRPF")
    hard = provisions(income - expenses, params)
    m.add("01", "Ingresos desde enero", income)
    m.add("02", "Gastos desde enero", expenses + hard)
    if params["irpf_simplified"]:
        m.add("", "   de ellos, de difícil justificación", hard)
    net = m.add("03", "Rendimiento neto", income - expenses - hard)
    share = m.add("04", f"{params['instalment_pct']:.0f} % del rendimiento",
                  round2(max(net, ZERO) * params["instalment_pct"] / HUNDRED))
    paid = m.add("05", "Pagos de trimestres anteriores", _sum(max(p["07"], ZERO) for p in previous))
    m.add("06", "Retenciones soportadas", ZERO)
    partial = m.add("07", "Pago fraccionado previo", share - paid)
    m.add("12", "Suma de pagos previos", max(partial, ZERO))
    cut = m.add("13", "Reducción por rendimientos bajos del año anterior", low_income_cut(prior_net, params))
    after = m.add("14", "Diferencia", max(partial, ZERO) - cut)
    pool = _sum(max(-p["19"], ZERO) - p["15"] for p in previous)
    used = m.add("15", "Resultados negativos anteriores", min(max(pool, ZERO), max(after, ZERO)))
    m.add("19", "Resultado", after - used)
    if prior_net is None:
        m.notes.append("Falta el rendimiento neto del año anterior: si fue de "
                       f"{params['low_income_4_max']:.0f} € o menos, el pago se reduce (casilla 13).")
    return m


# ---------------------------------------------------------------- retenciones (111 y 115)
@dataclass
class WithheldInvoice:
    model: str                               # 111 profesionales, 115 alquileres
    supplier_id: int
    base: Decimal
    withheld: Decimal
    payable: Decimal
    payments: list[tuple[date, Decimal]] = field(default_factory=list)


def withholding_models(invoices: list[WithheldInvoice], start: date, end: date) -> list[TaxModel]:
    """Se retiene al pagar, no al recibir la factura. Un pago parcial retiene en proporción."""
    acc: dict[str, list] = {}
    for inv in invoices:
        if inv.payable <= 0:
            continue
        before, until = (min(_sum(a for d, a in inv.payments if d < limit) / inv.payable, Decimal(1))
                         for limit in (start, end + timedelta(days=1)))
        if until == before:
            continue
        base, withheld = (round2(v * until) - round2(v * before) for v in (inv.base, inv.withheld))
        a = acc.setdefault(inv.model, [set(), ZERO, ZERO])
        a[0].add(inv.supplier_id)
        a[1] += base
        a[2] += withheld
    out = []
    for code, title, boxes in (("111", "Retenciones a profesionales", ("07", "08", "09", "30")),
                               ("115", "Retenciones de alquileres", ("01", "02", "03", "05"))):
        if code in acc:
            who, base, withheld = acc[code]
            m = TaxModel(code, title)
            m.add(boxes[0], "Número de perceptores", Decimal(len(who)))
            m.add(boxes[1], "Importe de las facturas pagadas, sin IVA", base)
            m.add(boxes[2], "Retenciones", withheld)
            m.add(boxes[3], "Resultado a ingresar", withheld)
            out.append(m)
    return out


# ---------------------------------------------------------------- operaciones con terceros (347)
@dataclass
class ThirdParty:
    kind: str                                 # venta | compra
    tax_id: str
    name: str
    quarters: list[Decimal] = field(default_factory=lambda: [ZERO] * 4)
    cash: Decimal = ZERO

    @property
    def total(self) -> Decimal:
        return _sum(self.quarters)


def third_parties(sales: list[SalesEntry], purchases: list[PurchaseEntry], cash: dict[int, Decimal],
                  params: dict) -> list[ThirdParty]:
    """Quienes superan el límite anual, IVA incluido. No entran las facturas con retención, que ya se
    declaran aparte, ni los recibos sin factura. `cash`: cobros en efectivo por cliente."""
    acc: dict[tuple, ThirdParty] = {}
    customers: dict[tuple, set[int]] = defaultdict(set)
    for e in sales:
        key = ("venta", e.tax_id or f"#{e.customer_id}")
        t = acc.setdefault(key, ThirdParty("venta", e.tax_id, e.name))
        t.quarters[quarter_of(e.tax_date) - 1] += e.base + e.vat
        customers[key].add(e.customer_id)
    for inv, tax_id, _ in purchases:
        if inv.kind == "factura" and not inv.withholding_total:
            t = acc.setdefault(("compra", tax_id or f"#{inv.supplier_id}"),
                               ThirdParty("compra", tax_id, inv.supplier_name or ""))
            t.quarters[quarter_of(inv.posted_on) - 1] += inv.total
    for key, ids in customers.items():
        acc[key].cash = _sum(cash.get(i, ZERO) for i in ids)
    chosen = [t for t in acc.values() if abs(t.total) > params["operations_347_min"]]
    for t in chosen:
        if t.cash <= params["cash_347_min"]:
            t.cash = ZERO
    return sorted(chosen, key=lambda t: (t.kind != "venta", t.name))


# ---------------------------------------------------------------- calendario
@dataclass
class Deadline:
    model: str
    title: str
    year: int
    quarter: int                              # 0 = todo el año
    opens: date
    due: date
    filed_on: date | None = None
    can_file: bool = True

    @property
    def period(self) -> str:
        return f"{self.quarter}.º trimestre de {self.year}" if self.quarter else f"Año {self.year}"


def business_day(d: date) -> date:
    """Si cae en fin de semana, el lunes. Los festivos no se tienen en cuenta: el plazo real puede ser posterior."""
    return d + timedelta(days={5: 2, 6: 1}.get(d.weekday(), 0))


def deadlines(year: int, *, annual_vat: bool, instalments: bool, withholdings: set[tuple[str, int]],
              has_347: bool) -> list[Deadline]:
    """Plazos de lo que se declara sobre ese año. `withholdings`: (modelo, trimestre) con retenciones."""
    out = []

    def add(model, title, quarter, opens, due, can_file=True):
        out.append(Deadline(model, title, year, quarter, opens, business_day(due), can_file=can_file))
    january = date(year + 1, 1, 1)
    for q in range(1, 5):
        opens = quarter_range(year, q)[1] + timedelta(days=1)
        last = opens.replace(day=30 if q == 4 else 20)
        if not annual_vat:
            add("303", "IVA trimestral", q, opens, last)
        elif q < 4:
            add("303", "Cargo a cuenta del IVA anual", q, opens, last, can_file=False)
        if instalments:
            add("130", "Pago fraccionado del IRPF", q, opens, last)
        for model, title in (("111", "Retenciones a profesionales"), ("115", "Retenciones de alquileres")):
            if (model, q) in withholdings:
                add(model, title, q, opens, opens.replace(day=20))
    if annual_vat:
        add("303", "Declaración anual de IVA", 0, january, january.replace(day=30))
    else:
        add("390", "Resumen anual de IVA", 0, january, january.replace(day=30))
    if has_347:
        add("347", "Operaciones con terceros", 0, date(year + 1, 2, 1), date(year + 1, 3, 1) - timedelta(days=1))
    return sorted(out, key=lambda d: (d.due, d.model))


OVERDUE_DAYS = 30


def alerts(items: list[Deadline], today: date, days: int) -> list[Deadline]:
    """Lo que vence pronto o venció hace poco y no consta como presentado."""
    return [d for d in items if d.filed_on is None and d.due - timedelta(days=days) <= today
            and today <= d.due + timedelta(days=OVERDUE_DAYS if d.can_file else 0)]
