@echo off
cd /d "%~dp0"
call "%~dp0_ortam.bat"
if errorlevel 1 goto :son
cd /d "%~dp0"
echo.
echo Bloomberg verisiyle egri kuruluyor (bugun anlik kotasyonlarla)...
"%PY%" run_bloomberg.py --live %*
start "" "%~dp0output"
:son
pause
