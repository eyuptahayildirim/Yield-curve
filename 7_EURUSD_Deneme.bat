@echo off
cd /d "%~dp0"
call "%~dp0_ortam.bat"
if errorlevel 1 goto :son
cd /d "%~dp0eurusd_algo"
echo.
echo EURUSD algo: sentetik (gercek olmayan) veriyle deneme - egitim ve sanal trade, birkac dakika...
"%PY%" main.py deneme %*
if exist "%~dp0eurusd_algo\outputs\pnl.html" start "" "%~dp0eurusd_algo\outputs\pnl.html"
:son
pause
