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
        echo [1/2] Tamamlandi: dist\EPUBArchiver\
    )
) else (
    echo [1/2] --app-only secildi; PyInstaller adimi atlandi.
)

echo [2/2] Kucuk uygulama guncelleme paketi ^(dist\app-*.zip + .sha256^) olusturuluyor...
"%PYTHON%" build_scripts\build_app_zip.py
if errorlevel 1 (
    echo [HATA] Uygulama zip paketi olusturulamadi.
    exit /b 1
)

if "%PYINSTALLER_MISSING%"=="1" (
    echo.
    echo [BILGI] Kucuk guncelleme paketi olusturuldu; ancak tam paket icin PyInstaller kurulu olmalidir.
    exit /b 1
)

echo.
echo [TAMAM] Derleme basariyla tamamlandi.
exit /b 0
