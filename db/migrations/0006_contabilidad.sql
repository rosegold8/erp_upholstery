-- 0006: plan de cuentas, asientos y cierre de periodos.
CREATE TABLE accounts (
  code VARCHAR(10) PRIMARY KEY,
  name VARCHAR(120) NOT NULL,
  active TINYINT(1) NOT NULL DEFAULT 1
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

INSERT INTO accounts (code, name) VALUES
  ('102', 'Capital'),
  ('129', 'Resultado del ejercicio'),
  ('170', 'Deudas a largo plazo con entidades de crédito'),
  ('213', 'Maquinaria y otros bienes de inversión'),
  ('281', 'Amortización acumulada del inmovilizado material'),
  ('400', 'Proveedores y acreedores'),
  ('430', 'Clientes'),
  ('438', 'Anticipos de clientes'),
  ('470', 'Hacienda Pública, deudora'),
  ('472', 'Hacienda Pública, IVA soportado'),
  ('473', 'Hacienda Pública, retenciones y pagos a cuenta'),
  ('475', 'Hacienda Pública, acreedora por IVA'),
  ('4751', 'Hacienda Pública, acreedora por retenciones practicadas'),
  ('476', 'Organismos de la Seguridad Social, acreedores'),
  ('477', 'Hacienda Pública, IVA repercutido'),
  ('520', 'Deudas a corto plazo con entidades de crédito'),
  ('550', 'Titular de la explotación'),
  ('570', 'Caja, euros'),
  ('572', 'Bancos'),
  ('600', 'Compras de mercaderías'),
  ('601', 'Compras de materias primas'),
  ('602', 'Compras de otros aprovisionamientos'),
  ('607', 'Trabajos realizados por otras empresas'),
  ('621', 'Arrendamientos y cánones'),
  ('622', 'Reparaciones y conservación'),
  ('623', 'Servicios de profesionales independientes'),
  ('624', 'Transportes'),
  ('625', 'Primas de seguros'),
  ('626', 'Servicios bancarios y similares'),
  ('627', 'Publicidad, propaganda y relaciones públicas'),
  ('628', 'Suministros'),
  ('629', 'Otros servicios'),
  ('631', 'Otros tributos'),
  ('642', 'Seguridad Social a cargo de la empresa'),
  ('662', 'Intereses de deudas'),
  ('669', 'Otros gastos financieros'),
  ('678', 'Gastos excepcionales'),
  ('681', 'Amortización del inmovilizado material'),
  ('700', 'Ventas de mercaderías'),
  ('705', 'Prestaciones de servicios'),
  ('708', 'Devoluciones de ventas'),
  ('740', 'Subvenciones a la explotación'),
  ('769', 'Otros ingresos financieros'),
  ('778', 'Ingresos excepcionales');

ALTER TABLE expense_categories
  ADD COLUMN account VARCHAR(10) NOT NULL DEFAULT '629';

UPDATE expense_categories SET account='601' WHERE name='Telas y materiales';
UPDATE expense_categories SET account='621' WHERE name='Alquiler';
UPDATE expense_categories SET account='628' WHERE name IN ('Luz, agua y gas', 'Teléfono e internet');
UPDATE expense_categories SET account='625' WHERE name='Seguros';
UPDATE expense_categories SET account='642' WHERE name='Cuota de autónomos';
UPDATE expense_categories SET account='624' WHERE name='Transporte';
UPDATE expense_categories SET account='623' WHERE name='Gestoría y servicios';

ALTER TABLE expense_categories
  ADD CONSTRAINT fk_category_account FOREIGN KEY (account) REFERENCES accounts(code);

-- Fila que se bloquea para que nadie registre nada mientras se cierra un periodo.
INSERT INTO settings (k, v) VALUES ('accounting_lock', '');
