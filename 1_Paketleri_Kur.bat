@echo off
cd /d "%~dp0"
where py >nul 2>nul && (set "PY=py -3") || (set "PY=python")
echo Python paketleri kuruluyor...
%PY% -m pip install -r requirements.txt
echo.
echo Bloomberg API (blpapi) kuruluyor...
%PY% -m pip install --index-url=https://blpapi.bloomberg.com/repository/releases/python/simple/ blpapi
echo.
echo Bitti. Hata varsa sirket proxy ayarlarini kontrol edin.
pause
