-- Esquema ERP Tapiceria. MariaDB 10.6+, InnoDB, utf8mb4.
-- Estado final tras todas las migraciones (db/migrations). Todo cambio se hace en los dos sitios.
-- Importante: no usar punto y coma dentro de comentarios (el inicializador divide por ;).

CREATE TABLE schema_version (
  number INT PRIMARY KEY,
  name VARCHAR(120) NOT NULL,
  applied_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
) ENGINE=InnoDB;

CREATE TABLE users (
  id INT AUTO_INCREMENT PRIMARY KEY,
  username VARCHAR(50) NOT NULL UNIQUE,
  full_name VARCHAR(120) NOT NULL,
  password_hash VARCHAR(255) NOT NULL,
  role ENUM('administrador','vendedor','almacen','contabilidad') NOT NULL,
  active TINYINT(1) NOT NULL DEFAULT 1,
  must_change_password TINYINT(1) NOT NULL DEFAULT 0,
  failed_attempts INT NOT NULL DEFAULT 0,
  locked_until DATETIME NULL,
  last_login DATETIME NULL,
  created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
) ENGINE=InnoDB;

CREATE TABLE audit_log (
  id BIGINT AUTO_INCREMENT PRIMARY KEY,
  user_id INT NULL,
  action VARCHAR(60) NOT NULL,
  entity VARCHAR(40) NULL,
  entity_id BIGINT NULL,
  detail TEXT NULL,
  changes MEDIUMTEXT NULL,
  created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  FOREIGN KEY (user_id) REFERENCES users(id),
  INDEX (created_at)
) ENGINE=InnoDB;

CREATE TABLE customers (
  id INT AUTO_INCREMENT PRIMARY KEY,
  code VARCHAR(20) NOT NULL UNIQUE,
  name VARCHAR(150) NOT NULL,
  tax_id VARCHAR(20) NULL UNIQUE,
  email VARCHAR(120) NULL,
  phone VARCHAR(30) NULL,
  address VARCHAR(200) NULL,
  city VARCHAR(80) NULL,
  postal_code VARCHAR(10) NULL,
  province VARCHAR(60) NULL,
  payment_terms_days INT NOT NULL DEFAULT 0,
  notes TEXT NULL,
  active TINYINT(1) NOT NULL DEFAULT 1,
  created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  INDEX (name)
) ENGINE=InnoDB;

CREATE TABLE suppliers (
  id INT AUTO_INCREMENT PRIMARY KEY,
  code VARCHAR(20) NOT NULL UNIQUE,
  name VARCHAR(150) NOT NULL,
  tax_id VARCHAR(20) NULL UNIQUE,
  email VARCHAR(120) NULL,
  phone VARCHAR(30) NULL,
  address VARCHAR(200) NULL,
  city VARCHAR(80) NULL,
  postal_code VARCHAR(10) NULL,
  province VARCHAR(60) NULL,
  payment_terms_days INT NOT NULL DEFAULT 0,
  notes TEXT NULL,
  active TINYINT(1) NOT NULL DEFAULT 1,
  created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  INDEX (name)
) ENGINE=InnoDB;

CREATE TABLE categories (
  id INT AUTO_INCREMENT PRIMARY KEY,
  name VARCHAR(80) NOT NULL UNIQUE,
  active TINYINT(1) NOT NULL DEFAULT 1
) ENGINE=InnoDB;

CREATE TABLE products (
  id INT AUTO_INCREMENT PRIMARY KEY,
  reference VARCHAR(40) NOT NULL UNIQUE,
  name VARCHAR(150) NOT NULL,
  description TEXT NULL,
  category_id INT NULL,
  kind ENUM('producto','servicio') NOT NULL DEFAULT 'producto',
  unit VARCHAR(10) NOT NULL DEFAULT 'ud',
  sale_price DECIMAL(12,2) NOT NULL CHECK (sale_price >= 0),
  cost_price DECIMAL(12,2) NOT NULL DEFAULT 0 CHECK (cost_price >= 0),
  vat_rate DECIMAL(4,2) NOT NULL DEFAULT 21.00,
  stock DECIMAL(12,3) NOT NULL DEFAULT 0,
  min_stock DECIMAL(12,3) NOT NULL DEFAULT 0,
  usable_width_cm DECIMAL(6,1) NULL,
  pattern_repeat_cm DECIMAL(6,1) NULL,
  by_roll TINYINT(1) NOT NULL DEFAULT 0,
  active TINYINT(1) NOT NULL DEFAULT 1,
  FOREIGN KEY (category_id) REFERENCES categories(id),
  INDEX (name)
) ENGINE=InnoDB;

