"""Impuestos: resúmenes para preparar los modelos, libros registro, calendario y parámetros.

El programa no presenta nada. Cada trimestre parte de los anteriores: si consta lo que se presentó, usa
esas cifras; si no, las que calcula.
"""
from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal
from typing import Callable

from ..core import permissions
from ..core.errors import NotFoundError, ValidationError
from ..core.models import User
from ..domain.accounting import parse_signed_amount
from ..domain.reports import Column, Report
from ..domain.taxes import (PARAMETERS, Deadline, Filing, TaxModel, TaxParameter, alerts, clean_parameter,
                            deadlines, irpf_figures, model_130, model_303, model_390, next_carry, quarter_range,
                            resolve, third_parties, vat_figures, withholding_models)
from .company import get_company

# Casillas que se guardan al registrar una declaración: las que necesitan los periodos siguientes
FILED_BOXES = {"303": ("71", "87"), "130": ("07", "15", "19"), "111": ("30",), "115": ("05",), "390": (), "347": ()}
BOOKS = {"ventas": "Libro de ventas e ingresos", "gastos": "Libro de compras y gastos",
         "inversion": "Libro de bienes de inversión"}


def get_param(uow, name: str, on: date) -> Decimal:
    return resolve(uow.taxes.parameters(), on)[name]


class _Period:
    """Datos de un cálculo, leídos dentro de una transacción."""

    def __init__(self, uow):
        self.uow = uow
        self.parameters = uow.taxes.parameters()
        self.filings = uow.taxes.filings()

    def params(self, on: date) -> dict[str, Decimal]:
        return resolve(self.parameters, on)

    def vat(self, start: date, end: date):
        return vat_figures(self.uow.taxes.sales(start, end), self.uow.expenses.with_lines(start, end),
                           self.params(end))

    def models_303(self, year: int, last_quarter: int) -> list[TaxModel]:
        """Trimestres de ese año, arrastrando lo pendiente de compensar desde el primer documento."""
        first = self.uow.taxes.first_date()
        filed_years = [y for m, y, _ in self.filings if m == "303"]
        start_year = min([year, *filed_years, *([first.year] if first else [])])
        carried, out = Decimal("0.00"), []
        for y in range(start_year, year + 1):
            for q in range(1, (last_quarter if y == year else 4) + 1):
                m = model_303(self.vat(*quarter_range(y, q)), carried)
                filing = self.filings.get(("303", y, q))
                boxes = filing.filed if filing else {c: m.get(c) for c in FILED_BOXES["303"]}
                carried = next_carry(boxes, bool(filing and filing.refund))
                if y == year:
                    out.append(m)
        return out

    def model_130(self, year: int, quarter: int) -> TaxModel:
        start = date(year, 1, 1)
        prior = self.uow.settings.get(f"irpf_prior_net_{year}")
        previous: list[dict] = []
        assets = self.uow.expenses.assets()
        for q in range(1, quarter + 1):
            end = quarter_range(year, q)[1]
            income, expenses = irpf_figures(
                self.uow.taxes.sales(start, end), self.uow.expenses.with_lines(start, end, "invoice_date"),
                assets, start, end)
            m = model_130(income, expenses, previous, Decimal(prior) if prior else None, self.params(end))
            filing = self.filings.get(("130", year, q))
            previous.append(filing.filed if filing else {c: m.get(c) for c in FILED_BOXES["130"]})
        return m

    def withholdings(self, year: int, quarter: int) -> list[TaxModel]:
        start, end = quarter_range(year, quarter)
        return withholding_models(self.uow.taxes.withheld_invoices(end), start, end)

    def third_parties(self, year: int):
        start, end = date(year, 1, 1), date(year, 12, 31)
        return third_parties(self.uow.taxes.sales(start, end), self.uow.expenses.with_lines(start, end),
                             self.uow.taxes.cash_by_customer(start, end), self.params(end))


