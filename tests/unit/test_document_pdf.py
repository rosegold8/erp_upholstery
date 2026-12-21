from datetime import date
from decimal import Decimal as D

from tapiceria.domain.sales import DocLine, SalesDocument, clean_document
from tapiceria.reports.document_pdf import build_document_pdf, money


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
