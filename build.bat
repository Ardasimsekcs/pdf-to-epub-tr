@echo off
setlocal enabledelayedexpansion
chcp 65001 >nul

cd /d "%~dp0"

set "PYTHON=%~dp0.venv\Scripts\python.exe"
if not exist "%PYTHON%" (
    set "PYTHON=python"
)

set "APP_ONLY=0"
if /I "%~1"=="--app-only" set "APP_ONLY=1"

set "PYINSTALLER_MISSING=0"

echo [0/2] Kullanim kilavuzu PDF ^(KULLANIM.pdf^) olusturuluyor...
"%PYTHON%" build_scripts\build_manual_pdf.py
if errorlevel 1 (
    echo [HATA] KULLANIM.pdf olusturulamadi.
    exit /b 1
)
if not exist "KULLANIM.pdf" (
    echo [HATA] KULLANIM.pdf bulunamadi.
    exit /b 1
)

if "%APP_ONLY%"=="0" (
    echo [1/2] PyInstaller calisma ortami paketi kontrol ediliyor...
    "%PYTHON%" -m PyInstaller --version >nul 2>&1
    if errorlevel 1 (
        set "PYINSTALLER_MISSING=1"
        echo.
        echo [UYARI] PyInstaller kurulu degil. Buyuk calisma ortami paketi ^(dist\EPUBArchiver\^) olusturulamadi.
        echo         Kurmak icin asagidaki komutu calistirin:
        echo             .venv\Scripts\pip install pyinstaller
        echo         Ardindan build.bat betigini yeniden calistirin.
        echo.
    ) else (
        echo [1/2] PyInstaller ile calisma ortami derleniyor ^(--onedir --windowed^)...
        "%PYTHON%" -m PyInstaller --noconfirm --clean epubarchiver.spec
        if errorlevel 1 (
            echo [HATA] PyInstaller derlemesi basarisiz oldu.
            exit /b 1
        )
        copy /Y KULLANIM.pdf dist\EPUBArchiver\KULLANIM.pdf >nul
        if not exist "dist\EPUBArchiver\KULLANIM.pdf" (
            echo [HATA] KULLANIM.pdf dist\EPUBArchiver\ klasorune kopyalanamadi.
            exit /b 1
        )
        echo [1/2] Tamamlandi: dist\EPUBArchiver\
    )
) else (
    echo [1/2] --app-only secildi; PyInstaller adimi atlandi.
)

echo [2/3] Kucuk uygulama guncelleme paketi ^(dist\app-*.zip + .sha256^) olusturuluyor...
"%PYTHON%" build_scripts\build_app_zip.py
if errorlevel 1 (
    echo [HATA] Uygulama zip paketi olusturulamadi.
    exit /b 1
)

if "%APP_ONLY%"=="0" if "%PYINSTALLER_MISSING%"=="0" (
    echo [3/3] Inno Setup kurulum programi ^(dist\EPUBArchiver-Kurulum-*.exe^) kontrol ediliyor...
    set "ISCC="
    if exist "C:\Program Files (x86)\Inno Setup 6\ISCC.exe" set "ISCC=C:\Program Files (x86)\Inno Setup 6\ISCC.exe"
    if not defined ISCC if exist "C:\Program Files\Inno Setup 6\ISCC.exe" set "ISCC=C:\Program Files\Inno Setup 6\ISCC.exe"
    if not defined ISCC if exist "%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe" set "ISCC=%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe"
    if not defined ISCC (
        for /f "delims=" %%I in ('where ISCC.exe 2^>nul') do if not defined ISCC set "ISCC=%%I"
    )
    if defined ISCC (
        "%PYTHON%" -c "from epubarchiver.version import APP_VERSION; print(APP_VERSION)" > "%TEMP%\epubarchiver_ver.txt"
        set /p APP_VER=<"%TEMP%\epubarchiver_ver.txt"
        del /q "%TEMP%\epubarchiver_ver.txt" 2>nul
        echo [3/3] Inno Setup derleniyor ^(v!APP_VER!^)...
        "!ISCC!" "/DAppVersion=!APP_VER!" build_scripts\installer.iss
        if errorlevel 1 (
            echo [HATA] Inno Setup kurulum paketi olusturulamadi.
            exit /b 1
        )
        echo [3/3] Tamamlandi: dist\EPUBArchiver-Kurulum-!APP_VER!.exe
    ) else (
        echo [UYARI] Inno Setup 6 ^(ISCC.exe^) bulunamadi; kurulum .exe dosyasi atlandi.
        echo         Kurmak icin: winget install --id JRSoftware.InnoSetup -e
    )
)

if "%PYINSTALLER_MISSING%"=="1" (
    echo.
    echo [BILGI] Kucuk guncelleme paketi olusturuldu; ancak tam paket icin PyInstaller kurulu olmalidir.
    exit /b 1
)

echo.
echo [TAMAM] Derleme basariyla tamamlandi.
exit /b 0
