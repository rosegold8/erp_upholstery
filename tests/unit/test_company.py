"""NUC-04: datos fiscales de la empresa y su aparición en el PDF."""
import io
from dataclasses import replace

import pytest
from PIL import Image

from tapiceria.core import permissions
from tapiceria.core.errors import PermissionDenied, ValidationError
from tapiceria.core.models import User
from tapiceria.domain.company import Company
from tapiceria.domain.sales import DocLine, SalesDocument, clean_document
from tapiceria.reports.document_pdf import build_document_pdf
from tapiceria.services.company import LOGO_MAX_PX, CompanyService
from tapiceria.services.sales import SalesService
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


def test_guarda_normaliza_y_sirve_a_los_documentos(env):
    svc, uow = env
    svc.save(ADMIN, VALID)
    assert svc.get(ADMIN).tax_id == "12345678Z"
    head = SalesService(uow).company_info(ADMIN)
    assert head["company_name"] == "Tapicería Ejemplo"
    assert head["company_place"] == "07001 Palma (Illes Balears)"


@pytest.mark.parametrize("field,value,msg", [
    ("name", " ", "Nombre fiscal"), ("tax_id", "", "NIF"), ("tax_id", "12345678A", "no es válido"),
    ("address", "", "Dirección"), ("postal_code", "", "Código postal"),
    ("postal_code", "701", "5 cifras"), ("city", "", "Población"), ("email", "x", "correo")])
def test_exige_lo_que_pide_una_factura(env, field, value, msg):
    svc, uow = env
    with pytest.raises(ValidationError, match=msg):
        svc.save(ADMIN, replace(VALID, **{field: value}))
    assert svc.get(ADMIN).name == ""


@pytest.mark.parametrize("role", [permissions.VENDEDOR, permissions.ALMACEN, permissions.CONTABILIDAD])
def test_solo_el_administrador(env, role):
    with pytest.raises(PermissionDenied):
        env[0].save(User(2, "b", "B", role), VALID)


def test_logotipo_se_reduce_se_conserva_y_se_quita(env):
    svc, _ = env
    svc.save(ADMIN, replace(VALID, logo=image("JPEG")))
    logo = svc.get(ADMIN).logo
    assert Image.open(io.BytesIO(logo)).size == (LOGO_MAX_PX, LOGO_MAX_PX // 4)
    svc.save(ADMIN, replace(svc.get(ADMIN), phone=""))
    assert svc.get(ADMIN).logo == logo
    svc.save(ADMIN, replace(svc.get(ADMIN), logo=None))
    assert svc.get(ADMIN).logo is None


def test_rechaza_un_logotipo_que_no_es_imagen(env):
    with pytest.raises(ValidationError, match="PNG o JPG"):
        env[0].save(ADMIN, replace(VALID, logo=b"no soy una imagen"))


def test_el_pdf_lleva_los_datos_y_el_logotipo(env, tmp_path, monkeypatch):
    from reportlab import rl_config
    monkeypatch.setattr(rl_config, "pageCompression", 0)
    svc, uow = env
    svc.save(ADMIN, replace(VALID, name="Tapicería <Ruiz> & Hijos", logo=image()))
    doc = clean_document(SalesDocument(doc_type="presupuesto", customer_id=1,
                                       lines=[DocLine("Silla")]))
    data = build_document_pdf(doc, SalesService(uow).company_info(ADMIN),
                              tmp_path / "p.pdf").read_bytes()
    for text in (b"12345678Z", b"Calle Mayor 1", b"07001 Palma", b"(Ruiz)", b"& Hijos", b"/Subtype /Image"):
        assert text in data