-- quantity: metros que cuenta en products.stock. length_m: largo real. En un rollo coinciden; un retal más
-- estrecho que la tela cuenta en proporción a su superficie.
CREATE TABLE stock_lots (
  id BIGINT AUTO_INCREMENT PRIMARY KEY,
  product_id INT NOT NULL,
  kind ENUM('rollo','retal') NOT NULL DEFAULT 'rollo',
  supplier_lot VARCHAR(60) NOT NULL DEFAULT '',
  location VARCHAR(60) NOT NULL DEFAULT '',
  width_cm DECIMAL(6,1) NOT NULL CHECK (width_cm > 0),
  length_m DECIMAL(12,3) NOT NULL CHECK (length_m >= 0),
  quantity DECIMAL(12,3) NOT NULL CHECK (quantity >= 0),
  parent_id BIGINT NULL,
  created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  FOREIGN KEY (product_id) REFERENCES products(id),
  FOREIGN KEY (parent_id) REFERENCES stock_lots(id)
) ENGINE=InnoDB;

CREATE TABLE stock_movements (
  id BIGINT AUTO_INCREMENT PRIMARY KEY,
  product_id INT NOT NULL,
  movement_type ENUM('entrada','salida','ajuste') NOT NULL,
  quantity DECIMAL(12,3) NOT NULL,
  unit_cost DECIMAL(12,2) NULL,
  reason VARCHAR(200) NULL,
  ref_type VARCHAR(30) NULL,
  ref_id BIGINT NULL,
  user_id INT NOT NULL,
  created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  lot_id BIGINT NULL,
  FOREIGN KEY (product_id) REFERENCES products(id),
  FOREIGN KEY (user_id) REFERENCES users(id),
  INDEX (product_id, created_at),
  CONSTRAINT fk_movement_lot FOREIGN KEY (lot_id) REFERENCES stock_lots(id)
) ENGINE=InnoDB;

CREATE TABLE number_series (
  code VARCHAR(10) NOT NULL,
  year SMALLINT NOT NULL,
  last_number INT NOT NULL DEFAULT 0,
  PRIMARY KEY (code, year)
) ENGINE=InnoDB;

CREATE TABLE sales_documents (
  id BIGINT AUTO_INCREMENT PRIMARY KEY,
  doc_type ENUM('presupuesto','pedido','factura','rectificativa') NOT NULL,
  status ENUM('borrador','emitido','aceptado','facturado','anulado') NOT NULL DEFAULT 'borrador',
  series VARCHAR(10) NULL,
  year SMALLINT NULL,
  number INT NULL,
  full_number VARCHAR(25) NULL,
  customer_id INT NOT NULL,
  issue_date DATE NULL,
  due_date DATE NULL,
  operation_date DATE NULL,
  parent_id BIGINT NULL,
  subtotal DECIMAL(12,2) NOT NULL DEFAULT 0,
  vat_total DECIMAL(12,2) NOT NULL DEFAULT 0,
  total DECIMAL(12,2) NOT NULL DEFAULT 0,
  notes TEXT NULL,
  created_by INT NOT NULL,
  created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  is_advance TINYINT(1) NOT NULL DEFAULT 0,
  fiscal_type VARCHAR(2) NULL,
  UNIQUE (doc_type, series, year, number),
  FOREIGN KEY (customer_id) REFERENCES customers(id),
  FOREIGN KEY (parent_id) REFERENCES sales_documents(id),
  FOREIGN KEY (created_by) REFERENCES users(id),
  INDEX (customer_id, issue_date),
  CONSTRAINT ck_doc_numbered CHECK (status IN ('borrador','anulado') OR number IS NOT NULL),
  INDEX ix_doc_series_date (series, year, issue_date)
) ENGINE=InnoDB;

