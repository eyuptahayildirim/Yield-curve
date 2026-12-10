@echo off
cd /d "%~dp0"
where py >nul 2>nul && (set "PY=py -3") || (set "PY=python")
echo Bloomberg verisiyle egri kuruluyor (gun sonu)...
%PY% run_bloomberg.py %*
start "" "%~dp0output"
pause
