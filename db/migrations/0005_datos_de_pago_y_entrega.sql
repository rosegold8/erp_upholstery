-- 0005: IBAN, web y condiciones de pago de la empresa, y fecha de entrega de cada factura.
-- Las facturas ya emitidas no llevaban estos datos y quedan como estaban.
ALTER TABLE invoice_parties
  ADD COLUMN website VARCHAR(120) NOT NULL DEFAULT '' AFTER email,
  ADD COLUMN iban VARCHAR(34) NOT NULL DEFAULT '' AFTER website,
  ADD COLUMN payment_terms VARCHAR(300) NOT NULL DEFAULT '' AFTER iban;

ALTER TABLE sales_documents
  ADD COLUMN operation_date DATE NULL AFTER due_date;

INSERT IGNORE INTO settings (k, v) VALUES ('company_website', ''), ('company_iban', ''), ('company_payment_terms', '');