CREATE TABLE furniture_items (
  id INT AUTO_INCREMENT PRIMARY KEY,
  customer_id INT NOT NULL,
  name VARCHAR(150) NOT NULL,
  notes TEXT NULL,
  active TINYINT(1) NOT NULL DEFAULT 1,
  created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  FOREIGN KEY (customer_id) REFERENCES customers(id)
) ENGINE=InnoDB;
CREATE TABLE piece_types (
  id INT AUTO_INCREMENT PRIMARY KEY,
  name VARCHAR(80) NOT NULL UNIQUE,
  labour_price DECIMAL(12,2) NOT NULL CHECK (labour_price >= 0),
  active TINYINT(1) NOT NULL DEFAULT 1
) ENGINE=InnoDB;

-- Un cálculo guardado no se modifica: al editar un borrador se guarda otro. Así el pedido y el presupuesto
-- del que sale pueden compartirlo.
CREATE TABLE estimate_items (
  id BIGINT AUTO_INCREMENT PRIMARY KEY,
  piece_type_id INT NULL,
  description VARCHAR(200) NOT NULL,
  quantity INT NOT NULL CHECK (quantity > 0),
  labour_price DECIMAL(12,2) NOT NULL,
  margin_pct DECIMAL(5,2) NOT NULL,
  fixed_price DECIMAL(12,2) NULL,
  materials_cost DECIMAL(12,2) NOT NULL,
  unit_price DECIMAL(12,2) NOT NULL,
  FOREIGN KEY (piece_type_id) REFERENCES piece_types(id)
) ENGINE=InnoDB;

CREATE TABLE estimate_components (
  id BIGINT AUTO_INCREMENT PRIMARY KEY,
  item_id BIGINT NOT NULL,
  line_no INT NOT NULL,
  kind VARCHAR(20) NOT NULL,
  product_id INT NULL,
  description VARCHAR(200) NOT NULL,
  data TEXT NOT NULL,
  quantity DECIMAL(12,3) NOT NULL,
  unit_cost DECIMAL(12,2) NOT NULL,
  cost DECIMAL(12,2) NOT NULL,
  FOREIGN KEY (item_id) REFERENCES estimate_items(id) ON DELETE CASCADE,
  FOREIGN KEY (product_id) REFERENCES products(id)
) ENGINE=InnoDB;

CREATE TABLE sales_document_lines (
  id BIGINT AUTO_INCREMENT PRIMARY KEY,
  document_id BIGINT NOT NULL,
  line_no INT NOT NULL,
  product_id INT NULL,
  description VARCHAR(200) NOT NULL,
  quantity DECIMAL(12,3) NOT NULL,
  unit_price DECIMAL(12,2) NOT NULL,
  discount_pct DECIMAL(5,2) NOT NULL DEFAULT 0,
  vat_rate DECIMAL(4,2) NOT NULL,
  line_subtotal DECIMAL(12,2) NOT NULL,
  line_vat DECIMAL(12,2) NOT NULL,
  source_line_id BIGINT NULL,
  advance_id BIGINT NULL,
  estimate_id BIGINT NULL,
  furniture_id INT NULL,
  FOREIGN KEY (document_id) REFERENCES sales_documents(id) ON DELETE CASCADE,
  FOREIGN KEY (product_id) REFERENCES products(id),
  CONSTRAINT fk_line_source FOREIGN KEY (source_line_id) REFERENCES sales_document_lines(id),
  CONSTRAINT fk_line_advance FOREIGN KEY (advance_id) REFERENCES sales_documents(id),
  CONSTRAINT fk_line_estimate FOREIGN KEY (estimate_id) REFERENCES estimate_items(id),
  CONSTRAINT fk_line_furniture FOREIGN KEY (furniture_id) REFERENCES furniture_items(id)
) ENGINE=InnoDB;
-- on_invoice: 1 si el material sale al facturar (línea con producto); 0 si se gasta en el taller (trabajo de tapicería).
CREATE TABLE stock_reservations (
  sales_document_id BIGINT NOT NULL,
  product_id INT NOT NULL,
  on_invoice TINYINT(1) NOT NULL,
  quantity DECIMAL(12,3) NOT NULL CHECK (quantity > 0),
  PRIMARY KEY (sales_document_id, product_id, on_invoice),
  FOREIGN KEY (sales_document_id) REFERENCES sales_documents(id),
  FOREIGN KEY (product_id) REFERENCES products(id)
) ENGINE=InnoDB;

