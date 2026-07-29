@echo off
setlocal EnableExtensions EnableDelayedExpansion
chcp 65001 >nul
cd /d "%~dp0.."

echo === Turistore Avito: Windows build ===
echo Root: %CD%

where py >nul 2>&1
if %ERRORLEVEL%==0 (
  set "PY=py -3.11"
) else (
  set "PY=python"
)

echo.
echo [1/4] Python:
%PY% --version || goto :fail

echo.
echo [2/4] venv + dependencies...
if not exist ".venv\Scripts\python.exe" (
  %PY% -m venv .venv || goto :fail
)
call ".venv\Scripts\activate.bat"
python -m pip install --upgrade pip
python -m pip install -r requirements.txt || goto :fail

echo.
echo [3/4] Icon...
if not exist "assets\icon.ico" (
  python scripts\create_icon.py || goto :fail
)

echo.
echo [4/4] PyInstaller onedir...
if not exist "data\avito_categories_flat.json" (
  echo ERROR: data\avito_categories_flat.json not found.
  echo Put Avito taxonomy JSON files into data\ before building.
  goto :fail
)

python -m PyInstaller packaging\TuristoreAvito.spec --noconfirm --clean || goto :fail

REM Work dirs next to exe (writable mapping / settings / feed)
if not exist "dist\TuristoreAvito\data" mkdir "dist\TuristoreAvito\data"
if not exist "dist\TuristoreAvito\data\uploads" mkdir "dist\TuristoreAvito\data\uploads"
if not exist "dist\TuristoreAvito\output" mkdir "dist\TuristoreAvito\output"
if exist "data\category_mapping.json" (
  copy /Y "data\category_mapping.json" "dist\TuristoreAvito\data\category_mapping.json" >nul
)

echo.
echo DONE: dist\TuristoreAvito\TuristoreAvito.exe
echo Zip the whole dist\TuristoreAvito folder for distribution.
exit /b 0

:fail
echo.
echo BUILD FAILED
exit /b 1
