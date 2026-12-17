@echo off
cd /d "%~dp0"
call "%~dp0_ortam.bat"
if errorlevel 1 goto :son
cd /d "%~dp0eurusd_algo"
echo.
echo EURUSD algo: canli Bloomberg fiyatiyla SANAL trade (gercek emir gonderilmez). Durdurmak icin Ctrl+C.
echo Once 8_EURUSD_Bloomberg.bat ile en az bir kez model egitilmis olmali.
if exist "%~dp0eurusd_algo\outputs\pnl.html" start "" "%~dp0eurusd_algo\outputs\pnl.html"
"%PY%" main.py live --source blpapi %*
:son
pause
