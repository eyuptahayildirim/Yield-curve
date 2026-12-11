@echo off
cd /d "%~dp0"
call "%~dp0_ortam.bat"
if errorlevel 1 goto :son
cd /d "%~dp0"
echo.
echo DIBS egri paneli tarayicida aciliyor. Bu pencere acik kaldikca panel calisir;
echo kapatmak icin bu pencereyi kapatin.
"%PY%" panel.py %*
:son
pause
