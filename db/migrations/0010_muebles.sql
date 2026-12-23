-- 0010: ficha de cada mueble, con su cliente, sus trabajos y sus fotos.
CREATE TABLE furniture_items (
  id INT AUTO_INCREMENT PRIMARY KEY,
  customer_id INT NOT NULL,
  name VARCHAR(150) NOT NULL,
  notes TEXT NULL,
  active TINYINT(1) NOT NULL DEFAULT 1,
  created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  FOREIGN KEY (customer_id) REFERENCES customers(id)
) ENGINE=InnoDB;

ALTER TABLE sales_document_lines
  ADD COLUMN furniture_id INT NULL,
  ADD CONSTRAINT fk_line_furniture FOREIGN KEY (furniture_id) REFERENCES furniture_items(id);

-- label: en las fotos de un mueble, «antes» o «despues».
ALTER TABLE attachments ADD COLUMN label VARCHAR(20) NOT NULL DEFAULT '' AFTER entity_id;