CREATE TABLE work_orders (
  id INT AUTO_INCREMENT PRIMARY KEY,
  sales_document_id BIGINT NOT NULL,
  sales_line_id BIGINT NOT NULL UNIQUE,
  status ENUM('abierta','entregada','anulada') NOT NULL DEFAULT 'abierta',
  promised_on DATE NULL,
  delivered_on DATE NULL,
  notes TEXT NULL,
  created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  FOREIGN KEY (sales_document_id) REFERENCES sales_documents(id),
  FOREIGN KEY (sales_line_id) REFERENCES sales_document_lines(id)
) ENGINE=InnoDB;

-- Solo hay fila de las fases terminadas u omitidas.
CREATE TABLE work_order_stages (
  work_order_id INT NOT NULL,
  stage VARCHAR(20) NOT NULL,
  skipped TINYINT(1) NOT NULL DEFAULT 0,
  reason VARCHAR(200) NOT NULL DEFAULT '',
  closed_at DATETIME NOT NULL,
  user_id INT NOT NULL,
  PRIMARY KEY (work_order_id, stage),
  FOREIGN KEY (work_order_id) REFERENCES work_orders(id),
  FOREIGN KEY (user_id) REFERENCES users(id)
) ENGINE=InnoDB;

-- minutes vacío: el contador está en marcha.
CREATE TABLE work_time_entries (
  id BIGINT AUTO_INCREMENT PRIMARY KEY,
  work_order_id INT NOT NULL,
  stage VARCHAR(20) NOT NULL,
  user_id INT NOT NULL,
  started_at DATETIME NOT NULL,
  minutes INT NULL,
  correction VARCHAR(200) NOT NULL DEFAULT '',
  FOREIGN KEY (work_order_id) REFERENCES work_orders(id),
  FOREIGN KEY (user_id) REFERENCES users(id)
) ENGINE=InnoDB;

-- from_shop y from_line: lo que se descontó de cada reserva del pedido. from_line ya no sale al facturar.
CREATE TABLE work_order_materials (
  id BIGINT AUTO_INCREMENT PRIMARY KEY,
  work_order_id INT NOT NULL,
  product_id INT NOT NULL,
  lot_id BIGINT NULL,
  quantity DECIMAL(12,3) NOT NULL CHECK (quantity > 0),
  waste DECIMAL(12,3) NOT NULL DEFAULT 0,
  unit_cost DECIMAL(12,2) NOT NULL,
  from_shop DECIMAL(12,3) NOT NULL DEFAULT 0,
  from_line DECIMAL(12,3) NOT NULL DEFAULT 0,
  returned TINYINT(1) NOT NULL DEFAULT 0,
  created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  user_id INT NOT NULL,
  FOREIGN KEY (work_order_id) REFERENCES work_orders(id),
  FOREIGN KEY (product_id) REFERENCES products(id),
  FOREIGN KEY (lot_id) REFERENCES stock_lots(id),
  FOREIGN KEY (user_id) REFERENCES users(id),
  CONSTRAINT ck_wom_split CHECK (from_shop + from_line <= quantity)
) ENGINE=InnoDB;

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
  website VARCHAR(120) NOT NULL DEFAULT '',
  iban VARCHAR(34) NOT NULL DEFAULT '',
  payment_terms VARCHAR(300) NOT NULL DEFAULT '',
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

