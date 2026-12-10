@echo off
cd /d "%~dp0"
where py >nul 2>nul && (set "PY=py -3") || (set "PY=python")
echo Kurulum ve Bloomberg verisi kontrol ediliyor...
%PY% kontrol.py %*
start "" "%~dp0output"
pause
