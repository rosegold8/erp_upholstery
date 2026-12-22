"""Diferencias entre dos versiones de un registro, para el registro de cambios (Python puro)."""
from __future__ import annotations


def _plain(value):
    """Texto estable para guardar en JSON. Los importes se guardan tal cual, sin pasar por float."""
    return value if value is None or isinstance(value, (bool, int, str)) else str(value)


def diff(old, new, fields: tuple[str, ...]) -> dict[str, list]:
    """Campo -> [valor anterior, valor nuevo], solo de los campos que han cambiado."""
    return {f: [_plain(getattr(old, f)), _plain(getattr(new, f))]
            for f in fields if getattr(old, f) != getattr(new, f)}
