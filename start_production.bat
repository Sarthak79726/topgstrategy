@echo off
setlocal enabledelayedexpansion
TITLE JaduTona Algo - Production Platform Launcher
cd /d "%~dp0"

echo ==============================================================================
echo      JADUTONA ALGO - CLOUD-HOSTED ALGORITHMIC TRADING PLATFORM
echo                    Production VPS Startup Sequence
echo ==============================================================================
echo.

:: 1. Locate Python Executable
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
    echo [CRITICAL ERROR] Python 3.11+ interpreter not found.
    echo Please install Python and ensure it is available on system PATH.
    pause
    exit /b 1
)

echo [1/4] Python Environment: %PYTHON_EXE%

:: 2. Apply Database Schema Migrations via Alembic
echo [2/4] Executing Relational Database Migrations...
"%PYTHON_EXE%" -m alembic upgrade head
if %ERRORLEVEL% neq 0 (
    echo [WARNING] Database migration reported exit code %ERRORLEVEL%. Continuing with runtime sync...
) else (
    echo [SUCCESS] Database schema synchronized to latest revision.
)

:: 3. Initializing Logs Directory
if not exist "%~dp0logs" (
    mkdir "%~dp0logs"
)

:: 4. Start FastAPI Production Server & Dashboard
echo [3/4] Launching FastAPI Backend Server (Uvicorn ASGI)...
echo       • REST APIs:     http://localhost:8000/api/
echo       • WebSockets:    ws://localhost:8000/ws/
echo       • Live UI:       http://localhost:8000/
echo       • Swagger Docs:  http://localhost:8000/docs
echo.
echo [4/4] Trading Worker is decoupled and managed independently.
echo       Use the Dashboard [Start] button or run:
echo       "%PYTHON_EXE%" -m mt5_trading_bot.main watchdog --mode DEMO
echo.
echo ==============================================================================
echo    Platform Server Active. Press Ctrl+C in this console to shut down.
echo ==============================================================================

"%PYTHON_EXE%" -m uvicorn mt5_trading_bot.backend.app:app --host 0.0.0.0 --port 8000 --log-level info

pause

