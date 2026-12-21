-- Ejecutar UNA vez como root de MariaDB. En el SÍMBOLO DEL SISTEMA (PowerShell no admite "<"):
--   "C:\Program Files\MariaDB 13.0\bin\mariadb.exe" -u root -p < db\setup_db.sql
-- Antes, cambiar CAMBIAR_PASSWORD por una contraseña propia (y ponerla en config\app.ini).
-- Para limitar desde dónde puede entrar el usuario, sustituir '%' por su red, p. ej. '192.168.1.%'.
CREATE DATABASE IF NOT EXISTS tapiceria CHARACTER SET utf8mb4 COLLATE utf8mb4_spanish_ci;
CREATE USER IF NOT EXISTS 'tapiceria'@'%' IDENTIFIED BY 'CAMBIAR_PASSWORD';
GRANT ALL PRIVILEGES ON tapiceria.* TO 'tapiceria'@'%';

-- SOLO PARA DESARROLLO (pruebas de integración; esa base se vacía en cada ejecución).
-- No lo active en un servidor de producción.
-- CREATE DATABASE IF NOT EXISTS tapiceria_test CHARACTER SET utf8mb4 COLLATE utf8mb4_spanish_ci;
-- GRANT ALL PRIVILEGES ON tapiceria_test.* TO 'tapiceria'@'%';
FLUSH PRIVILEGES;