CREATE TABLE purchase_orders (
  id BIGINT AUTO_INCREMENT PRIMARY KEY,
  number VARCHAR(25) NULL UNIQUE,
  supplier_id INT NOT NULL,
  status ENUM('borrador','enviado','parcial','recibido','cancelado') NOT NULL DEFAULT 'borrador',
  order_date DATE NOT NULL,
  expected_date DATE NULL,
  subtotal DECIMAL(12,2) NOT NULL DEFAULT 0,
  vat_total DECIMAL(12,2) NOT NULL DEFAULT 0,
  total DECIMAL(12,2) NOT NULL DEFAULT 0,
  received_total DECIMAL(12,2) NOT NULL DEFAULT 0,
  notes TEXT NULL,
  supplier_invoice_ref VARCHAR(40) NULL,
  due_date DATE NULL,
  created_by INT NOT NULL,
  FOREIGN KEY (supplier_id) REFERENCES suppliers(id),
  FOREIGN KEY (created_by) REFERENCES users(id)
) ENGINE=InnoDB;

CREATE TABLE purchase_order_lines (
  id BIGINT AUTO_INCREMENT PRIMARY KEY,
  order_id BIGINT NOT NULL,
  product_id INT NOT NULL,
  quantity DECIMAL(12,3) NOT NULL,
  received_qty DECIMAL(12,3) NOT NULL DEFAULT 0,
  unit_cost DECIMAL(12,2) NOT NULL,
  vat_rate DECIMAL(4,2) NOT NULL,
  FOREIGN KEY (order_id) REFERENCES purchase_orders(id) ON DELETE CASCADE,
  FOREIGN KEY (product_id) REFERENCES products(id),
  CONSTRAINT ck_po_received CHECK (received_qty BETWEEN 0 AND quantity)
) ENGINE=InnoDB;

CREATE TABLE goods_receipts (
  id BIGINT AUTO_INCREMENT PRIMARY KEY,
  order_id BIGINT NOT NULL,
  received_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  user_id INT NOT NULL,
  notes VARCHAR(200) NULL,
  FOREIGN KEY (order_id) REFERENCES purchase_orders(id),
  FOREIGN KEY (user_id) REFERENCES users(id)
) ENGINE=InnoDB;

CREATE TABLE goods_receipt_lines (
  id BIGINT AUTO_INCREMENT PRIMARY KEY,
  receipt_id BIGINT NOT NULL,
  order_line_id BIGINT NOT NULL,
  quantity DECIMAL(12,3) NOT NULL,
  FOREIGN KEY (receipt_id) REFERENCES goods_receipts(id) ON DELETE CASCADE,
  FOREIGN KEY (order_line_id) REFERENCES purchase_order_lines(id)
) ENGINE=InnoDB;

CREATE TABLE accounts (
  code VARCHAR(10) PRIMARY KEY,
  name VARCHAR(120) NOT NULL,
  active TINYINT(1) NOT NULL DEFAULT 1
) ENGINE=InnoDB;

CREATE TABLE expense_categories (
  id INT AUTO_INCREMENT PRIMARY KEY,
  name VARCHAR(80) NOT NULL UNIQUE,
  vat_pct DECIMAL(5,2) NOT NULL DEFAULT 100,
  expense_pct DECIMAL(5,2) NOT NULL DEFAULT 100,
  active TINYINT(1) NOT NULL DEFAULT 1,
  account VARCHAR(10) NOT NULL DEFAULT '629',
  CONSTRAINT fk_category_account FOREIGN KEY (account) REFERENCES accounts(code)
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
  label VARCHAR(20) NOT NULL DEFAULT '',
  filename VARCHAR(150) NOT NULL,
  mime VARCHAR(40) NOT NULL,
  size INT NOT NULL,
  data LONGBLOB NOT NULL,
  created_by INT NOT NULL,
  created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  KEY ix_attachment_entity (entity, entity_id),
  CONSTRAINT fk_attachment_user FOREIGN KEY (created_by) REFERENCES users(id)
) ENGINE=InnoDB;

