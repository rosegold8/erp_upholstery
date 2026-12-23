-- 0007: cuentas y movimientos del banco, para conciliarlos con los cobros y pagos.
-- Solo se guardan las cuatro últimas cifras de la cuenta, no el IBAN.
CREATE TABLE bank_accounts (
  id INT AUTO_INCREMENT PRIMARY KEY,
  name VARCHAR(80) NOT NULL UNIQUE,
  last4 CHAR(4) NOT NULL DEFAULT '',
  active TINYINT(1) NOT NULL DEFAULT 1
) ENGINE=InnoDB;

-- fingerprint evita repetir un movimiento si se importa dos veces el mismo extracto.
CREATE TABLE bank_transactions (
  id BIGINT AUTO_INCREMENT PRIMARY KEY,
  bank_account_id INT NOT NULL,
  booked_on DATE NOT NULL,
  amount DECIMAL(12,2) NOT NULL,
  concept VARCHAR(250) NOT NULL,
  balance DECIMAL(12,2) NULL,
  fingerprint CHAR(64) NOT NULL,
  status VARCHAR(12) NOT NULL DEFAULT 'pendiente',
  note VARCHAR(200) NULL,
  entry_id BIGINT NULL,
  imported_by INT NOT NULL,
  imported_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  UNIQUE KEY uq_bank_tx (bank_account_id, fingerprint),
  INDEX ix_bank_tx_date (booked_on),
  CONSTRAINT fk_bank_tx_account FOREIGN KEY (bank_account_id) REFERENCES bank_accounts(id),
  CONSTRAINT fk_bank_tx_entry FOREIGN KEY (entry_id) REFERENCES journal_entries(id),
  CONSTRAINT fk_bank_tx_user FOREIGN KEY (imported_by) REFERENCES users(id)
) ENGINE=InnoDB;

-- Un movimiento del banco puede reunir varios cobros o pagos.
ALTER TABLE payments
  ADD COLUMN bank_transaction_id BIGINT NULL,
  ADD CONSTRAINT fk_payment_bank_tx FOREIGN KEY (bank_transaction_id) REFERENCES bank_transactions(id);
