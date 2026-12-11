@echo off
setlocal
cd /d "%~dp0"

echo ========================================
echo   MyPrivateBot - Safe Update
echo ========================================
echo (.env dan database Anda tidak akan di-reset)
echo.

if not exist ".venv\Scripts\python.exe" (
    echo [ERROR] .venv tidak ditemukan. Jalankan setup_windows.bat terlebih dahulu.
    pause
    exit /b 1
)

".venv\Scripts\python.exe" scripts\update.py
if errorlevel 1 (
    echo.
    echo [ERROR] Update gagal. Backup database tersimpan di folder backups\.
    pause
    exit /b 1
)

echo.
echo ========================================
echo   Update selesai! Silakan jalankan ulang
echo   aplikasi lewat shortcut Desktop.
echo ========================================
pause
