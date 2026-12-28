-- 0012: la base rechaza por sí misma datos que hasta ahora solo vigilaba el programa.
ALTER TABLE purchase_order_lines
  ADD CONSTRAINT ck_po_received CHECK (received_qty BETWEEN 0 AND quantity);
ALTER TABLE work_order_materials
  ADD CONSTRAINT ck_wom_split CHECK (from_shop + from_line <= quantity);
ALTER TABLE sales_documents
  ADD CONSTRAINT ck_doc_numbered CHECK (status IN ('borrador','anulado') OR number IS NOT NULL),
  ADD INDEX ix_doc_series_date (series, year, issue_date);
ALTER TABLE bank_transactions
  ADD CONSTRAINT ck_bank_status CHECK (status IN ('pendiente','conciliado','anotado','descartado'));
