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
UPDATE expense_categories SET withholding_model='115' WHERE name='Alquiler';
INSERT INTO tax_parameters (name, valid_from, value) VALUES
  ('simplified_invoice_max', '2000-01-01', 400),
  ('vat_asset_min', '2000-01-01', 3005.06),
  ('operations_347_min', '2000-01-01', 3005.06),
  ('cash_347_min', '2000-01-01', 6000),
  ('irpf_simplified', '2000-01-01', 1),
  ('irpf_instalments', '2000-01-01', 1),
  ('vat_annual', '2000-01-01', 0),
  ('provisions_pct', '2000-01-01', 5),
  ('provisions_pct', '2026-11-26', 10),
  ('provisions_max', '2000-01-01', 2000),
  ('provisions_max', '2026-11-26', 3000),
  ('instalment_pct', '2000-01-01', 20),
  ('instalment_pct', '2027-01-01', 19),
  ('low_income_1_max', '2000-01-01', 9000),
  ('low_income_1_cut', '2000-01-01', 100),
  ('low_income_2_max', '2000-01-01', 10000),
  ('low_income_2_cut', '2000-01-01', 75),
  ('low_income_3_max', '2000-01-01', 11000),
  ('low_income_3_cut', '2000-01-01', 50),
  ('low_income_4_max', '2000-01-01', 12000),
  ('low_income_4_cut', '2000-01-01', 25),
  ('alert_days', '2000-01-01', 15);
