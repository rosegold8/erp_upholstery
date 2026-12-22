"""Datos fijados al emitir y registro de facturación. Aquí solo se añade: nada se edita ni se borra."""
from __future__ import annotations

from ..domain.billing import BillingRecord
from ..domain.company import FIELDS, Company

_COLS = ("document_id", "kind", "issuer_tax_id", "full_number", "issue_date", "fiscal_type",
         "vat_total", "total", "prev_hash", "generated_at", "hash")


class BillingRepository:
    def __init__(self, conn):
        self._conn = conn

    # ---------- emisor y cliente ----------
    def add_party(self, document_id: int, party: str, data: Company) -> None:
        with self._conn.cursor() as cur:
            cur.execute(
                f"INSERT INTO invoice_parties (document_id, party, {', '.join(FIELDS)})"
                f" VALUES (%s,%s,{','.join(['%s'] * len(FIELDS))})",
                (document_id, party, *(getattr(data, f) or "" for f in FIELDS)))

    def parties(self, document_id: int) -> dict[str, Company]:
        with self._conn.cursor() as cur:
            cur.execute("SELECT * FROM invoice_parties WHERE document_id=%s", (document_id,))
            return {r["party"]: Company(**{f: r[f] for f in FIELDS}) for r in cur.fetchall()}

    # ---------- cadena ----------
    def chain(self, for_update: bool = False) -> tuple[int, str]:
        """(número de registros, última huella)."""
        with self._conn.cursor() as cur:
            cur.execute("SELECT records, last_hash FROM billing_chain WHERE id=1"
                        + (" FOR UPDATE" if for_update else ""))
            r = cur.fetchone()
            return r["records"], r["last_hash"]

    def append(self, r: BillingRecord) -> None:
        with self._conn.cursor() as cur:
            cur.execute(f"INSERT INTO billing_records ({', '.join(_COLS)})"
                        f" VALUES ({','.join(['%s'] * len(_COLS))})",
                        tuple(getattr(r, c) for c in _COLS))
            cur.execute("UPDATE billing_chain SET records=records+1, last_hash=%s WHERE id=1",
                        (r.hash,))

    def records(self) -> list[BillingRecord]:
        with self._conn.cursor() as cur:
            cur.execute("SELECT * FROM billing_records ORDER BY id")
            return [BillingRecord(**r) for r in cur.fetchall()]

    def mismatched_documents(self) -> list[str]:
        """Facturas cuyos datos ya no coinciden con su registro, o emitidas sin registro."""
        with self._conn.cursor() as cur:
            cur.execute(
                "SELECT COALESCE(d.full_number, b.full_number) AS n FROM sales_documents d"
                " LEFT JOIN billing_records b ON b.document_id=d.id AND b.kind='alta'"
                " WHERE d.doc_type IN ('factura','rectificativa') AND d.issue_date IS NOT NULL AND ("
                "  (b.id IS NULL AND NOT EXISTS (SELECT 1 FROM invoice_parties p"
                "    WHERE p.document_id=d.id AND p.reconstructed=1))"
                "  OR b.full_number<>d.full_number OR b.issue_date<>d.issue_date"
                "  OR b.fiscal_type<>d.fiscal_type OR ABS(b.total)<>d.total OR ABS(b.vat_total)<>d.vat_total"
                "  OR (b.id IS NOT NULL AND d.total<>(SELECT SUM(l.line_subtotal+l.line_vat)"
                "    FROM sales_document_lines l WHERE l.document_id=d.id)))"
                " ORDER BY d.id")
            return [r["n"] for r in cur.fetchall()]
