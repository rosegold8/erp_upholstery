"""FAC-07 y FAC-08: huella y encadenamiento, con los ejemplos de la Agencia Tributaria."""
from dataclasses import replace
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal as D

from tapiceria.domain.billing import BillingRecord, chain_problems, compute_hash, timestamp

H1 = "3C464DAF61ACB827C65FDA19F352A4E3BDC2C640E9E9FC4CC058073F38F12F60"
H2 = "F7B94CFD8924EDFF273501B01EE5153E4CE8F259766F88CF6ACB8935802A2B97"
H3 = "177547C0D57AC74748561D054A9CEC14B4C4EA23D1BEFD6F2E69E3A388F90C68"


def example() -> list[BillingRecord]:
    first = BillingRecord(1, "alta", "89890001K", "12345678/G33", date(2024, 1, 1), "F1",
                          D("12.35"), D("123.45"), "", "2024-01-01T19:20:30+01:00", H1)
    second = replace(first, full_number="12345679/G34", prev_hash=H1, hash=H2,
                     generated_at="2024-01-01T19:20:35+01:00")
    third = replace(second, kind="anulacion", prev_hash=H2, hash=H3,
                    generated_at="2024-01-01T19:20:40+01:00")
    return [first, second, third]


def test_la_huella_coincide_con_los_ejemplos_oficiales():
    assert [compute_hash(r) for r in example()] == [H1, H2, H3]
    assert chain_problems(example(), 3, H3) == []


def test_detecta_cambios_faltas_y_desorden():
    a, b, c = example()
    assert "12345678/G33" in chain_problems([replace(a, total=D("1.00")), b, c], 3, H3)[0]
    # aunque se recalcule la huella del registro alterado, el siguiente deja de enlazar
    forged = replace(a, total=D("1.00"))
    forged.hash = compute_hash(forged)
    assert "no enlaza" in chain_problems([forged, b, c], 3, H3)[0]
    assert chain_problems([a, c], 3, H3) and chain_problems([b, a, c], 3, H3)
    assert "final" in chain_problems([a, b], 3, H3)[0]


def test_fecha_con_huso_horario():
    madrid = timezone(timedelta(hours=1))
    text = timestamp(datetime(2026, 1, 2, 3, 4, 5, 678, tzinfo=madrid))
    assert datetime.fromisoformat(text) == datetime(2026, 1, 2, 3, 4, 5, tzinfo=madrid)
    assert len(text) == 25