CREATE TABLE payments (
  id BIGINT AUTO_INCREMENT PRIMARY KEY,
  direction ENUM('cobro','pago') NOT NULL,
  customer_id INT NULL,
  supplier_id INT NULL,
  sales_document_id BIGINT NULL,
  purchase_order_id BIGINT NULL,
  amount DECIMAL(12,2) NOT NULL CHECK (amount > 0),
  method ENUM('efectivo','transferencia','tarjeta','cheque','otro') NOT NULL,
  paid_on DATE NOT NULL,
  notes VARCHAR(200) NULL,
  user_id INT NOT NULL,
  voided TINYINT(1) NOT NULL DEFAULT 0,
  void_reason VARCHAR(200) NULL,
  created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  supplier_invoice_id BIGINT NULL,
  FOREIGN KEY (customer_id) REFERENCES customers(id),
  FOREIGN KEY (supplier_id) REFERENCES suppliers(id),
  FOREIGN KEY (sales_document_id) REFERENCES sales_documents(id),
  FOREIGN KEY (purchase_order_id) REFERENCES purchase_orders(id),
  FOREIGN KEY (user_id) REFERENCES users(id),
  INDEX (sales_document_id),
  INDEX (purchase_order_id),
  CONSTRAINT fk_payment_sinv FOREIGN KEY (supplier_invoice_id) REFERENCES supplier_invoices(id),
  CHECK ((customer_id IS NULL) <> (supplier_id IS NULL)),
  CHECK ((direction = 'cobro' AND customer_id IS NOT NULL) OR (direction = 'pago' AND supplier_id IS NOT NULL))
) ENGINE=InnoDB;

CREATE TABLE settings (
  k VARCHAR(60) PRIMARY KEY,
  v VARCHAR(255) NOT NULL
) ENGINE=InnoDB;

CREATE TABLE company_logo (
  id TINYINT PRIMARY KEY DEFAULT 1 CHECK (id = 1),
  data MEDIUMBLOB NOT NULL
) ENGINE=InnoDB;

-- Cada fila es un cierre: hasta esa fecha, incluida, no se admiten cambios.
CREATE TABLE fiscal_periods (
  id INT AUTO_INCREMENT PRIMARY KEY,
  closed_until DATE NOT NULL UNIQUE,
  closed_by INT NOT NULL,
  closed_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  CONSTRAINT fk_period_user FOREIGN KEY (closed_by) REFERENCES users(id)
) ENGINE=InnoDB;

-- Aquí están los asientos manuales y, de los periodos cerrados, todos. Los demás se calculan de sus documentos.
CREATE TABLE journal_entries (
  id BIGINT AUTO_INCREMENT PRIMARY KEY,
  number INT NULL,
  entry_date DATE NOT NULL,
  concept VARCHAR(250) NOT NULL,
  source VARCHAR(20) NOT NULL,
  source_id BIGINT NULL,
  period_id INT NULL,
  created_by INT NOT NULL,
  created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  INDEX ix_entry_date (entry_date),
  CONSTRAINT fk_entry_period FOREIGN KEY (period_id) REFERENCES fiscal_periods(id),
  CONSTRAINT fk_entry_user FOREIGN KEY (created_by) REFERENCES users(id)
) ENGINE=InnoDB;

CREATE TABLE journal_lines (
  id BIGINT AUTO_INCREMENT PRIMARY KEY,
  entry_id BIGINT NOT NULL,
  account VARCHAR(10) NOT NULL,
  debit DECIMAL(14,2) NOT NULL DEFAULT 0,
  credit DECIMAL(14,2) NOT NULL DEFAULT 0,
  CONSTRAINT fk_jline_entry FOREIGN KEY (entry_id) REFERENCES journal_entries(id) ON DELETE CASCADE,
  CONSTRAINT fk_jline_account FOREIGN KEY (account) REFERENCES accounts(code),
  CONSTRAINT ck_jline_side CHECK ((debit > 0 AND credit = 0) OR (credit > 0 AND debit = 0))
) ENGINE=InnoDB;

