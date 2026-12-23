"""Datos fiscales de la empresa (Python puro)."""
from __future__ import annotations

from dataclasses import dataclass, replace

from ..core.errors import ValidationError
from . import validators as v

FIELDS = ("name", "tax_id", "address", "postal_code", "city", "province", "phone", "email",
          "website", "iban", "payment_terms")


@dataclass
class Company:
    name: str = ""
    tax_id: str = ""
    address: str = ""
    postal_code: str = ""
    city: str = ""
    province: str = ""
    phone: str = ""
    email: str = ""
    website: str = ""
    iban: str = ""                     # sin espacios
    payment_terms: str = ""
    logo: bytes | None = None          # PNG ya normalizado

    @property
    def place(self) -> str:
        """Código postal, población y provincia en una línea."""
        text = " ".join(p for p in (self.postal_code, self.city) if p)
        return f"{text} ({self.province})" if self.province and self.province != self.city else text

    def as_header(self) -> dict:
        """Datos para la cabecera de los PDF y Excel."""
        out = {f"company_{f}": getattr(self, f) for f in FIELDS}
        out.update(company_place=self.place, company_logo=self.logo)
        return out


def clean_company(c: Company) -> Company:
    """Valida lo que una factura completa exige del emisor: nombre, NIF y domicilio."""
    def text(value, label, limit, required=True):
        s = (value or "").strip()
        if required and not s:
            raise ValidationError(f"{label}: este dato es obligatorio para emitir facturas.")
        if len(s) > limit:
            raise ValidationError(f"{label}: no puede superar los {limit} caracteres.")
        return s

    name = text(c.name, "Nombre fiscal", 150)
    tax_id = v.validate_tax_id(text(c.tax_id, "NIF", 20)) or ""
    address = text(c.address, "Dirección", 200)
    postal_code = v.validate_postal_code(text(c.postal_code, "Código postal", 10)) or ""
    return replace(c, name=name, tax_id=tax_id, address=address, postal_code=postal_code,
                   city=text(c.city, "Población", 80),
                   province=text(c.province, "Provincia", 60, required=False),
                   phone=v.validate_phone(c.phone) or "", email=v.validate_email(c.email) or "",
                   website=text(c.website, "Página web", 120, required=False), iban=v.validate_iban(c.iban) or "",
                   payment_terms=text(c.payment_terms, "Condiciones de pago", 300, required=False))
