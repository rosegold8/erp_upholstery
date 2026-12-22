-- 0002: datos fiscales completos de la empresa, logotipo y registro de cambios (valor anterior y nuevo).
CREATE TABLE company_logo (
  id TINYINT PRIMARY KEY DEFAULT 1 CHECK (id = 1),
  data MEDIUMBLOB NOT NULL
) ENGINE=InnoDB;

ALTER TABLE audit_log ADD COLUMN changes MEDIUMTEXT NULL AFTER detail;

INSERT IGNORE INTO settings (k, v) VALUES
  ('company_postal_code', ''),
  ('company_city', ''),
  ('company_province', ''),
  ('company_email', '');
