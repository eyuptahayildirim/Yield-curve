@echo off
rem ======================================================================
rem  DIBS egri - KURULUMU BASLATIR. dibs_kurulum.py ile ayni klasorde durmali.
rem  Anaconda'yi bulur, conda activate yapar ve dibs_kurulum.py'yi
rem  Anaconda'nin python.exe'siyle calistirir (app_eyup.bat'taki gibi).
rem ======================================================================
cd /d "%~dp0"
call :ortam
if errorlevel 1 goto :hata
cd /d "%~dp0"
"%PY%" "%~dp0dibs_kurulum.py" %*
if errorlevel 1 goto :hata
exit /b 0
:hata
echo.
echo Kurulum tamamlanamadi. Yukaridaki mesajlara bakin.
pause
exit /b 1

rem ======================================================================
rem  Asagisi proje klasorundeki _ortam.bat ile aynidir.
rem ======================================================================
:ortam
rem ======================================================================
rem  DIBS egri - Python ortamini hazirlar. Diger .bat dosyalari bunu cagirir.
rem  Anaconda'yi bulur, "conda activate" yapar ve PY degiskenine python.exe'nin
rem  tam yolunu yazar. Yontem sizin app_eyup.bat dosyanizdakiyle aynidir:
rem      call C:\Users\...\Anaconda3\Library\bin\conda activate
rem      "C:\Users\...\Anaconda3\python.exe" program.py
rem
rem  Kurulum programi asagidaki PY_FIXED satirina, kurulumu calistiran
rem  python.exe'nin yolunu yazar. Baska bir Python kullanmak isterseniz bu
rem  satiri Not Defteri ile degistirin, ornek:
rem      set "PY_FIXED=C:\Users\KULLANICI\Anaconda3\python.exe"
rem  Bos birakilirsa Anaconda bilinen klasorlerde aranir.
rem ======================================================================
set "PY_FIXED="

set "PY="
set "CONDA_ENV="
set "CONDA_ROOT="
set "ENV_ARG="

rem --- 1) Kurulumun yazdigi ya da elle verilen yol
if not defined PY_FIXED goto :ara
if exist "%PY_FIXED%" set "PY=%PY_FIXED%"
if defined PY goto :klasor
echo UYARI: _ortam.bat icindeki PY_FIXED yolu bulunamadi: %PY_FIXED%
echo        Anaconda bilinen klasorlerde aranacak.

rem --- 2) Bilinen Anaconda / Miniconda klasorleri
:ara
call :dene "%CONDA_PREFIX%"
if not defined PY call :dene "%USERPROFILE%\Anaconda3"
if not defined PY call :dene "%USERPROFILE%\Miniconda3"
if not defined PY call :dene "%LOCALAPPDATA%\anaconda3"
if not defined PY call :dene "%LOCALAPPDATA%\Continuum\anaconda3"
if not defined PY call :dene "%ProgramData%\Anaconda3"
if not defined PY call :dene "%ProgramData%\Miniconda3"
if not defined PY call :dene "C:\Anaconda3"
if not defined PY call :dene "C:\Miniconda3"
if defined PY goto :klasor

rem --- 3) PATH uzerindeki python (Microsoft Store kisayolu haric)
for /f "delims=" %%P in ('where python 2^>nul ^| findstr /v /i "WindowsApps"') do if not defined PY set "PY=%%P"
if not defined PY goto :yok

rem --- conda ortami: base mi, envs\AD mi?
:klasor
for %%I in ("%PY%") do set "CONDA_ENV=%%~dpI"
set "CONDA_ENV=%CONDA_ENV:~0,-1%"
if exist "%CONDA_ENV%\Library\bin\conda.bat" set "CONDA_ROOT=%CONDA_ENV%"
if exist "%CONDA_ENV%\condabin\conda.bat" set "CONDA_ROOT=%CONDA_ENV%"
if defined CONDA_ROOT goto :aktif
for %%I in ("%CONDA_ENV%\..\..") do set "CONDA_ROOT=%%~fI"
if exist "%CONDA_ROOT%\Library\bin\conda.bat" set "ENV_ARG=%CONDA_ENV%"
if exist "%CONDA_ROOT%\condabin\conda.bat" set "ENV_ARG=%CONDA_ENV%"
if defined ENV_ARG goto :aktif
set "CONDA_ROOT="
goto :dogrula

rem --- conda activate (base icin argumansiz, app_eyup.bat'taki gibi)
:aktif
if exist "%CONDA_ROOT%\Library\bin\conda.bat" goto :aktif_lib
if exist "%CONDA_ROOT%\condabin\conda.bat" goto :aktif_condabin
goto :dogrula
:aktif_lib
if defined ENV_ARG goto :aktif_lib_env
call "%CONDA_ROOT%\Library\bin\conda.bat" activate
goto :dogrula
:aktif_lib_env
call "%CONDA_ROOT%\Library\bin\conda.bat" activate "%ENV_ARG%"
goto :dogrula
:aktif_condabin
if defined ENV_ARG goto :aktif_condabin_env
call "%CONDA_ROOT%\condabin\conda.bat" activate
goto :dogrula
:aktif_condabin_env
call "%CONDA_ROOT%\condabin\conda.bat" activate "%ENV_ARG%"
goto :dogrula

rem --- Python calisiyor mu, surumu 3.9 ya da ustu mu?
:dogrula
"%PY%" -c "import sys; sys.exit(0 if sys.version_info >= (3, 9) else 3)" >nul 2>nul
set "RC=%ERRORLEVEL%"
if "%RC%"=="0" goto :tamam
if "%RC%"=="3" goto :eski
goto :calismiyor

:tamam
echo Python: %PY%
exit /b 0

:yok
echo.
echo HATA: Python (Anaconda) bulunamadi.
echo _ortam.bat dosyasini Not Defteri ile acin ve PY_FIXED satirina python.exe yolunu yazin, ornek:
echo     set "PY_FIXED=%USERPROFILE%\Anaconda3\python.exe"
exit /b 1

:eski
echo.
echo HATA: Python 3.9 ya da ustu gerekiyor. Bulunan: %PY%
echo _ortam.bat icindeki PY_FIXED satirina dogru python.exe yolunu yazin.
exit /b 1

:calismiyor
echo.
echo HATA: Python calistirilamadi: %PY%
echo _ortam.bat icindeki PY_FIXED satirina dogru python.exe yolunu yazin.
exit /b 1

rem --- yardimci: verilen klasorde python.exe varsa PY'ye yaz
:dene
if "%~1"=="" exit /b 0
if exist "%~1\python.exe" set "PY=%~1\python.exe"
exit /b 0
