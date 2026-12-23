-- 0011: órdenes de trabajo, con sus fases, tiempos y material gastado.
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
  FOREIGN KEY (user_id) REFERENCES users(id)
) ENGINE=InnoDB;

-- Los pedidos en curso tienen desde ahora la orden de cada trabajo.
INSERT INTO work_orders (sales_document_id, sales_line_id)
  SELECT d.id, l.id FROM sales_documents d JOIN sales_document_lines l ON l.document_id=d.id
  WHERE d.doc_type='pedido' AND d.status='emitido' AND (l.estimate_id IS NOT NULL OR l.furniture_id IS NOT NULL)
  ORDER BY d.id, l.line_no;
