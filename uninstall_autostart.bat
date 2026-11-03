@echo off
TITLE Uninstall TopGStrategy Auto-Startup

cd /d "%~dp0"

echo ==================================================================
echo   Removing Windows Automatic Startup Scheduled Task
echo ==================================================================
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0uninstall_task.ps1"
echo.
pause
