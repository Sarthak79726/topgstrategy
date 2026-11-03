# PowerShell script to configure TopGStrategy MT5 Bot Automatic Windows Startup
$ErrorActionPreference = "Continue"
$TaskName = "TopGStrategy_MT5_Bot"
$ProjectDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$ActionScript = Join-Path $ProjectDir "start_trading_bot.bat"

Write-Host "==================================================================" -ForegroundColor Cyan
Write-Host "   Configuring TopGStrategy Windows Auto-Startup System          " -ForegroundColor Cyan
Write-Host "==================================================================" -ForegroundColor Cyan
Write-Host "Project Directory: $ProjectDir"
Write-Host "Launcher Script:   $ActionScript"
Write-Host "Current User:      $env:USERNAME"
Write-Host ""

$installedMethods = @()

# -------------------------------------------------------------
# METHOD 1: Windows User Startup Folder (Primary & Native)
# -------------------------------------------------------------
try {
    $StartupDir = [System.Environment]::GetFolderPath([System.Environment+SpecialFolder]::Startup)
    $ShortcutPath = Join-Path $StartupDir "TopGStrategy_MT5_Bot.lnk"

    $WshShell = New-Object -ComObject WScript.Shell
    $Shortcut = $WshShell.CreateShortcut($ShortcutPath)
    $Shortcut.TargetPath = $ActionScript
    $Shortcut.WorkingDirectory = $ProjectDir
    $Shortcut.Description = "Automated startup for TopGStrategy MT5 Trading Bot"
    $Shortcut.WindowStyle = 7 # Minimized
    $Shortcut.Save()

    if (Test-Path $ShortcutPath) {
        Write-Host "[SUCCESS] Windows Startup Folder shortcut configured:" -ForegroundColor Green
        Write-Host "          $ShortcutPath"
        $installedMethods += "Windows Startup Folder Shortcut"
    }
} catch {
    Write-Host "[WARNING] Could not create Startup shortcut: $_" -ForegroundColor Yellow
}

# -------------------------------------------------------------
# METHOD 2: Windows User Registry Run Key (HKCU)
# -------------------------------------------------------------
try {
    $RegPath = "HKCU:\Software\Microsoft\Windows\CurrentVersion\Run"
    $RegCmd = "cmd.exe /c `"$ActionScript`""
    Set-ItemProperty -Path $RegPath -Name $TaskName -Value $RegCmd -ErrorAction Stop
    Write-Host "[SUCCESS] Windows User Registry Run key configured:" -ForegroundColor Green
    Write-Host "          HKCU\Software\Microsoft\Windows\CurrentVersion\Run\$TaskName"
    $installedMethods += "Windows Registry Run Entry (HKCU)"
} catch {
    Write-Host "[WARNING] Could not set Registry Run entry: $_" -ForegroundColor Yellow
}

# -------------------------------------------------------------
# METHOD 3: Windows Task Scheduler (If Elevated Privileges Available)
# -------------------------------------------------------------
try {
    $Action = New-ScheduledTaskAction -Execute "cmd.exe" -Argument "/c `"$ActionScript`"" -WorkingDirectory $ProjectDir
    $Trigger = New-ScheduledTaskTrigger -AtLogOn
    $Settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -ExecutionTimeLimit (New-TimeSpan -Days 0) -MultipleInstances IgnoreNew
    $Principal = New-ScheduledTaskPrincipal -UserId $env:USERNAME -LogonType Interactive -RunLevel Highest

    Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false -ErrorAction SilentlyContinue | Out-Null
    Register-ScheduledTask -TaskName $TaskName -Action $Action -Trigger $Trigger -Settings $Settings -Principal $Principal -Description "Automated background startup for TopGStrategy MT5 Trading Bot" -ErrorAction Stop | Out-Null
    Write-Host "[SUCCESS] Windows Task Scheduler task registered ($TaskName)" -ForegroundColor Green
    $installedMethods += "Windows Scheduled Task ($TaskName)"
} catch {
    Write-Host "[INFO] Task Scheduler registration skipped (requires Run as Administrator)." -ForegroundColor DarkGray
    Write-Host "       Startup Folder & Registry entries are fully active and do not require admin rights." -ForegroundColor DarkGray
}

Write-Host ""
Write-Host "==================================================================" -ForegroundColor Green
Write-Host "   AUTO-STARTUP CONFIGURATION COMPLETE                            " -ForegroundColor Green
Write-Host "==================================================================" -ForegroundColor Green
Write-Host "Active Startup Mechanisms:"
foreach ($m in $installedMethods) {
    Write-Host "  * $m" -ForegroundColor Cyan
}
Write-Host ""
Write-Host "Every time you sign in to Windows, the bot will automatically:"
Write-Host "  1. Launch MetaTrader 5 (if not already open)"
Write-Host "  2. Connect to your configured MT5 account and verify server"
Write-Host "  3. Start the TopGStrategy supervisor in the background"
Write-Host "  4. Continuously monitor XAUUSD M5 and manage positions safely"
Write-Host ""
Write-Host "Management Commands:"
Write-Host "  Check Status:     status_trading_bot.bat"
Write-Host "  Start Now:        start_trading_bot.bat"
Write-Host "  Stop Anytime:     stop_trading_bot.bat"
Write-Host "  Disable Startup:  uninstall_autostart.bat"
Write-Host "==================================================================" -ForegroundColor Green
