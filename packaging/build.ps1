<#
 Genera dist\TapiceriaERP\ (aplicación + herramienta de administración) y un .zip distribuible.
 Uso (desde la raíz del proyecto, con el entorno virtual ya creado):
     .\packaging\build.ps1
 Opcional: -Python ruta\a\python.exe
 Si el disco C: está lleno, use -TempDir D:\temp para los ficheros temporales de PyInstaller.
#>
param(
    [string]$Python = ".\.venv\Scripts\python.exe",
    [string]$TempDir = ""
)
$ErrorActionPreference = "Stop"
$root = Split-Path $PSScriptRoot -Parent
Set-Location $root

if ($TempDir) {
    New-Item -ItemType Directory -Force $TempDir | Out-Null
    $env:TMP = $TempDir; $env:TEMP = $TempDir; $env:PYINSTALLER_CONFIG_DIR = Join-Path $TempDir "pyinstaller"
}
$version = & $Python -c "import sys; sys.path.insert(0,'src'); import tapiceria; print(tapiceria.__version__)"
Write-Host "== Tapicerías Perales $version =="

& $Python -m pip install --quiet -r requirements.txt
& $Python -m PyInstaller packaging\tapiceria.spec --noconfirm --clean --distpath dist --workpath build
if ($LASTEXITCODE -ne 0) { throw "PyInstaller ha fallado" }

$out = Join-Path $root "dist\TapiceriaERP"
# Ficheros editables junto al ejecutable (el programa los busca ahí)
New-Item -ItemType Directory -Force "$out\db", "$out\config", "$out\docs" | Out-Null
Copy-Item db\schema.sql, db\seed.sql, db\setup_db.sql "$out\db" -Force
Copy-Item db\migrations "$out\db" -Recurse -Force
Copy-Item config\app.example.ini "$out\config" -Force
Copy-Item docs\*.md "$out\docs" -Force -ErrorAction SilentlyContinue
Copy-Item README.md "$out" -Force
& $Python packaging\collect_licenses.py "$out\licenses"

# Comprobación rápida del paquete
& "$out\TapiceriaERP-Admin.exe" version
$env:QT_QPA_PLATFORM = "offscreen"
$p = Start-Process "$out\TapiceriaERP.exe" -ArgumentList "--selftest" -Wait -PassThru
Remove-Item Env:\QT_QPA_PLATFORM
if ($p.ExitCode -ne 0) { throw "La autocomprobación de la interfaz ha fallado (código $($p.ExitCode))" }

$zip = Join-Path $root "dist\TapiceriaERP-$version-win64.zip"
if (Test-Path $zip) { Remove-Item $zip }
Compress-Archive -Path $out -DestinationPath $zip
Write-Host "Listo: $zip"
