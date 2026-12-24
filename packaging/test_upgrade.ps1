<#
 ENT-01: instala una versión anterior, la usa, instala la nueva encima y comprueba que no se pierde nada.
 SOLO PARA MÁQUINAS DE PRUEBA (lo ejecuta .github\workflows\instalador.yml): instala y desinstala el programa y crea y
 borra la base «tapiceria». Se niega a empezar si encuentra una instalación o una base que ya existieran.
#>
param(
    [Parameter(Mandatory)][string]$Old,
    [Parameter(Mandatory)][string]$New,
    [Parameter(Mandatory)][string]$OldVersion,
    [Parameter(Mandatory)][string]$NewVersion
)
$ErrorActionPreference = "Stop"
$dir = "$env:ProgramFiles\Tapiceria ERP"
$admin = "$dir\TapiceriaERP-Admin.exe"
$key = "HKLM:\Software\Microsoft\Windows\CurrentVersion\Uninstall\TapiceriaERP"
$password = "clave-solo-pruebas"
$mariadb = (Get-Item "$env:ProgramFiles\MariaDB*\bin\mariadb.exe" | Select-Object -Last 1).FullName

function Check([bool]$ok, [string]$what) {
    if (-not $ok) { throw "FALLO: $what" }
    Write-Host "[ OK ] $what"
}
function Sql([string]$sql, [string]$db = "") {
    $out = $sql | & $mariadb -u root --default-character-set=utf8mb4 -N -B $db
    if ($LASTEXITCODE -ne 0) { throw "Ha fallado: $sql" }
    return $out
}
function Setup([string]$exe, [string[]]$options) {
    $p = Start-Process $exe -ArgumentList (@("/S") + $options) -Wait -PassThru
    if ($p.ExitCode -ne 0) { throw "$exe ha terminado con el código $($p.ExitCode)" }
}
function Admin([string]$command, [int]$expected = 0) {
    & $admin $command | Out-Host
    Check ($LASTEXITCODE -eq $expected) "TapiceriaERP-Admin $command devuelve $expected"
}

if (Test-Path $dir) { throw "Ya hay una instalación en $dir. Este script es solo para máquinas de prueba." }
if (Sql "SHOW DATABASES LIKE 'tapiceria'") { throw "Ya existe la base «tapiceria». Este script es solo para máquinas de prueba." }

# Versión anterior, en uso
Sql "CREATE DATABASE tapiceria CHARACTER SET utf8mb4 COLLATE utf8mb4_spanish_ci;
     CREATE USER 'tapiceria'@'%' IDENTIFIED BY '$password';
     GRANT ALL PRIVILEGES ON tapiceria.* TO 'tapiceria'@'%';"
Setup $Old @("/HOST=127.0.0.1", "/DBPASS=$password", "/SERVER=1")
Check ((Get-ItemProperty $key).DisplayVersion -eq $OldVersion) "Instalada la $OldVersion"
$env:TAPICERIA_ADMIN_USER = "admin"; $env:TAPICERIA_ADMIN_NAME = "Prueba"; $env:TAPICERIA_ADMIN_PASSWORD = "Clave1234x"
Admin "init-db"
$path = $env:PATH                                     # la 1.0.0 usaría el mysqldump de MySQL si está antes en el PATH
$env:PATH = "$(Split-Path $mariadb);$path"
Admin "backup"
$env:PATH = $path
Sql "INSERT INTO customers (code, name) VALUES ('C-0001', 'Cliente de prueba');
     INSERT INTO products (reference, name, unit, sale_price, stock) VALUES ('T-1', 'Tela', 'm', 22.55, 12.345);" "tapiceria"
$ini = (Get-FileHash "$dir\config\app.ini").Hash
$copies = @(Get-ChildItem "$dir\backups" -File | Where-Object Name -NotLike ".*")
Check ($copies.Count -ge 1) "La $OldVersion ha hecho una copia"

# Se instala la nueva encima
Setup $New @()
Check ((Get-ItemProperty $key).DisplayVersion -eq $NewVersion) "Instalada la $NewVersion encima"
Check ((Get-FileHash "$dir\config\app.ini").Hash -eq $ini) "app.ini no ha cambiado"
Check (-not ($copies | Where-Object { -not (Test-Path $_.FullName) })) "Las copias anteriores siguen en su sitio"
Admin "check" 1                                       # avisa de que falta actualizar la base
Admin "migrate"
Admin "check"
Check ((Sql "SELECT name FROM customers" "tapiceria") -eq "Cliente de prueba") "El cliente sigue en la base"
Check ((Sql "SELECT CONCAT(sale_price, ' ', stock) FROM products" "tapiceria") -eq "22.55 12.345") "El producto conserva precio y existencias"
$after = @(Get-ChildItem "$dir\backups" -File | Where-Object Name -NotLike ".*")
Check ($after.Count -gt $copies.Count) "Se ha hecho una copia antes de actualizar"
$p = Start-Process "$dir\TapiceriaERP.exe" -ArgumentList "--selftest" -Wait -PassThru
Check ($p.ExitCode -eq 0) "El programa instalado arranca"

# Desinstalar conserva los datos
Start-Process "$dir\uninstall.exe" -ArgumentList "/S", "_?=$dir" -Wait
Check (-not (Test-Path "$dir\TapiceriaERP.exe")) "Desinstalado"
Check ((Test-Path "$dir\config\app.ini") -and (Test-Path $after[0].FullName)) "Desinstalar conserva app.ini y las copias"
Write-Host "Todo correcto: de la $OldVersion a la $NewVersion."
