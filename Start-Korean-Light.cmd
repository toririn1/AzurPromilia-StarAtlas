@echo off
setlocal
cd /d "%~dp0"
chcp 65001 >nul
set "PYTHON=%~dp0.venv\Scripts\pythonw.exe"
if not exist "%PYTHON%" set "PYTHON=%~dp0..\StarAtlas-KO\.venv\Scripts\pythonw.exe"
if not exist "%PYTHON%" (
  echo Existing Python environment not found. See README_LIGHT_CAPTURE.md.
  pause
  exit /b 1
)
powershell -NoProfile -Command "if (Get-NetTCPConnection -State Listen -LocalPort 18765 -ErrorAction SilentlyContinue) { exit 1 }"
if errorlevel 1 (
  echo Another StarAtlas instance is listening on port 18765. Close it first.
  pause
  exit /b 1
)
if not exist "%~dp0state\tmp" mkdir "%~dp0state\tmp"
set "TEMP=%~dp0state\tmp"
set "TMP=%~dp0state\tmp"
set "PYTHONDONTWRITEBYTECODE=1"
set "AP_DISABLE_UPDATE_CHECK=1"
set "AP_DISABLE_WORKSHOP=1"
set "AP_LOG_DIR=%~dp0logs"
start "" "%PYTHON%" -B -X utf8 "%~dp0run_overlay.py" --port 18765 --capture-preset light
exit /b 0
