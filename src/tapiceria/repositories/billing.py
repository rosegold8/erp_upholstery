"""Datos fijados al emitir y registro de facturación. Aquí solo se añade: nada se edita ni se borra."""
from __future__ import annotations

from ..domain.billing import BillingRecord
from ..domain.company import FIELDS, Company
from .base import Repository

_COLS = ("document_id", "kind", "issuer_tax_id", "full_number", "issue_date", "fiscal_type",
         "vat_total", "total", "prev_hash", "generated_at", "hash")


class BillingRepository(Repository):
    # ---------- emisor y cliente ----------
    def add_party(self, document_id: int, party: str, data: Company) -> None:
        self._insert("invoice_parties", document_id=document_id, party=party,
                     **{f: getattr(data, f) or "" for f in FIELDS})

    def parties(self, document_id: int) -> dict[str, Company]:
        return {r["party"]: Company(**{f: r[f] for f in FIELDS})
                for r in self._all("SELECT * FROM invoice_parties WHERE document_id=%s", (document_id,))}

    # ---------- cadena ----------
    def chain(self, for_update: bool = False) -> tuple[int, str]:
        """(número de registros, última huella)."""
        r = self._one("SELECT records, last_hash FROM billing_chain WHERE id=1" + (" FOR UPDATE" if for_update else ""))
        return r["records"], r["last_hash"]

    def append(self, r: BillingRecord) -> None:
        self._insert("billing_records", **{c: getattr(r, c) for c in _COLS})
        self._run("UPDATE billing_chain SET records=records+1, last_hash=%s WHERE id=1", (r.hash,))

    def records(self) -> list[BillingRecord]:
        return [BillingRecord(**r) for r in self._all("SELECT * FROM billing_records ORDER BY id")]

    def mismatched_documents(self) -> list[str]:
        """Facturas cuyos datos ya no coinciden con su registro, o emitidas sin registro.
        `<=>` y `COALESCE` hacen que un dato borrado (NULL) también cuente como diferencia."""
        return [r["n"] for r in self._all(
            "SELECT COALESCE(d.full_number, b.full_number) AS n FROM sales_documents d"
            " LEFT JOIN billing_records b ON b.document_id=d.id AND b.kind='alta'"
            " WHERE d.doc_type IN ('factura','rectificativa') AND d.issue_date IS NOT NULL AND ("
            "  (b.id IS NULL AND NOT EXISTS (SELECT 1 FROM invoice_parties p"
            "    WHERE p.document_id=d.id AND p.reconstructed=1))"
            "  OR (b.id IS NOT NULL AND ("
            "    NOT (b.full_number<=>d.full_number AND b.issue_date<=>d.issue_date AND b.fiscal_type<=>d.fiscal_type"
            "      AND ABS(b.total)<=>d.total AND ABS(b.vat_total)<=>d.vat_total)"
            "    OR d.total<>COALESCE((SELECT SUM(l.line_subtotal+l.line_vat)"
            "      FROM sales_document_lines l WHERE l.document_id=d.id), 0))))"
            " ORDER BY d.id")]
