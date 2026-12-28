@echo off
rem Abre a Faxina Win: usa o .exe se ele estiver nesta pasta, senao o Python.
cd /d "%~dp0"
if exist FaxinaWin.exe (
  FaxinaWin.exe %*
) else (
  where py >nul 2>nul && (py -3 faxina_win.py %*) || (python faxina_win.py %*)
)
if errorlevel 1 pause
