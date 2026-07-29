# Turistore → Avito — Windows build (venv + deps + PyInstaller)
$ErrorActionPreference = "Stop"
Set-Location (Split-Path $PSScriptRoot -Parent)
Write-Host "=== Turistore Avito: Windows build ==="
Write-Host "Root: $(Get-Location)"

$py = $null
if (Get-Command py -ErrorAction SilentlyContinue) {
    $py = "py -3.11"
} elseif (Get-Command python -ErrorAction SilentlyContinue) {
    $py = "python"
} else {
    throw "Python not found. Install Python 3.11+ and retry."
}

Write-Host "`n[1/4] Python:"
Invoke-Expression "$py --version"

Write-Host "`n[2/4] venv + dependencies..."
if (-not (Test-Path ".venv\Scripts\python.exe")) {
    Invoke-Expression "$py -m venv .venv"
}
& .\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r requirements.txt

Write-Host "`n[3/4] Icon..."
if (-not (Test-Path "assets\icon.ico")) {
    python scripts\create_icon.py
}

Write-Host "`n[4/4] PyInstaller onedir..."
if (-not (Test-Path "data\avito_categories_flat.json")) {
    throw "data\avito_categories_flat.json missing — fill data\ before build."
}

python -m PyInstaller packaging\TuristoreAvito.spec --noconfirm --clean

New-Item -ItemType Directory -Force -Path "dist\TuristoreAvito\data\uploads" | Out-Null
New-Item -ItemType Directory -Force -Path "dist\TuristoreAvito\output" | Out-Null
if (Test-Path "data\category_mapping.json") {
    Copy-Item "data\category_mapping.json" "dist\TuristoreAvito\data\category_mapping.json" -Force
}

Write-Host "`nDONE: dist\TuristoreAvito\TuristoreAvito.exe"
Write-Host "Zip the whole dist\TuristoreAvito folder for distribution."
