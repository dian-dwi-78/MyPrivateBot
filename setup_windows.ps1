# PowerShell Setup Script for MyPrivateBot on Windows 10/11
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

Write-Host "=== MyPrivateBot Windows Setup ===" -ForegroundColor Cyan

if (-not (Get-Command python -ErrorAction SilentlyContinue)) {
    Write-Host "ERROR: Python 3.11+ not found in PATH. Install Python from python.org or winget install Python.Python.3.12" -ForegroundColor Red
    exit 1
}

if (-not (Test-Path ".venv")) {
    Write-Host "-> Creating Python virtual environment (.venv)..."
    python -m venv .venv
}

Write-Host "-> Installing dependencies from requirements.txt..."
& .\.venv\Scripts\python.exe -m pip install --upgrade pip
& .\.venv\Scripts\pip.exe install -r requirements.txt

Write-Host "-> Running setup wizard..."
& .\.venv\Scripts\python.exe scripts\setup.py

Write-Host "-> Creating Desktop shortcut..."
& .\.venv\Scripts\python.exe scripts\create_shortcut.py

Write-Host "`nSetup complete! Double-click the Desktop shortcut or start_windows.bat to run MyPrivateBot." -ForegroundColor Green
