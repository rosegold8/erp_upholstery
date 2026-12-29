"""NUC-04: datos fiscales de la empresa y su aparición en el PDF."""
import io
from dataclasses import replace

import pytest
from PIL import Image

from tapiceria.core import permissions
from tapiceria.core.errors import ValidationError
from tapiceria.core.models import User
from tapiceria.domain.company import Company
from tapiceria.services.company import CompanyService
from tests.fakes import FakeUow

ADMIN = User(1, "a", "A", permissions.ADMIN)
VALID = Company("Tapicería Ejemplo", "12345678-z", "Calle Mayor 1", "07001", "Palma",
                "Illes Balears", "600 000 000", "taller@ejemplo.es")


def image(fmt="PNG", size=(1600, 400)) -> bytes:
    out = io.BytesIO()
    Image.new("RGB", size, "navy").save(out, fmt)
    return out.getvalue()


@pytest.fixture
def env():
    uow = FakeUow()
    return CompanyService(uow), uow


@pytest.mark.parametrize("field,value,msg", [
    ("name", " ", "Nombre fiscal"), ("tax_id", "", "NIF"), ("tax_id", "12345678A", "no es válido"),
    ("address", "", "Dirección"), ("postal_code", "", "Código postal"),
    ("postal_code", "701", "5 cifras"), ("city", "", "Población"), ("email", "x", "correo")])
def test_exige_lo_que_pide_una_factura(env, field, value, msg):
    svc, uow = env
    with pytest.raises(ValidationError, match=msg):
        svc.save(ADMIN, replace(VALID, **{field: value}))
    assert svc.get(ADMIN).name == ""