class TaxesService:
    def __init__(self, uow_factory: Callable, today: Callable[[], date] = date.today):
        self._uow = uow_factory
        self._today = today

    # ---------- modelos ----------
    def quarter(self, actor: User, year: int, quarter: int) -> list[TaxModel]:
        """303, 130 y, si hubo retenciones, 111 y 115."""
        permissions.require(actor.role, "fiscal.ver")
        with self._uow() as uow:
            return self._quarter(_Period(uow), year, quarter)

    def _quarter(self, p: _Period, year: int, quarter: int) -> list[TaxModel]:
        params = p.params(quarter_range(year, quarter)[1])
        vat = p.models_303(year, quarter)[-1]
        if params["vat_annual"]:
            vat.notes.append("Declara el IVA una vez al año: este trimestre es solo orientativo.")
        out = [vat]
        if params["irpf_instalments"]:
            out.append(p.model_130(year, quarter))
        out += p.withholdings(year, quarter)
        for m in out:
            self._filing_notes(m, p.filings.get((m.code, year, quarter)))
        return out

    @staticmethod
    def _filing_notes(m: TaxModel, f: Filing | None) -> None:
        if f is None:
            return
        m.notes.insert(0, f"Registrado como presentado el {f.filed_on:%d/%m/%Y}.")
        if any(m.get(c) != v for c, v in f.computed.items()):
            m.notes.insert(1, "ATENCIÓN: los datos de este periodo han cambiado desde que lo presentó. Consulte con "
                              "su gestoría si hay que rectificar la declaración.")
        different = [f"casilla {c}: {v} €" for c, v in f.filed.items() if f.computed.get(c, v) != v]
        if different:
            m.notes.append("Lo presentado no es lo que calculó el programa (" + "; ".join(different) + ").")

    def annual_vat(self, actor: User, year: int) -> TaxModel:
        permissions.require(actor.role, "fiscal.ver")
        with self._uow() as uow:
            p = _Period(uow)
            m = model_390(p.vat(date(year, 1, 1), date(year, 12, 31)), p.models_303(year, 4))
            self._filing_notes(m, p.filings.get(("390", year, 0)))
            return m

    def set_prior_net(self, actor: User, year: int, amount) -> None:
        """Rendimiento neto del año anterior a `year`, para la reducción del 130. Vacío = no se sabe."""
        permissions.require(actor.role, "fiscal.editar")
        value = "" if amount in (None, "") else str(parse_signed_amount(amount, "El rendimiento neto"))
        with self._uow() as uow:
            uow.settings.set(f"irpf_prior_net_{year}", value)
            uow.audit.log(actor.id, "rendimiento_anterior", "settings", year)

    def prior_net(self, actor: User, year: int) -> Decimal | None:
        permissions.require(actor.role, "fiscal.ver")
        with self._uow() as uow:
            value = uow.settings.get(f"irpf_prior_net_{year}")
            return Decimal(value) if value else None

    # ---------- declaraciones presentadas ----------
    def computed_boxes(self, actor: User, model: str, year: int, quarter: int) -> dict[str, Decimal]:
        permissions.require(actor.role, "fiscal.ver")
        with self._uow() as uow:
            return self._computed(_Period(uow), model, year, quarter)

    def _computed(self, p: _Period, model: str, year: int, quarter: int) -> dict[str, Decimal]:
        if model not in FILED_BOXES or (quarter == 0) != (model in ("390", "347") or self._annual_303(p, model, year)):
            raise ValidationError("Ese modelo no se presenta en ese periodo.")
        if quarter == 0:
            return {}
        found = next((m for m in self._quarter(p, year, quarter) if m.code == model), None)
        if found is None:
            raise ValidationError("Ese modelo no tiene nada que declarar en ese periodo.")
        return {c: found.get(c) for c in FILED_BOXES[model]}

    @staticmethod
    def _annual_303(p: _Period, model: str, year: int) -> bool:
        return model == "303" and bool(p.params(date(year, 12, 31))["vat_annual"])

    def register_filing(self, actor: User, model: str, year: int, quarter: int, filed_on: date,
                        amounts: dict[str, object] | None = None, refund: bool = False) -> None:
        """Anota que una declaración se presentó. `amounts`: casillas, si se presentaron otras cifras."""
        permissions.require(actor.role, "fiscal.editar")
        end = quarter_range(year, quarter or 4)[1]
        if not end < filed_on <= self._today():
            raise ValidationError("La fecha de presentación debe ser posterior al periodo y no puede ser futura.")
        if refund and (model != "303" or quarter != 4):
            raise ValidationError("La devolución del IVA solo se pide en el cuarto trimestre.")
        with self._uow() as uow:
            p = _Period(uow)
            computed = self._computed(p, model, year, quarter)
            filed = {c: parse_signed_amount((amounts or {}).get(c, v), f"La casilla {c}") for c, v in computed.items()}
            uow.taxes.save_filing(Filing(model, year, quarter, filed_on, refund, filed, computed), actor.id)
            old = p.filings.get((model, year, quarter))
            changes = {c: [str(old.filed.get(c)), str(v)] for c, v in filed.items()
                       if old.filed.get(c) != v} if old else None
            uow.audit.log(actor.id, "modelo_presentado", "tax_filings", None, f"{model} {year}-{quarter}",
                          changes=changes)

    def remove_filing(self, actor: User, model: str, year: int, quarter: int) -> None:
        permissions.require(actor.role, "fiscal.editar")
        with self._uow() as uow:
            if (model, year, quarter) not in uow.taxes.filings():
                raise NotFoundError("Esa declaración no consta como presentada.")
            uow.taxes.delete_filing(model, year, quarter)
            uow.audit.log(actor.id, "modelo_no_presentado", "tax_filings", None, f"{model} {year}-{quarter}")

    # ---------- informes ----------
    def company_info(self, actor: User) -> dict:
        permissions.require(actor.role, "fiscal.ver")
        with self._uow() as uow:
            return get_company(uow).as_header()

    def model_report(self, m: TaxModel, period: str) -> Report:
        return Report(title=f"Modelo {m.code}: {m.title}", subtitle=f"{period} · borrador para revisar con la gestoría",
                      columns=[Column("Casilla", "text", 0.6), Column("Concepto", "text", 4), Column("Importe", "money", 1.2)],
                      rows=[(b.code, b.label, b.amount) for b in m.boxes],
                      summary=[("Avisos", "")] + [(f"{i}.", n) for i, n in enumerate(m.notes, 1)] if m.notes else [],
                      generated_on=self._today())

    def report_347(self, actor: User, year: int) -> Report:
        permissions.require(actor.role, "fiscal.ver")
        with self._uow() as uow:
            p = _Period(uow)
            rows, params = p.third_parties(year), p.params(date(year, 12, 31))
        missing = [t.name for t in rows if not t.tax_id]
        return Report(
            title="Modelo 347: operaciones con terceros",
            subtitle=f"Año {year} · quienes superan {params['operations_347_min']} €, IVA incluido".replace(".", ","),
            columns=[Column("Tipo", "text", 0.8), Column("NIF/CIF", "text", 1.1), Column("Nombre", "text", 2.4),
                     *(Column(f"{q}.º trim.", "money", 1) for q in range(1, 5)), Column("Total", "money", 1.1),
                     Column("En efectivo", "money", 1)],
            rows=[("Cliente" if t.kind == "venta" else "Proveedor", t.tax_id, t.name, *t.quarters, t.total,
                   t.cash or None) for t in rows],
            summary=[("Falta el NIF de", ", ".join(missing))] if missing else [], generated_on=self._today())

    def book(self, actor: User, kind: str, year: int, quarter: int = 0) -> Report:
        """Libros registro. `quarter` 0 = todo el año."""
        permissions.require(actor.role, "fiscal.ver")
        if kind not in BOOKS:
            raise ValidationError("Ese libro no existe.")
        start, end = quarter_range(year, quarter) if quarter else (date(year, 1, 1), date(year, 12, 31))
        with self._uow() as uow:
            if kind == "ventas":
                cols, rows = _sales_book(uow.taxes.sales(start, end))
            elif kind == "gastos":
                cols, rows = _expenses_book(uow.expenses.with_lines(start, end))
            else:
                cols, rows = _assets_book([a for a in uow.expenses.assets() if a.start_date <= end], start, end)
        summed = [i for i, c in enumerate(cols) if c.kind == "money"]
        totals = ["TOTAL"] + [None] * (len(cols) - 1)
        for i in summed:
            totals[i] = sum((r[i] for r in rows), Decimal("0.00"))
        return Report(title=BOOKS[kind], subtitle=f"Del {start:%d/%m/%Y} al {end:%d/%m/%Y}", columns=cols, rows=rows,
                      totals=tuple(totals), generated_on=self._today())

    # ---------- calendario ----------
    def calendar(self, actor: User, year: int) -> list[Deadline]:
        """Plazos de las declaraciones de ese año."""
        permissions.require(actor.role, "fiscal.ver")
        with self._uow() as uow:
            return self._calendar(_Period(uow), year)

    def _calendar(self, p: _Period, year: int) -> list[Deadline]:
        params = p.params(date(year, 12, 31))
        items = deadlines(year, annual_vat=bool(params["vat_annual"]), instalments=bool(params["irpf_instalments"]),
                          withholdings={(m.code, q) for q in range(1, 5) for m in p.withholdings(year, q)},
                          has_347=bool(p.third_parties(year)))
        for d in items:
            f = p.filings.get((d.model, d.year, d.quarter))
            d.filed_on = f.filed_on if f else None
        return items

    def pending(self, actor: User) -> list[Deadline]:
        """Avisos de hoy. Quien no lleva los impuestos no recibe ninguno."""
        if not permissions.can(actor.role, "fiscal.ver"):
            return []
        today = self._today()
        with self._uow() as uow:
            p = _Period(uow)
            days = int(p.params(today)["alert_days"])
            items = self._calendar(p, today.year - 1)
            if (today + timedelta(days=days)).month > 3:          # antes de abril no vence nada del año en curso
                items += self._calendar(p, today.year)
            return alerts(items, today, days)

    # ---------- parámetros ----------
    def parameters(self, actor: User) -> list[TaxParameter]:
        permissions.require(actor.role, "fiscal.ver")
        order = list(PARAMETERS)
        with self._uow() as uow:
            return sorted(uow.taxes.parameters(), key=lambda p: (order.index(p.name), p.valid_from))

    def set_parameter(self, actor: User, name: str, valid_from: date, value) -> None:
        """Cambia un valor desde una fecha. Los periodos anteriores conservan el suyo."""
        permissions.require(actor.role, "fiscal.editar")
        clean = clean_parameter(TaxParameter(name, valid_from, value))
        with self._uow() as uow:
            before = resolve(uow.taxes.parameters(), valid_from).get(name)
            uow.taxes.set_parameter(clean)
            uow.audit.log(actor.id, "parametro_fiscal", "tax_parameters", None, f"{name} desde {valid_from}",
                          changes={"value": [None if before is None else str(before), str(clean.value)]})


