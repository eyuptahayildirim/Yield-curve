@echo off
cd /d "%~dp0"
call "%~dp0_ortam.bat"
if errorlevel 1 goto :son
cd /d "%~dp0"
echo.
echo TimesFM 2.5 (istege bagli egri tahmin modeli) kuruluyor.
echo Ayri bir Python 3.11 ortami (timesfm_env) ve ~1 GB model indirilir; toplam ~3 GB.
echo Anaconda ortaminiza dokunulmaz.
echo.
"%PY%" timesfm_kur.py
:son
pause
