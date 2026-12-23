-- 0008: presupuestos de tapicería (tipos de pieza, cálculo de cada trabajo y medidas de las telas).
ALTER TABLE products
  ADD COLUMN usable_width_cm DECIMAL(6,1) NULL AFTER min_stock,
  ADD COLUMN pattern_repeat_cm DECIMAL(6,1) NULL AFTER usable_width_cm;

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

ALTER TABLE sales_document_lines
  ADD COLUMN estimate_id BIGINT NULL,
  ADD CONSTRAINT fk_line_estimate FOREIGN KEY (estimate_id) REFERENCES estimate_items(id);

INSERT IGNORE INTO settings (k, v) VALUES ('estimate_margin_pct', '40'), ('quote_followup_days', '15');
