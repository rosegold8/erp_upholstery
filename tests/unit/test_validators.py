import pytest

from tapiceria.core.errors import ValidationError
from tapiceria.domain import validators as v


@pytest.mark.parametrize("tax_id", [
    "12345678Z",      # NIF
    "X1234567L",      # NIE
    "Z0000000M",      # NIE
    "A58818501",      # CIF (control numérico)
    "Q2826000H",      # CIF (control letra)
    "B-82.846 825",   # con separadores y espacios
    "b82846825",      # minúsculas
])
def test_tax_id_validos(tax_id):
    assert v.validate_tax_id(tax_id) == v.normalize_tax_id(tax_id)


@pytest.mark.parametrize("tax_id", ["12345678A", "X1234567A", "A58818502", "Q28260001", "ABC", "123"])
def test_tax_id_invalidos(tax_id):
    with pytest.raises(ValidationError, match="NIF/CIF/NIE"):
        v.validate_tax_id(tax_id)


def test_tax_id_vacio_es_opcional():
    assert v.validate_tax_id("") is None
    assert v.validate_tax_id(None) is None
    assert v.validate_tax_id("  ") is None


def test_email():
    assert v.validate_email(" a@b.es ") == "a@b.es"
    assert v.validate_email("") is None
    for bad in ("sinarroba", "a@b", "a b@c.es"):
        with pytest.raises(ValidationError):
            v.validate_email(bad)


def test_telefono_y_cp():
    assert v.validate_phone("+34 600 123 456") == "+34 600 123 456"
    assert v.validate_postal_code("28001") == "28001"
    with pytest.raises(ValidationError):
        v.validate_phone("abc")
    for bad in ("2800", "280011", "28a01"):
        with pytest.raises(ValidationError):
            v.validate_postal_code(bad)


def test_iban():
    from tapiceria.domain.validators import validate_iban
    assert validate_iban(" es91 2100-0418 4502 0005 1332 ") == "ES9121000418450200051332"
    assert validate_iban("DE89370400440532013000") == "DE89370400440532013000"
    assert validate_iban("  ") is None
    for bad in ("ES9121000418450200051333", "ES91 2100", "9121000418450200051332", "ES91210004184502000513320"):
        with pytest.raises(ValidationError, match="IBAN"):
            validate_iban(bad)
