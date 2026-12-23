-- 0004: facturas recibidas, gastos, bienes de inversión y documentos adjuntos.
CREATE TABLE expense_categories (
  id INT AUTO_INCREMENT PRIMARY KEY,
  name VARCHAR(80) NOT NULL UNIQUE,
  vat_pct DECIMAL(5,2) NOT NULL DEFAULT 100,
  expense_pct DECIMAL(5,2) NOT NULL DEFAULT 100,
  active TINYINT(1) NOT NULL DEFAULT 1
) ENGINE=InnoDB;

-- number_key es el número normalizado. Queda vacío (NULL) si la factura se anula o no tiene número.
CREATE TABLE supplier_invoices (
  id BIGINT AUTO_INCREMENT PRIMARY KEY,
  supplier_id INT NOT NULL,
  kind ENUM('factura','recibo') NOT NULL DEFAULT 'factura',
  number VARCHAR(40) NULL,
  number_key VARCHAR(40) NULL,
  year SMALLINT NOT NULL,
  invoice_date DATE NOT NULL,
  posted_on DATE NOT NULL,
  due_date DATE NULL,
  subtotal DECIMAL(12,2) NOT NULL,
  vat_total DECIMAL(12,2) NOT NULL,
  total DECIMAL(12,2) NOT NULL,
  withholding_pct DECIMAL(5,2) NOT NULL DEFAULT 0,
  withholding_total DECIMAL(12,2) NOT NULL DEFAULT 0,
  notes TEXT NULL,
  voided TINYINT(1) NOT NULL DEFAULT 0,
  void_reason VARCHAR(200) NULL,
  created_by INT NOT NULL,
  created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  UNIQUE KEY uq_supplier_number (supplier_id, year, number_key),
  KEY ix_supplier_invoice_posted (posted_on),
  CONSTRAINT fk_sinv_supplier FOREIGN KEY (supplier_id) REFERENCES suppliers(id),
  CONSTRAINT fk_sinv_user FOREIGN KEY (created_by) REFERENCES users(id)
) ENGINE=InnoDB;

CREATE TABLE supplier_invoice_lines (
  id BIGINT AUTO_INCREMENT PRIMARY KEY,
  invoice_id BIGINT NOT NULL,
  category_id INT NOT NULL,
  description VARCHAR(200) NOT NULL,
  base DECIMAL(12,2) NOT NULL,
  vat_rate DECIMAL(4,2) NOT NULL,
  vat DECIMAL(12,2) NOT NULL,
  vat_pct DECIMAL(5,2) NOT NULL,
  expense_pct DECIMAL(5,2) NOT NULL,
  CONSTRAINT fk_sline_invoice FOREIGN KEY (invoice_id) REFERENCES supplier_invoices(id) ON DELETE CASCADE,
  CONSTRAINT fk_sline_category FOREIGN KEY (category_id) REFERENCES expense_categories(id)
) ENGINE=InnoDB;

CREATE TABLE fixed_assets (
  line_id BIGINT PRIMARY KEY,
  start_date DATE NOT NULL,
  annual_pct DECIMAL(5,2) NOT NULL,
  value DECIMAL(12,2) NOT NULL,
  CONSTRAINT fk_asset_line FOREIGN KEY (line_id) REFERENCES supplier_invoice_lines(id) ON DELETE CASCADE
) ENGINE=InnoDB;

CREATE TABLE supplier_invoice_orders (
  invoice_id BIGINT NOT NULL,
  order_id BIGINT NOT NULL,
  PRIMARY KEY (invoice_id, order_id),
  CONSTRAINT fk_siorder_invoice FOREIGN KEY (invoice_id) REFERENCES supplier_invoices(id),
  CONSTRAINT fk_siorder_order FOREIGN KEY (order_id) REFERENCES purchase_orders(id)
) ENGINE=InnoDB;

CREATE TABLE attachments (
  id BIGINT AUTO_INCREMENT PRIMARY KEY,
  entity VARCHAR(30) NOT NULL,
  entity_id BIGINT NOT NULL,
  filename VARCHAR(150) NOT NULL,
  mime VARCHAR(40) NOT NULL,
  size INT NOT NULL,
  data LONGBLOB NOT NULL,
  created_by INT NOT NULL,
  created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  KEY ix_attachment_entity (entity, entity_id),
  CONSTRAINT fk_attachment_user FOREIGN KEY (created_by) REFERENCES users(id)
) ENGINE=InnoDB;

ALTER TABLE payments
  ADD COLUMN supplier_invoice_id BIGINT NULL,
  ADD CONSTRAINT fk_payment_sinv FOREIGN KEY (supplier_invoice_id) REFERENCES supplier_invoices(id);

-- Se debe lo facturado, más lo recibido en pedidos que aún no tienen factura registrada.
CREATE OR REPLACE VIEW v_supplier_balance AS
SELECT s.id AS supplier_id, s.name,
  COALESCE((SELECT SUM(i.total - i.withholding_total) FROM supplier_invoices i
            WHERE i.supplier_id=s.id AND i.voided=0),0)
  + COALESCE((SELECT SUM(o.received_total) FROM purchase_orders o
            WHERE o.supplier_id=s.id AND NOT EXISTS (SELECT 1 FROM supplier_invoice_orders x
              JOIN supplier_invoices i ON i.id=x.invoice_id AND i.voided=0 WHERE x.order_id=o.id)),0)
  - COALESCE((SELECT SUM(p.amount) FROM payments p WHERE p.supplier_id=s.id AND p.direction='pago' AND p.voided=0),0)
  AS balance
FROM suppliers s;

INSERT INTO expense_categories (name) VALUES
  ('Telas y materiales'), ('Alquiler'), ('Luz, agua y gas'), ('Teléfono e internet'), ('Seguros'),
  ('Cuota de autónomos'), ('Herramientas y maquinaria'), ('Transporte'), ('Gestoría y servicios'), ('Otros gastos');
