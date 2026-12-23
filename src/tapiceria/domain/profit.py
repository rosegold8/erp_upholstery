"""Rentabilidad de los trabajos entregados (Python puro).

El margen es el ingreso sin IVA menos el material. Las horas no se restan, porque el programa no conoce su coste:
el margen por hora dice cuánto deja cada hora para pagar el trabajo y los gastos generales.
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from .tax import round2

ZERO = Decimal("0.00")
OTHER = "Otros trabajos"


@dataclass(frozen=True)
class JobProfit:
    """Un trabajo, o la suma de varios."""
    income: Decimal = ZERO                 # línea del pedido, sin IVA
    material: Decimal = ZERO
    minutes: int = 0
    code: str = ""
    customer: str = ""
    description: str = ""
    kind: str = OTHER                      # tipo de pieza
    delivered_on: date | None = None       # vacío: sigue en el taller
    order_number: str = ""
    order_total: Decimal = ZERO            # base del pedido entero
    invoiced: Decimal | None = None        # base facturada, menos lo rectificado; vacío si no se ha facturado
    has_estimate: bool = False             # presupuestaba material
    has_material: bool = False             # se anotó alguno
    untimed_margin: Decimal = ZERO         # en una suma, el margen de los trabajos sin tiempo anotado

    @property
    def margin(self) -> Decimal:
        return self.income - self.material

    @property
    def margin_pct(self) -> Decimal | None:
        """Sobre el ingreso."""
        return round2(self.margin * 100 / self.income) if self.income > 0 else None

    @property
    def hours(self) -> Decimal:
        return round2(Decimal(self.minutes) / 60)

    @property
    def per_hour(self) -> Decimal | None:
        return round2((self.margin - self.untimed_margin) * 60 / self.minutes) if self.minutes else None


def add_up(jobs: list[JobProfit]) -> JobProfit:
    return JobProfit(sum((j.income for j in jobs), ZERO), sum((j.material for j in jobs), ZERO),
                     sum(j.minutes for j in jobs),
                     untimed_margin=sum((j.margin for j in jobs if not j.minutes), ZERO))


def by_kind(jobs: list[JobProfit]) -> list[tuple[str, int, JobProfit]]:
    """(tipo, trabajos, suma), primero los que más dejan."""
    groups: dict[str, list[JobProfit]] = defaultdict(list)
    for j in jobs:
        groups[j.kind].append(j)
    out = [(k, len(v), add_up(v)) for k, v in groups.items()]
    return sorted(out, key=lambda g: (-g[2].margin, g[0]))


def warnings(jobs: list[JobProfit], money) -> list[tuple[str, str]]:
    """Lo que puede hacer que el margen no sea real."""
    out = []
    missing = [j.code for j in jobs if j.has_estimate and not j.has_material]
    if missing:
        out.append(("Sin material anotado; su margen sale demasiado alto", ", ".join(missing)))
    no_time = [j.code for j in jobs if not j.minutes]
    if no_time:
        out.append(("Sin tiempo anotado; no cuentan en el margen por hora", ", ".join(no_time)))
    different = {j.order_number: j for j in jobs if j.invoiced is not None and j.invoiced != j.order_total}
    if different:
        out.append(("Facturados por un importe distinto del pedido; aquí cuenta el del pedido", ", ".join(
            f"{n} (pedido {money(j.order_total)}, facturado {money(j.invoiced)})" for n, j in different.items())))
    return out
