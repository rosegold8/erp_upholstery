-- 0009: rollos y retales de tela, cortes y material reservado por los pedidos.
ALTER TABLE products ADD COLUMN by_roll TINYINT(1) NOT NULL DEFAULT 0 AFTER pattern_repeat_cm;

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

ALTER TABLE stock_movements
  ADD COLUMN lot_id BIGINT NULL,
  ADD CONSTRAINT fk_movement_lot FOREIGN KEY (lot_id) REFERENCES stock_lots(id);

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

-- Los pedidos ya emitidos y sin facturar reservan desde ahora su material.
INSERT INTO stock_reservations (sales_document_id, product_id, on_invoice, quantity)
  SELECT d.id, p.id, 1, SUM(l.quantity) FROM sales_documents d
  JOIN sales_document_lines l ON l.document_id=d.id JOIN products p ON p.id=l.product_id AND p.kind='producto'
  WHERE d.doc_type='pedido' AND d.status='emitido' GROUP BY d.id, p.id;
INSERT INTO stock_reservations (sales_document_id, product_id, on_invoice, quantity)
  SELECT d.id, p.id, 0, SUM(c.quantity) FROM sales_documents d
  JOIN sales_document_lines l ON l.document_id=d.id JOIN estimate_components c ON c.item_id=l.estimate_id
  JOIN products p ON p.id=c.product_id AND p.kind='producto'
  WHERE d.doc_type='pedido' AND d.status='emitido' AND c.quantity > 0
    AND (c.kind='unidades' OR (c.kind='tela' AND p.unit='m') OR (c.kind='espuma_kg' AND p.unit='kg')
         OR (c.kind='espuma_plancha' AND p.unit='ud'))
  GROUP BY d.id, p.id;
