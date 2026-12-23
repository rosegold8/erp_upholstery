-- 0006: parámetros fiscales con fecha de vigencia y declaraciones presentadas.
-- Para cambiar un valor se añade una fila con su fecha: las anteriores no se tocan.
CREATE TABLE tax_parameters (
  name VARCHAR(40) NOT NULL,
  valid_from DATE NOT NULL,
  value DECIMAL(14,2) NOT NULL,
  PRIMARY KEY (name, valid_from)
) ENGINE=InnoDB;

-- quarter vale 0 en los modelos anuales. boxes guarda en JSON lo presentado y lo que calculaba el programa ese día.
CREATE TABLE tax_filings (
  id BIGINT AUTO_INCREMENT PRIMARY KEY,
  model CHAR(3) NOT NULL,
  year SMALLINT NOT NULL,
  quarter TINYINT NOT NULL,
  filed_on DATE NOT NULL,
  refund TINYINT(1) NOT NULL DEFAULT 0,
  boxes TEXT NOT NULL,
  created_by INT NOT NULL,
  created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  UNIQUE KEY uq_filing (model, year, quarter),
  CONSTRAINT fk_filing_user FOREIGN KEY (created_by) REFERENCES users(id)
) ENGINE=InnoDB;

ALTER TABLE expense_categories
  ADD COLUMN withholding_model CHAR(3) NOT NULL DEFAULT '111';

UPDATE expense_categories SET withholding_model='115' WHERE name='Alquiler';

-- Gastos de difícil justificación y pago fraccionado: Real Decreto-ley 43/2026.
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
