@echo off
setlocal
cd /d "%~dp0"
set "PY="
set "PY_ARGS="
if exist ".venv\Scripts\python.exe" set "PY=%CD%\.venv\Scripts\python.exe"
if not defined PY (
  where py >nul 2>nul
  if not errorlevel 1 (set "PY=py"& set "PY_ARGS=-3")
)
if not defined PY (
  where python >nul 2>nul
  if not errorlevel 1 set "PY=python"
)
if not defined PY (
  echo Python 3 wurde nicht gefunden. Installieren Sie Python 64-bit und aktivieren Sie PATH.
  goto :fail
)
"%PY%" %PY_ARGS% -c "import struct,sys; print('Python:',sys.executable); print('Architektur:',struct.calcsize('P')*8,'bit')" || goto :fail
"%PY%" %PY_ARGS% -c "import struct,sys; sys.exit(0 if struct.calcsize('P')*8 == 64 else 1)"
if errorlevel 1 echo HINWEIS: 64-bit Python wird empfohlen; aktuelles Python ist 32-bit.
"%PY%" %PY_ARGS% -m pip install --upgrade pyinstaller
if errorlevel 1 goto :fail
if exist build rmdir /s /q build
if exist dist rmdir /s /q dist
if exist IPMA_Level_D_Lerntrainer.spec del /q IPMA_Level_D_Lerntrainer.spec
"%PY%" %PY_ARGS% -m PyInstaller --noconfirm --clean --onedir --windowed --noupx --name IPMA_Level_D_Lerntrainer --add-data "index.html;." --add-data "pm_loesungen.json;." --hidden-import pm_katalog main.py
if errorlevel 1 goto :fail
echo Fertig: dist\IPMA_Level_D_Lerntrainer\IPMA_Level_D_Lerntrainer.exe
echo Verteilen Sie den gesamten Ordner dist\IPMA_Level_D_Lerntrainer, nicht nur die EXE.
pause
exit /b 0
:fail
echo Build fehlgeschlagen. Pruefen Sie die Meldungen oben.
pause
exit /b 1
