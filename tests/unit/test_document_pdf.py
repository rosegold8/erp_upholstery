from datetime import date
from decimal import Decimal as D

import pytest

from tapiceria.domain.company import Company
from tapiceria.domain.sales import DocLine, SalesDocument, clean_document
from tapiceria.reports.document_pdf import FONTS, build_document_pdf, money
from tests.pdf import pdf_pages, pdf_text

COMPANY = {"company_name": "Tapicería Lola", "company_tax_id": "B82846825", "company_email": "lola@ejemplo.es"}


def invoice(lines, **changes):
    doc = clean_document(SalesDocument(doc_type="factura", customer_id=1, lines=lines))
    doc.full_number, doc.status, doc.issue_date = "F-2026-0001", "emitido", date(2026, 3, 10)
    doc.customer_name, doc.customer_tax_id = "Ana Gómez", "12345678Z"
    for name, value in changes.items():
        setattr(doc, name, value)
    return doc


def test_money_formato_espanol():
    assert money(D("1234.5")) == "1.234,50 €"
    assert money(D("0")) == "0,00 €"


def test_genera_pdf_valido(tmp_path):
    doc = clean_document(SalesDocument(
        doc_type="factura", customer_id=1, notes="Entrega en 15 días",
        lines=[DocLine("Tapizado de sofá 3 plazas", D("1"), D("350"), vat_rate=D("21")),
               DocLine("Espuma HR 30 kg", D("2.5"), D("18.40"), D("10"), D("21")),
               DocLine("Cremallera", D("3"), D("1.20"), vat_rate=D("10"))]))
    doc.full_number, doc.status, doc.issue_date = "F-2026-0001", "emitido", date(2026, 3, 10)
    doc.customer_name, doc.customer_tax_id = "Ana Gómez", "12345678Z"
    out = build_document_pdf(doc, {"company_name": "Tapicería Lola", "company_tax_id": "B82846825"},
                             tmp_path / "f.pdf")
    data = out.read_bytes()
    assert data.startswith(b"%PDF") and len(data) > 1500


def test_descuento_vencimiento_y_notas(tmp_path):
    doc = invoice([DocLine("Tela", D("8.5"), D("28"), D("12.5"))], due_date=date(2026, 4, 9), notes="Uno\nDos <3")
    text = pdf_text(build_document_pdf(doc, COMPANY, tmp_path / "f.pdf"))
    for part in ("8,5", "28,00 €", "Descuento del 12,5 %", "208,25 €", "BASE IMPONIBLE", "43,73 €", "251,98 €",
                 "Vencimiento: 09/04/2026", "Uno\nDos <3", "LOLA@EJEMPLO.ES"):
        assert part in text, part


def test_varios_tipos_de_iva_se_desglosan(tmp_path):
    doc = invoice([DocLine("Sofá", D(1), D(100)), DocLine("Libro", D(1), D(50), vat_rate=D(4))])
    text = pdf_text(build_document_pdf(doc, COMPANY, tmp_path / "f.pdf"))
    for part in ("BASE AL 21 %", "BASE AL 4 %", "IVA (21 %)", "IVA (4 %)", "173,00 €"):
        assert part in text, part


def test_la_rectificativa_resta(tmp_path):
    doc = invoice([DocLine("Silla", D(1), D(75))], doc_type="rectificativa", full_number="R-2026-0001")
    text = pdf_text(build_document_pdf(doc, COMPANY, tmp_path / "r.pdf"))
    for part in ("FACTURA RECTIFICATIVA", "-1", "-75,00 €", "-15,75 €", "-90,75 €"):
        assert part in text, part


def test_una_factura_larga_repite_cabecera_y_numera_las_paginas(tmp_path):
    doc = invoice([DocLine(f"Pieza {i:02d}", D(1), D(10)) for i in range(1, 41)])
    pages = pdf_pages(build_document_pdf(doc, COMPANY, tmp_path / "f.pdf"))
    assert len(pages) > 1
    for i, page in enumerate(pages, 1):
        assert f"Página {i} de {len(pages)}" in page and "F-2026-0001" in page
        assert "TAPICERÍA LOLA" in page
    text = "\n".join(pages)
    assert all(text.count(f"Pieza {i:02d}") == 1 for i in range(1, 41))
    assert text.count("TOTAL") == 1 and "484,00 €" in pages[-1]


def test_los_textos_largos_y_los_importes_grandes_no_se_cortan(tmp_path):
    name = "Comunidad de Propietarios del Edificio Ejemplo de la Avenida Principal"
    place = Company(name=name, address="Avenida de la Constitución Española 123, escalera B, piso 4.º, puerta 2",
                    postal_code="07001", city="Palma", province="Illes Balears")
    doc = invoice([DocLine("Palabra " * 24, D(1), D("999999.99"))], customer_name=name, recipient=place,
                  notes="Nota larga. " * 400)
    company = {**COMPANY, "company_name": "Tapicería y Decoración " * 6, "company_address": "Calle Larga " * 12}
    text = " ".join(pdf_text(build_document_pdf(doc, company, tmp_path / "f.pdf")).split())
    for part in (name, "puerta 2", "07001 Palma (Illes Balears)", "999.999,99 €", "1.209.999,99 €"):
        assert part in text, part
    assert text.count("Nota larga.") == 400


@pytest.mark.parametrize("font", ["ChivoMono", "IBMPlexMono"])
def test_cada_fuente_lleva_su_licencia(font):
    assert list(FONTS.glob(f"{font}-*.ttf"))
    assert "SIL Open Font License" in (FONTS / f"{font}-OFL.txt").read_text(encoding="utf-8")


def test_datos_de_pago_entrega_y_web(tmp_path):
    company = {**COMPANY, "company_iban": "ES9121000418450200051332", "company_website": "www.ejemplo.es",
               "company_payment_terms": "60 % de adelanto <y> el resto a la entrega"}
    doc = invoice([DocLine("Silla", D(1), D(75))], operation_date=date(2026, 3, 8))
    text = pdf_text(build_document_pdf(doc, company, tmp_path / "f.pdf"))
    for part in ("ENTREGA:", "08/03/2026", "ES91 2100 0418 4502 0005 1332", "WWW.EJEMPLO.ES",
                 "60 % de adelanto <y> el resto a la entrega"):
        assert part in text, part
    doc.doc_type = "rectificativa"                            # no se cobra: no pide una transferencia
    assert "IBAN" not in pdf_text(build_document_pdf(doc, company, tmp_path / "r.pdf"))
