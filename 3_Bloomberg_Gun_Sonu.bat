@echo off
cd /d "%~dp0"
call "%~dp0_ortam.bat"
if errorlevel 1 goto :son
cd /d "%~dp0"
echo.
echo Bloomberg verisiyle egri kuruluyor (gun sonu)...
"%PY%" run_bloomberg.py %*
start "" "%~dp0output"
:son
pause
