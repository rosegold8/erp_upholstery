"""Controles compartidos por varios formularios."""
from __future__ import annotations

from decimal import Decimal

from PySide6.QtWidgets import QComboBox

from ..domain.product import VAT_RATES


class VatCombo(QComboBox):
    """Desplegable con los tipos de IVA. No usa `findData`: Qt compara los Decimal por identidad y no
    encuentra el 21.00 que llega de la base."""

    def __init__(self, rate: Decimal, parent=None):
        super().__init__(parent)
        for r in VAT_RATES:
            self.addItem(f"{r:.0f} %", r)
        self.set_rate(rate)

    def set_rate(self, rate: Decimal) -> None:
        self.setCurrentIndex(VAT_RATES.index(rate))
