@echo off
setlocal
TITLE MT5 Trading Bot - Live Real Trading Mode
cd /d "%~dp0"

echo ===================================================
echo   Starting MT5 Automated Trading Bot (LIVE MODE)
echo ===================================================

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

"%PYTHON_EXE%" "%~dp0run_bot.py" --mode LIVE --confirm-live
pause
