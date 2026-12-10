@echo off
cd /d "%~dp0"
call "%~dp0_ortam.bat"
if errorlevel 1 goto :son
cd /d "%~dp0"
echo.
echo Eksik Python paketleri kuruluyor. Anaconda'da zaten kurulu olanlara dokunulmaz...
"%PY%" -m pip install -r requirements.txt
echo.
echo Bloomberg API (blpapi) kuruluyor...
"%PY%" -m pip install --index-url=https://blpapi.bloomberg.com/repository/releases/python/simple/ blpapi
echo.
echo Bitti. Hata varsa sirket proxy ayarlarini kontrol edin.
:son
pause
