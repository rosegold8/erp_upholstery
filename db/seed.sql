-- Datos iniciales. El usuario administrador se crea con: python -m tapiceria.tools.init_db
INSERT INTO categories (name) VALUES ('Telas'), ('Espumas y rellenos'), ('Herrajes y estructura'), ('Mano de obra');
INSERT INTO settings (k, v) VALUES
  ('company_name', 'Tapicería'),
  ('company_tax_id', ''),
  ('company_address', ''),
  ('company_phone', ''),
  ('company_postal_code', ''),
  ('company_city', ''),
  ('company_province', ''),
  ('company_email', ''),
  ('advance_pct', '60'),
  ('allow_negative_stock', '0');
INSERT INTO billing_chain (id) VALUES (1);
