"""Informes: ventas por periodo, stock valorado y cuentas pendientes.

Cada método devuelve un `Report` neutro; PDF y Excel se generan aparte (reports/).
"""
from __future__ import annotations

from collections import defaultdict
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from typing import Callable

from ..core import permissions
from ..core.errors import ValidationError
from ..core.models import User
from ..domain.reports import (AGING_BUCKETS, Column, Report, aging_bucket, fmt_money, month_label)
from ..domain.profit import add_up, by_kind, warnings
from .company import get_company

PROFIT_GROUP_BY = ("trabajo", "tipo")
EXPENSES_GROUP_BY = ("documento", "categoria")
GROUP_BY = ("documento", "mes", "cliente")
PENDING_KINDS = ("clientes", "proveedores")
_ALL = 1_000_000
CENT = Decimal("0.01")


def _money(d: Decimal) -> Decimal:
    return Decimal(d).quantize(CENT, rounding=ROUND_HALF_UP)


class ReportsService:
    def __init__(self, uow_factory: Callable, today: Callable[[], date] = date.today):
        self._uow = uow_factory
        self._today = today

    def company_info(self, actor: User) -> dict:
        permissions.require(actor.role, "informes.ver")
        with self._uow() as uow:
            return get_company(uow).as_header()

    def categories(self, actor: User):
        """Categorías activas, para el filtro del informe de stock."""
        permissions.require(actor.role, "informes.ver")
        with self._uow() as uow:
            return uow.categories.list()

    # ------------------------------------------------------------------ ventas
    def sales_report(self, actor: User, date_from: date, date_to: date,
                     group_by: str = "documento") -> Report:
        """Facturas y rectificativas emitidas en el periodo (las rectificativas restan)."""
        permissions.require(actor.role, "informes.ver")
        if date_from > date_to:
            raise ValidationError("La fecha inicial no puede ser posterior a la final.")
        if group_by not in GROUP_BY:
            raise ValidationError("Agrupación no válida.")
        with self._uow() as uow:
            docs = []
            for t in ("factura", "rectificativa"):
                docs += uow.sales.search(t, None, None, "", date_from, date_to, _ALL)
            vat = uow.sales.vat_breakdown(date_from, date_to)
        docs = [d for d in docs if d.status in ("emitido", "anulado") and d.issue_date
                and date_from <= d.issue_date <= date_to]
        docs.sort(key=lambda d: (d.issue_date, d.series or "", d.number or 0))
        sign = lambda d: Decimal(1) if d.doc_type == "factura" else Decimal(-1)

        money_cols = lambda: [Column("Base imponible", "money"), Column("IVA", "money"),
                              Column("Total", "money")]
        if group_by == "documento":
            cols = [Column("Fecha", "date", 0.9), Column("Número", "text", 1.2),
                    Column("Tipo", "text", 1.2), Column("Cliente", "text", 2.6),
                    Column("NIF/CIF", "text", 1.1)] + money_cols()
            rows = [(d.issue_date, d.full_number, "Factura" if d.doc_type == "factura"
                     else "Rectificativa", d.customer_name or "", d.customer_tax_id or "",
                     sign(d) * d.subtotal, sign(d) * d.vat_total, sign(d) * d.total) for d in docs]
            first = 5
        elif group_by == "mes":
            acc: dict = defaultdict(lambda: [0, Decimal(0), Decimal(0), Decimal(0)])
            for d in docs:
                a = acc[(d.issue_date.year, d.issue_date.month)]
                a[0] += 1
                a[1] += sign(d) * d.subtotal
                a[2] += sign(d) * d.vat_total
                a[3] += sign(d) * d.total
            cols = [Column("Mes", "text", 2), Column("Documentos", "int", 1)] + money_cols()
            rows = [(month_label(date(y, m, 1)), *acc[(y, m)]) for (y, m) in sorted(acc)]
            first = 2
        else:
            acc = defaultdict(lambda: [0, Decimal(0), Decimal(0), Decimal(0)])
            names: dict = {}
            for d in docs:
                a = acc[d.customer_id]
                names[d.customer_id] = (d.customer_name or "", d.customer_tax_id or "")
                a[0] += 1
                a[1] += sign(d) * d.subtotal
                a[2] += sign(d) * d.vat_total
                a[3] += sign(d) * d.total
            cols = [Column("Cliente", "text", 3), Column("NIF/CIF", "text", 1.2),
                    Column("Documentos", "int", 1)] + money_cols()
            rows = [(*names[c], *acc[c]) for c in sorted(acc, key=lambda c: -acc[c][3])]
            first = 3
        totals = [None] * len(cols)
        totals[0] = "TOTAL"
        for i in range(first, len(cols)):
            totals[i] = sum((r[i] for r in rows), Decimal(0))
        if group_by != "documento":
            totals[first - 1] = sum(r[first - 1] for r in rows)
        summary = [(f"IVA {rate:.0f} %", f"base {fmt_money(base)} · cuota {fmt_money(cuota)}")
                   for rate, base, cuota in vat]
        return Report(
            title="Ventas por periodo",
            subtitle=f"Del {date_from:%d/%m/%Y} al {date_to:%d/%m/%Y} · facturas y rectificativas "
                     f"emitidas · agrupado por {group_by}",
            columns=cols, rows=rows, totals=tuple(totals),
            summary=[("Desglose de IVA", "")] + summary if summary else [],
            generated_on=self._today())

    # ------------------------------------------------------------------ gastos
    def expenses_report(self, actor: User, date_from: date, date_to: date,
                        group_by: str = "documento") -> Report:
        """Facturas recibidas y gastos por fecha de registro, con lo deducible de cada uno."""
        permissions.require(actor.role, "informes.ver")
        if date_from > date_to:
            raise ValidationError("La fecha inicial no puede ser posterior a la final.")
        if group_by not in EXPENSES_GROUP_BY:
            raise ValidationError("Agrupación no válida.")
        with self._uow() as uow:
            data = uow.expenses.with_lines(date_from, date_to)

        def amounts(lines):
            base = sum((ln.base for ln in lines), Decimal(0))
            vat = sum((ln.line_vat for ln in lines), Decimal(0))
            return (base, vat, base + vat, sum((ln.deductible_vat for ln in lines), Decimal(0)),
                    sum((ln.deductible_expense for ln in lines), Decimal(0)))
        if group_by == "documento":
            cols = [Column("Registro", "date", 0.9), Column("Fecha", "date", 0.9),
                    Column("Número", "text", 1.2), Column("Proveedor", "text", 2), Column("NIF/CIF", "text", 1.1)]
            rows = [(i.posted_on, i.invoice_date, i.display_number, i.supplier_name or "", nif, *amounts(lines))
                    for i, nif, lines in data]
        else:
            acc: dict = defaultdict(list)
            for _, _, lines in data:
                for ln in lines:
                    acc[ln.category_name].append(ln)
            cols = [Column("Categoría", "text", 3)]
            rows = [(name, *amounts(acc[name])) for name in sorted(acc)]
        first = len(cols)
        cols += [Column(h, "money") for h in ("Base", "IVA", "Total", "IVA deducible", "Gasto deducible")]
        totals = ("TOTAL", *[None] * (first - 1),
                  *(sum((r[i] for r in rows), Decimal(0)) for i in range(first, len(cols))))
        return Report(
            title="Gastos por periodo",
            subtitle=f"Registrados del {date_from:%d/%m/%Y} al {date_to:%d/%m/%Y} · los bienes de inversión "
                     "no cuentan como gasto: se deducen por su amortización",
            columns=cols, rows=rows, totals=totals, generated_on=self._today())

    def assets_report(self, actor: User, year: int) -> Report:
        """Bienes de inversión con su amortización del año."""
        permissions.require(actor.role, "informes.ver")
        start, end = date(year, 1, 1), date(year, 12, 31)
        with self._uow() as uow:
            assets = [a for a in uow.expenses.assets() if a.start_date <= end]
        cols = [Column("Bien", "text", 2.6), Column("Proveedor", "text", 1.8), Column("Desde", "date", 1),
                Column("Valor", "money", 1.1), Column("% anual", "qty", 0.8),
                Column(f"Amortización {year}", "money", 1.2), Column("Acumulada", "money", 1.1),
                Column("Pendiente", "money", 1.1)]
        rows = [(a.description, a.supplier_name, a.start_date, a.value, a.annual_pct, a.in_period(start, end),
                 a.accumulated(end), a.value - a.accumulated(end)) for a in assets]
        total = lambda i: sum((r[i] for r in rows), Decimal(0))
        return Report(
            title="Bienes de inversión",
            subtitle=f"Amortización lineal a 31/12/{year}, por días desde la puesta en marcha",
            columns=cols, rows=rows, totals=("TOTAL", None, None, total(3), None, total(5), total(6), total(7)),
            generated_on=self._today())

    # ------------------------------------------------------------ rentabilidad
    def profit_report(self, actor: User, date_from: date, date_to: date, group_by: str = "trabajo",
                      include_open: bool = False) -> Report:
        """Ingreso, material, horas y margen de los trabajos entregados en el periodo."""
        permissions.require(actor.role, "informes.ver")
        permissions.require(actor.role, "presupuestos.ver_margen")
        if date_from > date_to:
            raise ValidationError("La fecha inicial no puede ser posterior a la final.")
        if group_by not in PROFIT_GROUP_BY:
            raise ValidationError("Agrupación no válida.")
        with self._uow() as uow:
            jobs = uow.work.profits(date_from, date_to, include_open)
        amounts = lambda j: (j.income, j.material, j.margin, j.margin_pct, j.hours, j.per_hour)  # noqa: E731
        if group_by == "trabajo":
            cols = [Column("Entrega", "date", 1), Column("Orden", "text", 0.8), Column("Cliente", "text", 1.7),
                    Column("Trabajo", "text", 2.2)]
            rows = [(j.delivered_on or "En el taller", j.code, j.customer, j.description, *amounts(j)) for j in jobs]
            head = ("TOTAL", None, None, None)
        else:
            cols = [Column("Tipo de trabajo", "text", 2.5), Column("Trabajos", "int", 0.8)]
            rows = [(kind, n, *amounts(j)) for kind, n, j in by_kind(jobs)]
            head = ("TOTAL", len(jobs))
        cols += [Column("Ingreso", "money", 1.1), Column("Material", "money", 1.1), Column("Margen", "money", 1.1),
                 Column("Margen %", "qty", 0.8), Column("Horas", "qty", 0.7), Column("Margen por hora", "money", 1.1)]
        return Report(
            title="Rentabilidad de los trabajos",
            subtitle=f"Entregados del {date_from:%d/%m/%Y} al {date_to:%d/%m/%Y}"
                     + (" y los que siguen en el taller" if include_open else "")
                     + " · importes sin IVA · el margen es el ingreso menos el material: con él se pagan las horas y "
                       "los gastos generales",
            columns=cols, rows=rows, totals=(*head, *amounts(add_up(jobs))), summary=warnings(jobs, fmt_money),
            generated_on=self._today())

    # ------------------------------------------------------------------- stock
    def stock_report(self, actor: User, category_id: int | None = None,
                     include_zero: bool = False, include_inactive: bool = False) -> Report:
        """Existencias actuales valoradas a precio de coste (último coste de compra)."""
        permissions.require(actor.role, "informes.ver")
        with self._uow() as uow:
            products = uow.products.search("", category_id, include_inactive, False, _ALL)
            cat_name = None
            if category_id is not None:
                c = uow.categories.get(category_id)
                cat_name = c.name if c else None
        products = [p for p in products if p.kind == "producto"
                    and (include_zero or p.stock != 0)]
        cols = [Column("Referencia", "text", 1.1), Column("Producto", "text", 2.8),
                Column("Categoría", "text", 1.5), Column("Ud.", "text", 0.5),
                Column("Stock", "qty", 1), Column("Coste unit.", "money", 1.1),
                Column("Valor coste", "money", 1.2), Column("Precio venta", "money", 1.1),
                Column("Valor venta", "money", 1.2)]
        rows = [(p.reference, p.name, p.category_name or "", p.unit, p.stock, p.cost_price,
                 _money(p.stock * p.cost_price), p.sale_price, _money(p.stock * p.sale_price))
                for p in products]
        totals = ("TOTAL", None, None, None, None, None,
                  sum((r[6] for r in rows), Decimal(0)), None,
                  sum((r[8] for r in rows), Decimal(0)))
        flt = [f"categoría {cat_name}" if cat_name else "todas las categorías"]
        if include_zero:
            flt.append("incluye sin existencias")
        if include_inactive:
            flt.append("incluye productos de baja")
        return Report(
            title="Stock valorado",
            subtitle=f"Existencias a {self._today():%d/%m/%Y} · valoración a último coste de "
                     f"compra · {', '.join(flt)}",
            columns=cols, rows=rows, totals=totals, generated_on=self._today())

    # --------------------------------------------------------------- pendientes
    def pending_report(self, actor: User, kind: str = "clientes", overdue_only: bool = False,
                       as_of: date | None = None) -> Report:
        """Cuentas pendientes de cobro (clientes) o de pago (proveedores) con su antigüedad."""
        permissions.require(actor.role, "informes.ver")
        if kind not in PENDING_KINDS:
            raise ValidationError("Tipo de informe no válido.")
        as_of = as_of or self._today()
        with self._uow() as uow:
            items = (uow.payments.open_invoices() if kind == "clientes"
                     else uow.payments.open_purchases())
        items = [i for i in items if not overdue_only or i.days_overdue(as_of) > 0]
        items.sort(key=lambda i: (i.due_date or date.max, i.doc_id))
        cust = kind == "clientes"
        cols = [Column("Documento", "text", 1.3), Column("Cliente" if cust else "Proveedor",
                                                         "text", 2.6),
                Column("Fecha", "date", 1), Column("Vencimiento", "date", 1),
                Column("Importe", "money", 1.1), Column("Cobrado" if cust else "Pagado", "money", 1.1),
                Column("Pendiente", "money", 1.1), Column("Días de retraso", "int", 0.9),
                Column("Tramo", "text", 1.3)]
        rows = []
        for i in items:
            d = i.days_overdue(as_of)
            rows.append((i.number, i.party_name, i.doc_date, i.due_date, i.amount, i.paid,
                         i.pending, d, aging_bucket(d)))
        totals = ("TOTAL", None, None, None, sum((r[4] for r in rows), Decimal(0)),
                  sum((r[5] for r in rows), Decimal(0)), sum((r[6] for r in rows), Decimal(0)),
                  None, None)
        buckets = {b: Decimal(0) for b in AGING_BUCKETS}
        for r in rows:
            buckets[r[8]] += r[6]
        summary = [("Antigüedad", "")] + [(b, fmt_money(v)) for b, v in buckets.items()]
        return Report(
            title="Cuentas pendientes de " + ("cobro" if cust else "pago"),
            subtitle=f"A {as_of:%d/%m/%Y}" + (" · solo vencidas" if overdue_only else ""),
            columns=cols, rows=rows, totals=totals, summary=summary, generated_on=self._today())
