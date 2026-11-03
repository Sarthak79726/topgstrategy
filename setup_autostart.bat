@echo off
TITLE Setup TopGStrategy Auto-Startup

cd /d "%~dp0"

echo ==================================================================
echo   Configuring Windows Automatic Startup (Task Scheduler)
echo ==================================================================
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0install_task.ps1"
echo.
pause
