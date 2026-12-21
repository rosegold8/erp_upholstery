<#
 Genera dist\TapiceriaERP-Setup-<versión>.exe con NSIS (licencia zlib, software libre).
 Requisitos: haber ejecutado antes .\packaging\build.ps1 (crea dist\TapiceriaERP\) y tener NSIS.
 NSIS se busca en: -Makensis, la variable NSIS_HOME, el PATH, D:\Tools\NSIS y Archivos de programa.
 Descarga manual (zip portátil, sin instalar): https://nsis.sourceforge.io/Download
 Uso:
     .\packaging\build_installer.ps1
     .\packaging\build_installer.ps1 -Makensis D:\Tools\NSIS\makensis.exe
     .\packaging\build_installer.ps1 -TestUser      # variante sin administrador, solo para pruebas
#>
param(
    [string]$Makensis = "",
    [string]$Python = ".\.venv\Scripts\python.exe",
    [switch]$TestUser
)
$ErrorActionPreference = "Stop"
$root = Split-Path $PSScriptRoot -Parent
Set-Location $root

if (-not $Makensis) {
    $candidates = @()
    if ($env:NSIS_HOME) { $candidates += Join-Path $env:NSIS_HOME "makensis.exe" }
    $cmd = Get-Command makensis.exe -ErrorAction SilentlyContinue
    if ($cmd) { $candidates += $cmd.Source }
    $candidates += "D:\Tools\NSIS\makensis.exe", "$env:ProgramFiles\NSIS\makensis.exe", "${env:ProgramFiles(x86)}\NSIS\makensis.exe"
    $Makensis = $candidates | Where-Object { $_ -and (Test-Path $_) } | Select-Object -First 1
}
if (-not $Makensis) { throw "No se encuentra makensis.exe. Descargue NSIS (ver la cabecera de este script) y use -Makensis." }

$src = Join-Path $root "dist\TapiceriaERP"
if (-not (Test-Path "$src\TapiceriaERP.exe")) { throw "Falta dist\TapiceriaERP: ejecute antes .\packaging\build.ps1" }
if (Test-Path "$src\config\app.ini") { throw "dist\TapiceriaERP\config\app.ini existe: llevaría una contraseña dentro del instalador. Bórrelo y repita." }

$version = & $Python -c "import sys; sys.path.insert(0,'src'); import tapiceria; print(tapiceria.__version__)"
$name = if ($TestUser) { "TapiceriaERP-Setup-TEST-$version.exe" } else { "TapiceriaERP-Setup-$version.exe" }
$out = Join-Path $root "dist\$name"
$args = @("/V2", "/DVERSION=$version", "/DSRC=$src", "/DOUTFILE=$out", "/DICON=$root\packaging\tapiceria.ico")
if ($TestUser) { $args += "/DTEST_USER" }
& $Makensis @args "$root\packaging\installer.nsi"
if ($LASTEXITCODE -ne 0) { throw "NSIS ha fallado (código $LASTEXITCODE)" }

$hash = (Get-FileHash $out -Algorithm SHA256).Hash.ToLower()
"$hash  $name" | Set-Content -Encoding ascii "$out.sha256"
$mb = [math]::Round((Get-Item $out).Length / 1MB, 1)
Write-Host "Listo: $out ($mb MB)`nSHA-256: $hash"
