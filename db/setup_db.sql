-- Ejecutar UNA vez como root de MariaDB:
--   mariadb -u root -p < db/setup_db.sql
-- Antes, cambiar CAMBIAR_PASSWORD por una contraseña propia (y ponerla en config/app.ini).
-- Para acceso desde otros PCs de la LAN usar '%' (o la subred, p. ej. '192.168.1.%').
CREATE DATABASE IF NOT EXISTS tapiceria CHARACTER SET utf8mb4 COLLATE utf8mb4_spanish_ci;
CREATE DATABASE IF NOT EXISTS tapiceria_test CHARACTER SET utf8mb4 COLLATE utf8mb4_spanish_ci;
CREATE USER IF NOT EXISTS 'tapiceria'@'%' IDENTIFIED BY 'CAMBIAR_PASSWORD';
GRANT ALL PRIVILEGES ON tapiceria.* TO 'tapiceria'@'%';
GRANT ALL PRIVILEGES ON tapiceria_test.* TO 'tapiceria'@'%';
FLUSH PRIVILEGES;
