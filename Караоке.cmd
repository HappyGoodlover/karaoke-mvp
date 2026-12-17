@echo off
setlocal
cd /d "%~dp0"
chcp 65001 >nul
set "PYTHONUTF8=1"
set "PYTHONIOENCODING=utf-8"
set "PY=.venv\Scripts\python.exe"
if not exist "%PY%" set "PY=python"
if "%~1"=="" (
    "%PY%" launcher.py
) else (
    "%PY%" main.py %*
)
set "RC=%ERRORLEVEL%"
echo.
pause
exit /b %RC%
