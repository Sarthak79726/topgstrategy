@echo off
setlocal
TITLE TopGStrategy MT5 Web Telemetry Dashboard
cd /d "%~dp0"

echo ========================================================
echo   Launching TopGStrategy Web Dashboard at http://localhost:8000
echo ========================================================

set "PYTHON_EXE="
if exist "%~dp0venv\Scripts\python.exe" (
    set "PYTHON_EXE=%~dp0venv\Scripts\python.exe"
) else if exist "E:\100_days_of_python\python.exe" (
    set "PYTHON_EXE=E:\100_days_of_python\python.exe"
) else (
    for /f "tokens=*" %%i in ('where python 2^>nul') do (
        if not defined PYTHON_EXE set "PYTHON_EXE=%%i"
    )
)

if not defined PYTHON_EXE (
    echo [ERROR] Python not found.
    pause
    exit /b 1
)

"%PYTHON_EXE%" -m mt5_trading_bot.main web
pause

