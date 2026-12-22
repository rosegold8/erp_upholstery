-- 0003: datos fijos al emitir, adelantos, rectificativas parciales y registro de facturación encadenado.
ALTER TABLE sales_documents
  ADD COLUMN is_advance TINYINT(1) NOT NULL DEFAULT 0,
  ADD COLUMN fiscal_type VARCHAR(2) NULL;

ALTER TABLE sales_document_lines
  ADD COLUMN source_line_id BIGINT NULL,
  ADD COLUMN advance_id BIGINT NULL,
  ADD CONSTRAINT fk_line_source FOREIGN KEY (source_line_id) REFERENCES sales_document_lines(id),
  ADD CONSTRAINT fk_line_advance FOREIGN KEY (advance_id) REFERENCES sales_documents(id);

CREATE TABLE invoice_parties (
  document_id BIGINT NOT NULL,
  party ENUM('emisor','cliente') NOT NULL,
  name VARCHAR(150) NOT NULL,
  tax_id VARCHAR(20) NOT NULL DEFAULT '',
  address VARCHAR(200) NOT NULL DEFAULT '',
  postal_code VARCHAR(10) NOT NULL DEFAULT '',
  city VARCHAR(80) NOT NULL DEFAULT '',
  province VARCHAR(60) NOT NULL DEFAULT '',
  phone VARCHAR(30) NOT NULL DEFAULT '',
  email VARCHAR(120) NOT NULL DEFAULT '',
  reconstructed TINYINT(1) NOT NULL DEFAULT 0,
  PRIMARY KEY (document_id, party),
  CONSTRAINT fk_party_document FOREIGN KEY (document_id) REFERENCES sales_documents(id)
) ENGINE=InnoDB;

CREATE TABLE billing_records (
  id BIGINT AUTO_INCREMENT PRIMARY KEY,
  document_id BIGINT NOT NULL,
  kind ENUM('alta','anulacion') NOT NULL,
  issuer_tax_id VARCHAR(20) NOT NULL,
  full_number VARCHAR(25) NOT NULL,
  issue_date DATE NOT NULL,
  fiscal_type VARCHAR(2) NOT NULL,
  vat_total DECIMAL(12,2) NOT NULL,
  total DECIMAL(12,2) NOT NULL,
  prev_hash VARCHAR(64) NOT NULL,
  generated_at VARCHAR(25) NOT NULL,
  hash CHAR(64) NOT NULL,
  UNIQUE KEY uq_record_hash (hash),
  UNIQUE KEY uq_record_document (document_id, kind),
  CONSTRAINT fk_record_document FOREIGN KEY (document_id) REFERENCES sales_documents(id)
) ENGINE=InnoDB;

-- Una sola fila: al bloquearla, dos emisiones simultáneas no pueden encadenarse a la misma huella.
CREATE TABLE billing_chain (
  id TINYINT PRIMARY KEY DEFAULT 1 CHECK (id = 1),
  records INT NOT NULL DEFAULT 0,
  last_hash VARCHAR(64) NOT NULL DEFAULT ''
) ENGINE=InnoDB;

INSERT INTO billing_chain (id) VALUES (1);

INSERT IGNORE INTO settings (k, v) VALUES ('advance_pct', '60');

-- Lo emitido con versiones anteriores: los datos originales no se guardaron, se copian los actuales
-- y quedan marcados como reconstruidos. Sin NIF de la empresa no hay emisor que copiar.
INSERT INTO invoice_parties (document_id, party, name, tax_id, address, postal_code, city, province, phone, email, reconstructed)
SELECT d.id, 'cliente', c.name, COALESCE(c.tax_id,''), COALESCE(c.address,''), COALESCE(c.postal_code,''),
       COALESCE(c.city,''), COALESCE(c.province,''), COALESCE(c.phone,''), COALESCE(c.email,''), 1
FROM sales_documents d JOIN customers c ON c.id = d.customer_id
WHERE d.doc_type IN ('factura','rectificativa') AND d.status <> 'borrador';

INSERT INTO invoice_parties (document_id, party, name, tax_id, address, postal_code, city, province, phone, email, reconstructed)
SELECT d.id, 'emisor',
       LEFT(COALESCE((SELECT v FROM settings WHERE k='company_name'),''),150),
       LEFT((SELECT v FROM settings WHERE k='company_tax_id'),20),
       LEFT(COALESCE((SELECT v FROM settings WHERE k='company_address'),''),200),
       LEFT(COALESCE((SELECT v FROM settings WHERE k='company_postal_code'),''),10),
       LEFT(COALESCE((SELECT v FROM settings WHERE k='company_city'),''),80),
       LEFT(COALESCE((SELECT v FROM settings WHERE k='company_province'),''),60),
       LEFT(COALESCE((SELECT v FROM settings WHERE k='company_phone'),''),30),
       LEFT(COALESCE((SELECT v FROM settings WHERE k='company_email'),''),120), 1
FROM sales_documents d
WHERE d.doc_type IN ('factura','rectificativa') AND d.status <> 'borrador'
  AND EXISTS (SELECT 1 FROM settings WHERE k='company_tax_id' AND v <> '');

UPDATE sales_documents d JOIN customers c ON c.id = d.customer_id
SET d.fiscal_type = IF(c.tax_id IS NULL AND d.total <= 400, 'F2', 'F1')
WHERE d.doc_type = 'factura' AND d.status <> 'borrador';

UPDATE sales_documents r JOIN sales_documents f ON f.id = r.parent_id
SET r.fiscal_type = IF(f.fiscal_type = 'F2', 'R5', 'R1')
WHERE r.doc_type = 'rectificativa';

-- Las rectificativas anteriores eran siempre totales y copiaban las líneas en el mismo orden.
UPDATE sales_document_lines l
  JOIN sales_documents r ON r.id = l.document_id AND r.doc_type = 'rectificativa'
  JOIN sales_document_lines o ON o.document_id = r.parent_id AND o.line_no = l.line_no
SET l.source_line_id = o.id;