-- Solo se guardan las cuatro últimas cifras de la cuenta, no el IBAN.
CREATE TABLE bank_accounts (
  id INT AUTO_INCREMENT PRIMARY KEY,
  name VARCHAR(80) NOT NULL UNIQUE,
  last4 CHAR(4) NOT NULL DEFAULT '',
  active TINYINT(1) NOT NULL DEFAULT 1
) ENGINE=InnoDB;

-- fingerprint evita repetir un movimiento si se importa dos veces el mismo extracto.
CREATE TABLE bank_transactions (
  id BIGINT AUTO_INCREMENT PRIMARY KEY,
  bank_account_id INT NOT NULL,
  booked_on DATE NOT NULL,
  amount DECIMAL(12,2) NOT NULL,
  concept VARCHAR(250) NOT NULL,
  balance DECIMAL(12,2) NULL,
  fingerprint CHAR(64) NOT NULL,
  status VARCHAR(12) NOT NULL DEFAULT 'pendiente',
  note VARCHAR(200) NULL,
  entry_id BIGINT NULL,
  imported_by INT NOT NULL,
  imported_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  UNIQUE KEY uq_bank_tx (bank_account_id, fingerprint),
  INDEX ix_bank_tx_date (booked_on),
  CONSTRAINT fk_bank_tx_account FOREIGN KEY (bank_account_id) REFERENCES bank_accounts(id),
  CONSTRAINT fk_bank_tx_entry FOREIGN KEY (entry_id) REFERENCES journal_entries(id),
  CONSTRAINT fk_bank_tx_user FOREIGN KEY (imported_by) REFERENCES users(id),
  CONSTRAINT ck_bank_status CHECK (status IN ('pendiente','conciliado','anotado','descartado'))
) ENGINE=InnoDB;

-- Un movimiento del banco puede reunir varios cobros o pagos.
ALTER TABLE payments
  ADD COLUMN bank_transaction_id BIGINT NULL,
  ADD CONSTRAINT fk_payment_bank_tx FOREIGN KEY (bank_transaction_id) REFERENCES bank_transactions(id);

CREATE TABLE backups_log (
  id INT AUTO_INCREMENT PRIMARY KEY,
  file_path VARCHAR(255) NOT NULL,
  kind ENUM('auto','manual','pre-restore') NOT NULL,
  ok TINYINT(1) NOT NULL,
  created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
) ENGINE=InnoDB;

CREATE VIEW v_customer_balance AS
SELECT c.id AS customer_id, c.name,
  COALESCE((SELECT SUM(CASE WHEN d.doc_type='factura' THEN d.total ELSE -d.total END)
            FROM sales_documents d
            WHERE d.customer_id=c.id AND d.doc_type IN ('factura','rectificativa') AND d.status IN ('emitido','anulado')),0)
  - COALESCE((SELECT SUM(p.amount) FROM payments p WHERE p.customer_id=c.id AND p.direction='cobro' AND p.voided=0),0)
  AS balance
FROM customers c;

-- Se debe lo facturado, más lo recibido en pedidos que aún no tienen factura registrada.
CREATE VIEW v_supplier_balance AS
SELECT s.id AS supplier_id, s.name,
  COALESCE((SELECT SUM(i.total - i.withholding_total) FROM supplier_invoices i
            WHERE i.supplier_id=s.id AND i.voided=0),0)
  + COALESCE((SELECT SUM(o.received_total) FROM purchase_orders o
            WHERE o.supplier_id=s.id AND NOT EXISTS (SELECT 1 FROM supplier_invoice_orders x
              JOIN supplier_invoices i ON i.id=x.invoice_id AND i.voided=0 WHERE x.order_id=o.id)),0)
  - COALESCE((SELECT SUM(p.amount) FROM payments p WHERE p.supplier_id=s.id AND p.direction='pago' AND p.voided=0),0)
  AS balance
FROM suppliers s;
