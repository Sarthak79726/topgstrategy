# ==============================================================================
# JaduTona Algo - Windows VPS Production Auto-Start & Service Setup
# ==============================================================================
param (
    [string]$Port = "8000",
    [switch]$AllowFirewall = $true
)

$ErrorActionPreference = "Continue"
$ProjectDir = Split-Path -Parent $MyInvocation.MyCommand.Path

Write-Host "==============================================================================" -ForegroundColor Cyan
Write-Host "   JADUTONA ALGO - WINDOWS VPS SERVICE & AUTOSTART CONFIGURATOR               " -ForegroundColor Cyan
Write-Host "==============================================================================" -ForegroundColor Cyan
Write-Host "Project Directory: $ProjectDir"
Write-Host "Target Port:       $Port"
Write-Host "Current User:      $env:USERNAME"
Write-Host ""

# 1. Firewall Inbound Rule Configuration
if ($AllowFirewall) {
    try {
        $RuleName = "JaduTona_Algo_FastAPI_Port_$Port"
        $ExistingRule = Get-NetFirewallRule -Name $RuleName -ErrorAction SilentlyContinue
        if ($null -eq $ExistingRule) {
            New-NetFirewallRule -Name $RuleName -DisplayName "JaduTona Algo Web Dashboard & APIs (TCP $Port)" `
                                -Direction Inbound -LocalPort $Port -Protocol TCP -Action Allow | Out-Null
            Write-Host "[SUCCESS] Windows Firewall rule created for inbound TCP port $Port." -ForegroundColor Green
        } else {
            Write-Host "[INFO] Windows Firewall rule already exists for port $Port." -ForegroundColor Gray
        }
    } catch {
        Write-Host "[WARNING] Could not configure Windows Firewall: $_ (Requires Administrator)" -ForegroundColor Yellow
    }
}

# 2. Windows Startup Folder Configuration
try {
    $StartupDir = [System.Environment]::GetFolderPath([System.Environment+SpecialFolder]::Startup)
    $ShortcutPath = Join-Path $StartupDir "JaduTona_Algo_Platform.lnk"
    $TargetScript = Join-Path $ProjectDir "start_production.bat"

    $WshShell = New-Object -ComObject WScript.Shell
    $Shortcut = $WshShell.CreateShortcut($ShortcutPath)
    $Shortcut.TargetPath = $TargetScript
    $Shortcut.WorkingDirectory = $ProjectDir
    $Shortcut.Description = "Production launcher for JaduTona Algo Trading Platform"
    $Shortcut.WindowStyle = 7 # Minimized
    $Shortcut.Save()

    if (Test-Path $ShortcutPath) {
        Write-Host "[SUCCESS] Windows Startup Folder shortcut registered:" -ForegroundColor Green
        Write-Host "          $ShortcutPath"
    }
} catch {
    Write-Host "[WARNING] Could not create Startup shortcut: $_" -ForegroundColor Yellow
}

# 3. Scheduled Task for Automatic Reboot Recovery
try {
    $TaskName = "JaduTona_Algo_AutoRecovery"
    $Action = New-ScheduledTaskAction -Execute "cmd.exe" -Argument "/c `"$TargetScript`"" -WorkingDirectory $ProjectDir
    $Trigger = New-ScheduledTaskTrigger -AtLogOn
    $Settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1)

    Register-ScheduledTask -TaskName $TaskName -Action $Action -Trigger $Trigger -Settings $Settings -User $env:USERNAME -Force | Out-Null
    Write-Host "[SUCCESS] Scheduled Task registered for automated logon recovery:" -ForegroundColor Green
    Write-Host "          Task Name: $TaskName"
} catch {
    Write-Host "[WARNING] Could not register Scheduled Task: $_ (Requires Administrator for Task Scheduler)" -ForegroundColor Yellow
}

Write-Host ""
Write-Host "==============================================================================" -ForegroundColor Cyan
Write-Host "Configuration complete! Platform will automatically start when Windows boots." -ForegroundColor Cyan
Write-Host "==============================================================================" -ForegroundColor Cyan

