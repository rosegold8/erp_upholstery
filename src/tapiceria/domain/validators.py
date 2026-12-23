"""Validadores de datos (Python puro, sin BD). Lanzan ValidationError con mensaje en español."""
from __future__ import annotations

import re

from ..core.errors import ValidationError

_NIF_LETTERS = "TRWAGMYFPDXBNJZSQVHLCKE"
_CIF_CONTROL_LETTERS = "JABCDEFGHI"
_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]{2,}$")
_PHONE_RE = re.compile(r"^\+?[0-9 .\-()]{6,20}$")


def normalize_tax_id(value: str | None) -> str | None:
    if value is None:
        return None
    v = re.sub(r"[\s\-.]", "", value).upper()
    return v or None


def is_valid_tax_id(tax_id: str) -> bool:
    """Valida NIF, NIE o CIF español (ya normalizado)."""
    t = tax_id
    if re.fullmatch(r"\d{8}[A-Z]", t):  # NIF
        return _NIF_LETTERS[int(t[:8]) % 23] == t[8]
    if re.fullmatch(r"[XYZ]\d{7}[A-Z]", t):  # NIE
        num = int(str("XYZ".index(t[0])) + t[1:8])
        return _NIF_LETTERS[num % 23] == t[8]
    if re.fullmatch(r"[ABCDEFGHJNPQRSUVW]\d{7}[0-9A-J]", t):  # CIF
        digits = t[1:8]
        even = sum(int(d) for d in digits[1::2])
        odd = sum(sum(divmod(int(d) * 2, 10)) for d in digits[0::2])
        control = (10 - (even + odd) % 10) % 10
        letter = _CIF_CONTROL_LETTERS[control]
        if t[0] in "PQRSNW":
            return t[8] == letter
        if t[0] in "ABEH":
            return t[8] == str(control)
        return t[8] in (str(control), letter)
    return False


def validate_tax_id(value: str | None) -> str | None:
    """Devuelve el NIF/CIF normalizado o None si está vacío (es opcional)."""
    t = normalize_tax_id(value)
    if t is None:
        return None
    if not is_valid_tax_id(t):
        raise ValidationError("El NIF/CIF/NIE no es válido.")
    return t


def validate_email(value: str | None) -> str | None:
    v = (value or "").strip()
    if not v:
        return None
    if not _EMAIL_RE.match(v) or len(v) > 120:
        raise ValidationError("El correo electrónico no es válido.")
    return v


def validate_phone(value: str | None) -> str | None:
    v = (value or "").strip()
    if not v:
        return None
    if not _PHONE_RE.match(v):
        raise ValidationError("El teléfono no es válido (use cifras, espacios, + o -).")
    return v


def validate_iban(value: str | None) -> str | None:
    """IBAN sin espacios, con sus dígitos de control comprobados (ISO 13616)."""
    v = re.sub(r"[\s\-]", "", value or "").upper()
    if not v:
        return None
    if (not re.fullmatch(r"[A-Z]{2}\d{2}[A-Z0-9]{11,30}", v) or (v.startswith("ES") and len(v) != 24)
            or int("".join(str(int(c, 36)) for c in v[4:] + v[:4])) % 97 != 1):
        raise ValidationError("El IBAN no es válido. Cópielo completo, con las letras del principio.")
    return v


def validate_postal_code(value: str | None) -> str | None:
    v = (value or "").strip()
    if not v:
        return None
    if not re.fullmatch(r"\d{5}", v):
        raise ValidationError("El código postal debe tener 5 cifras.")
    return v
