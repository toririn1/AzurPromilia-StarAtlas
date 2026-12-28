@echo off
setlocal
cd /d "%~dp0"
chcp 65001 >nul
if not exist ".venv\Scripts\pythonw.exe" (
  echo 로컬 Python 실행 환경을 찾지 못했습니다.
  pause
  exit /b 1
)
powershell -NoProfile -Command "if (Get-NetTCPConnection -State Listen -LocalPort 18765 -ErrorAction SilentlyContinue) { exit 1 }"
if errorlevel 1 (
  echo 기존 StarAtlas가 실행 중이거나 기본 포트가 사용 중입니다.
  echo 기존 창을 종료한 후 다시 실행하세요.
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
start "" "%~dp0.venv\Scripts\pythonw.exe" -B -X utf8 "%~dp0run_overlay.py" --port 18765 --record-demo
exit /b 0
