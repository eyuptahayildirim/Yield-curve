@echo off
cd /d "%~dp0"
call "%~dp0_ortam.bat"
if errorlevel 1 goto :son
cd /d "%~dp0eurusd_algo"
echo.
echo EURUSD algo: Bloomberg'den 1 dk bid/ask cekiliyor (sadece daha once cekilmemis kisim), sonra egitim ve sanal trade...
"%PY%" main.py guncelle %*
if exist "%~dp0eurusd_algo\outputs\pnl.html" start "" "%~dp0eurusd_algo\outputs\pnl.html"
:son
pause
