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
  ('company_website', ''),
  ('company_iban', ''),
  ('company_payment_terms', ''),
  ('advance_pct', '60'),
  ('allow_negative_stock', '0');
INSERT INTO billing_chain (id) VALUES (1);
INSERT INTO expense_categories (name) VALUES
  ('Telas y materiales'), ('Alquiler'), ('Luz, agua y gas'), ('Teléfono e internet'), ('Seguros'),
  ('Cuota de autónomos'), ('Herramientas y maquinaria'), ('Transporte'), ('Gestoría y servicios'), ('Otros gastos');
