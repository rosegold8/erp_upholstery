"""Libros registro de ventas, gastos y bienes de inversión (Python puro)."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from .expenses import ExpenseLine, FixedAsset, SupplierInvoice
from .reports import Column

BOOKS = {"ventas": "Libro de ventas e ingresos", "gastos": "Libro de compras y gastos",
         "inversion": "Libro de bienes de inversión"}


@dataclass
class SalesEntry:
    """Una factura o rectificativa y un tipo de IVA. Las rectificativas van en negativo."""
    fiscal_type: str
    full_number: str
    issue_date: date
    tax_date: date                         # entrega o, si no consta, fecha de la factura
    name: str
    tax_id: str
    vat_rate: Decimal
    base: Decimal
    vat: Decimal


Book = tuple[list[Column], list[tuple]]


def sales_book(entries: list[SalesEntry]) -> Book:
    cols = [Column("Expedición", "date", 0.9), Column("Operación", "date", 0.9), Column("Tipo", "text", 0.5),
            Column("Número", "text", 1.1), Column("NIF/CIF", "text", 1), Column("Cliente", "text", 2),
            Column("% IVA", "qty", 0.6), Column("Base", "money", 1), Column("Cuota", "money", 1),
            Column("Total", "money", 1)]
    return cols, [(e.issue_date, e.tax_date, e.fiscal_type, e.full_number, e.tax_id, e.name, e.vat_rate, e.base,
                   e.vat, e.base + e.vat) for e in entries]


def expenses_book(entries: list[tuple[SupplierInvoice, str, list[ExpenseLine]]]) -> Book:
    cols = [Column("Registro", "date", 0.9), Column("Expedición", "date", 0.9), Column("Número", "text", 1),
            Column("NIF/CIF", "text", 1), Column("Proveedor", "text", 1.6), Column("Concepto", "text", 1.8),
            Column("% IVA", "qty", 0.6), Column("Base", "money", 1), Column("Cuota", "money", 0.9),
            Column("Total", "money", 1), Column("Cuota deducible", "money", 0.9),
            Column("Gasto deducible", "money", 1)]
    return cols, [(i.posted_on, i.invoice_date, i.display_number, nif, i.supplier_name or "", ln.description,
                   ln.vat_rate, ln.base, ln.line_vat, ln.base + ln.line_vat, ln.deductible_vat,
                   ln.deductible_expense) for i, nif, lines in entries for ln in lines]


def assets_book(assets: list[FixedAsset], start: date, end: date) -> Book:
    cols = [Column("En uso desde", "date", 0.9), Column("Bien", "text", 2), Column("Factura", "text", 1),
            Column("Proveedor", "text", 1.6), Column("% anual", "qty", 0.7), Column("Valor", "money", 1),
            Column("Amortización", "money", 1), Column("Acumulada", "money", 1), Column("Pendiente", "money", 1)]
    return cols, [(a.start_date, a.description, a.number or "", a.supplier_name, a.annual_pct, a.value,
                   a.in_period(start, end), a.accumulated(end), a.value - a.accumulated(end))
                  for a in assets if a.start_date <= end]
