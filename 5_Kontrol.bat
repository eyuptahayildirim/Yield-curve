@echo off
cd /d "%~dp0"
call "%~dp0_ortam.bat"
if errorlevel 1 goto :son
cd /d "%~dp0"
echo.
echo Kurulum ve Bloomberg verisi kontrol ediliyor...
"%PY%" kontrol.py %*
start "" "%~dp0output"
:son
pause