# ---------------------------------------------------------------- libros registro
def _sales_book(entries):
    cols = [Column("Expedición", "date", 0.9), Column("Operación", "date", 0.9), Column("Tipo", "text", 0.5),
            Column("Número", "text", 1.1), Column("NIF/CIF", "text", 1), Column("Cliente", "text", 2),
            Column("% IVA", "qty", 0.6), Column("Base", "money", 1), Column("Cuota", "money", 1),
            Column("Total", "money", 1)]
    return cols, [(e.issue_date, e.tax_date, e.fiscal_type, e.full_number, e.tax_id, e.name, e.vat_rate, e.base,
                   e.vat, e.base + e.vat) for e in entries]


def _expenses_book(entries):
    cols = [Column("Registro", "date", 0.9), Column("Expedición", "date", 0.9), Column("Número", "text", 1),
            Column("NIF/CIF", "text", 1), Column("Proveedor", "text", 1.6), Column("Concepto", "text", 1.8),
            Column("% IVA", "qty", 0.6), Column("Base", "money", 1), Column("Cuota", "money", 0.9),
            Column("Total", "money", 1), Column("Cuota deducible", "money", 0.9),
            Column("Gasto deducible", "money", 1)]
    return cols, [(i.posted_on, i.invoice_date, i.display_number, nif, i.supplier_name or "", ln.description,
                   ln.vat_rate, ln.base, ln.line_vat, ln.base + ln.line_vat,
                   ln.deductible_vat if i.kind == "factura" else Decimal("0.00"), ln.deductible_expense)
                  for i, nif, lines in entries for ln in lines]


def _assets_book(assets, start, end):
    cols = [Column("En uso desde", "date", 0.9), Column("Bien", "text", 2), Column("Factura", "text", 1),
            Column("Proveedor", "text", 1.6), Column("% anual", "qty", 0.7), Column("Valor", "money", 1),
            Column("Amortización", "money", 1), Column("De ella, deducible", "money", 1),
            Column("Acumulada", "money", 1), Column("Pendiente", "money", 1)]
    return cols, [(a.start_date, a.description, a.number or "", a.supplier_name, a.annual_pct, a.value,
                   a.in_period(start, end), a.deductible(start, end), a.accumulated(end),
                   a.value - a.accumulated(end)) for a in assets]
