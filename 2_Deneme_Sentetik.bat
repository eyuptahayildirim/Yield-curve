@echo off
cd /d "%~dp0"
where py >nul 2>nul && (set "PY=py -3") || (set "PY=python")
echo Sentetik (gercek olmayan) piyasa ile deneme calisiyor, yaklasik 1 dakika...
%PY% demo_synthetic.py
start "" "%~dp0output_synthetic"
pause
