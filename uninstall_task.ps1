# PowerShell script to remove TopGStrategy MT5 Bot Automatic Windows Startup
$ErrorActionPreference = "Continue"
$TaskName = "TopGStrategy_MT5_Bot"

Write-Host "==================================================================" -ForegroundColor Cyan
Write-Host "   Removing TopGStrategy Windows Automatic Startup System        " -ForegroundColor Cyan
Write-Host "==================================================================" -ForegroundColor Cyan

# 1. Remove Startup Folder Shortcut
try {
    $StartupDir = [System.Environment]::GetFolderPath([System.Environment+SpecialFolder]::Startup)
    $ShortcutPath = Join-Path $StartupDir "TopGStrategy_MT5_Bot.lnk"
    if (Test-Path $ShortcutPath) {
        Remove-Item $ShortcutPath -Force
        Write-Host "[SUCCESS] Removed Startup Folder shortcut." -ForegroundColor Green
    } else {
        Write-Host "[INFO] Startup Folder shortcut not present." -ForegroundColor DarkGray
    }
} catch {
    Write-Host "[WARNING] Could not remove Startup shortcut: $_" -ForegroundColor Yellow
}

# 2. Remove Registry Run Key Entry
try {
    $RegPath = "HKCU:\Software\Microsoft\Windows\CurrentVersion\Run"
    if (Get-ItemProperty -Path $RegPath -Name $TaskName -ErrorAction SilentlyContinue) {
        Remove-ItemProperty -Path $RegPath -Name $TaskName -ErrorAction Stop
        Write-Host "[SUCCESS] Removed Windows Registry Run key entry." -ForegroundColor Green
    } else {
        Write-Host "[INFO] Registry Run entry not present." -ForegroundColor DarkGray
    }
} catch {
    Write-Host "[WARNING] Could not remove Registry Run entry: $_" -ForegroundColor Yellow
}

# 3. Remove Task Scheduler Task
try {
    Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false -ErrorAction Stop | Out-Null
    Write-Host "[SUCCESS] Removed Windows Scheduled Task." -ForegroundColor Green
} catch {
    # schtasks fallback
    schtasks /delete /tn "$TaskName" /f >$null 2>&1
    Write-Host "[INFO] Scheduled Task cleaned up." -ForegroundColor DarkGray
}

Write-Host ""
Write-Host "==================================================================" -ForegroundColor Green
Write-Host "   AUTO-STARTUP HAS BEEN COMPLETELY DISABLED                     " -ForegroundColor Green
Write-Host "==================================================================" -ForegroundColor Green
