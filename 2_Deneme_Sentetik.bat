@echo off
cd /d "%~dp0"
call "%~dp0_ortam.bat"
if errorlevel 1 goto :son
cd /d "%~dp0"
echo.
echo Sentetik (gercek olmayan) piyasa ile deneme calisiyor, yaklasik 1 dakika...
"%PY%" demo_synthetic.py
start "" "%~dp0output_synthetic"
:son
pause
