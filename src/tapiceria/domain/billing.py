"""Registro de facturación encadenado, con la huella que define la Agencia Tributaria (Python puro).

Cada registro incluye la huella del anterior, de modo que alterar, quitar o cambiar de orden uno
rompe la cadena. Formato: «Detalle de las especificaciones técnicas para la generación de la huella
o hash de los registros de facturación» (Veri*Factu). El programa todavía no envía nada.
"""
from __future__ import annotations

import hashlib
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal

KINDS = ("alta", "anulacion")


@dataclass
class BillingRecord:
    document_id: int
    kind: str
    issuer_tax_id: str
    full_number: str
    issue_date: date
    fiscal_type: str
    vat_total: Decimal                 # con signo: negativo en las rectificativas
    total: Decimal
    prev_hash: str
    generated_at: str                  # ISO 8601 con segundos y huso horario
    hash: str = ""
    id: int | None = None


def timestamp(now: datetime) -> str:
    """Fecha y hora con el huso horario del equipo, por ejemplo 2026-12-22T19:20:30+01:00."""
    return now.astimezone().isoformat(timespec="seconds")


def compute_hash(r: BillingRecord) -> str:
    day = f"{r.issue_date:%d-%m-%Y}"
    if r.kind == "alta":
        fields = (("IDEmisorFactura", r.issuer_tax_id), ("NumSerieFactura", r.full_number),
                  ("FechaExpedicionFactura", day), ("TipoFactura", r.fiscal_type),
                  ("CuotaTotal", f"{r.vat_total:.2f}"), ("ImporteTotal", f"{r.total:.2f}"),
                  ("Huella", r.prev_hash), ("FechaHoraHusoGenRegistro", r.generated_at))
    else:
        fields = (("IDEmisorFacturaAnulada", r.issuer_tax_id),
                  ("NumSerieFacturaAnulada", r.full_number),
                  ("FechaExpedicionFacturaAnulada", day), ("Huella", r.prev_hash),
                  ("FechaHoraHusoGenRegistro", r.generated_at))
    text = "&".join(f"{k}={v.strip()}" for k, v in fields)
    return hashlib.sha256(text.encode("utf-8")).hexdigest().upper()


def chain_problems(records: list[BillingRecord], count: int, last_hash: str) -> list[str]:
    """Errores de la cadena; lista vacía si está intacta. `count` y `last_hash` se guardan aparte
    para detectar también que falten los últimos registros."""
    out, prev = [], ""
    for r in records:
        if r.prev_hash != prev:
            out.append(f"{r.full_number}: no enlaza con el registro anterior.")
        if compute_hash(r) != r.hash:
            out.append(f"{r.full_number}: el registro se ha modificado después de emitirse.")
        prev = r.hash
    if len(records) != count or prev != last_hash:
        out.append("Falta o sobra algún registro al final de la cadena.")
    return out
