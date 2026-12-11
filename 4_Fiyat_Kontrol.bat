@echo off
cd /d "%~dp0"
call "%~dp0_ortam.bat"
if errorlevel 1 goto :son
cd /d "%~dp0"
echo.
echo Bugunun fiyatlari ISL1 - BGN - BVAL sirasiyla cekiliyor, kontrol Excel'i hazirlaniyor...
"%PY%" fiyat_kontrol.py %*
start "" "%~dp0output"
:son
pause
