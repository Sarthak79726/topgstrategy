@echo off
setlocal
TITLE TopGStrategy MT5 Bot Launcher

cd /d "%~dp0"

:: 1. Locate Python Interpreter
set "PYTHON_EXE="
set "PYTHONW_EXE="

if exist "%~dp0venv\Scripts\python.exe" (
    set "PYTHON_EXE=%~dp0venv\Scripts\python.exe"
    set "PYTHONW_EXE=%~dp0venv\Scripts\pythonw.exe"
) else if exist "E:\100_days_of_python\python.exe" (
    set "PYTHON_EXE=E:\100_days_of_python\python.exe"
    set "PYTHONW_EXE=E:\100_days_of_python\pythonw.exe"
) else (
    for /f "tokens=*" %%i in ('where python 2^>nul') do (
        if not defined PYTHON_EXE set "PYTHON_EXE=%%i"
    )
    for /f "tokens=*" %%i in ('where pythonw 2^>nul') do (
        if not defined PYTHONW_EXE set "PYTHONW_EXE=%%i"
    )
)

if not defined PYTHON_EXE (
    echo [ERROR] Python interpreter not found! Please ensure Python is installed and in PATH.
    exit /b 1
)

:: 2. Ensure Logs Directory Exists
if not exist "%~dp0mt5_trading_bot\logs" mkdir "%~dp0mt5_trading_bot\logs"
set "STARTUP_LOG=%~dp0mt5_trading_bot\logs\startup.log"
echo [%date% %time%] Startup initiated with args: %* >> "%STARTUP_LOG%"

:: 3. Check for --foreground flag
set "RUN_FOREGROUND=0"
set "EXTRA_ARGS="

:parse_args
if "%~1"=="" goto after_args
if /i "%~1"=="--foreground" (
    set "RUN_FOREGROUND=1"
    shift
    goto parse_args
)
if /i "%~1"=="-f" (
    set "RUN_FOREGROUND=1"
    shift
    goto parse_args
)
set "EXTRA_ARGS=%EXTRA_ARGS% %1"
shift
goto parse_args
:after_args

echo ==================================================================
echo   Starting TopGStrategy MT5 Automated Trading Bot
echo ==================================================================
echo Python:      %PYTHON_EXE%
echo Project Dir: %~dp0

if "%RUN_FOREGROUND%"=="1" (
    echo Mode:        Interactive Foreground (Press Ctrl+C to stop)
    echo ==================================================================
    "%PYTHON_EXE%" "%~dp0run_bot.py" %EXTRA_ARGS%
    exit /b %errorlevel%
)

echo Mode:        Background Supervisor
if defined PYTHONW_EXE (
    if exist "%PYTHONW_EXE%" (
        start "" "%PYTHONW_EXE%" "%~dp0run_bot.py" %EXTRA_ARGS%
    ) else (
        start "" /b "%PYTHON_EXE%" "%~dp0run_bot.py" %EXTRA_ARGS%
    )
) else (
    start "" /b "%PYTHON_EXE%" "%~dp0run_bot.py" %EXTRA_ARGS%
)

:: Brief pause for supervisor initialization
timeout /t 3 /nobreak >nul

echo ==================================================================
"%PYTHON_EXE%" -m mt5_trading_bot.status
echo ==================================================================
echo Check status anytime with:   status_trading_bot.bat
echo Stop the bot anytime with:    stop_trading_bot.bat
echo ==================================================================

exit /b 0
