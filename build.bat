@echo off
setlocal
cd /d "%~dp0"
where py >nul 2>nul
if not errorlevel 1 (set "PY=py") else (
  where python >nul 2>nul
  if errorlevel 1 (echo Python 3 wurde nicht gefunden. Bitte Python installieren und PATH aktivieren.& exit /b 1)
  set "PY=python"
)
%PY% -m pip install --upgrade pyinstaller || exit /b 1
%PY% -m PyInstaller --noconfirm --clean --onefile --windowed --name IPMA_Level_D_Lerntrainer --add-data "index.html;." --hidden-import pm_katalog main.py
if errorlevel 1 exit /b 1
echo Fertig: dist\IPMA_Level_D_Lerntrainer.exe
