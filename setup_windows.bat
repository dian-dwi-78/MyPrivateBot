@echo off
setlocal
cd /d "%~dp0"

echo ========================================
echo   MyPrivateBot - Windows Setup
echo ========================================
echo.

set "PY_CMD="
where python >nul 2>nul && set "PY_CMD=python"
if "%PY_CMD%"=="" (
    where py >nul 2>nul && set "PY_CMD=py -3"
)

if "%PY_CMD%"=="" (
    echo [ERROR] Python 3.11+ tidak ditemukan di PATH.
    echo Silakan install Python dari https://www.python.org/downloads/
    echo (Pastikan centang "Add Python to PATH" saat install)
    echo.
    pause
    exit /b 1
)

if not exist ".venv\Scripts\python.exe" (
    echo -^> Membuat Python virtual environment (.venv^)...
    %PY_CMD% -m venv .venv
    if errorlevel 1 (
        echo [ERROR] Gagal membuat .venv
        pause
        exit /b 1
    )
)

echo -^> Menginstall dependency dari requirements.txt...
".venv\Scripts\python.exe" -m pip install --upgrade pip
".venv\Scripts\pip.exe" install -r requirements.txt
if errorlevel 1 (
    echo [ERROR] Gagal menginstall dependency Python.
    pause
    exit /b 1
)

echo.
echo -^> Menjalankan Setup Wizard...
".venv\Scripts\python.exe" scripts\setup.py
if errorlevel 1 (
    echo [ERROR] Setup Wizard gagal.
    pause
    exit /b 1
)

echo.
echo -^> Membuat shortcut aplikasi di Desktop...
".venv\Scripts\python.exe" scripts\create_shortcut.py

echo.
echo ============================================================
echo   Setup selesai! Klik 2x shortcut di Desktop atau
echo   start_windows.bat untuk menjalankan MyPrivateBot.
echo ============================================================
pause
