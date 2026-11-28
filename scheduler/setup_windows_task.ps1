<#
.SYNOPSIS
Registers Windows Task Scheduler jobs for the PSX Shariah Long-Term AI Agent (PKT / UTC+5).

.DESCRIPTION
Creates 3 scheduled tasks assuming your Windows system clock is set to Pakistan Standard Time (UTC+5):
  1. PSX_Shariah_Agent_Open   - Mon-Fri at 09:35 AM PKT (--mode open)
  2. PSX_Shariah_Agent_Close  - Mon-Fri at 04:45 PM PKT (--mode close)
  3. PSX_Shariah_Agent_Weekly - Saturday at 10:00 AM PKT (--mode weekly)
#>

param(
    [string]$ProjectDir = (Split-Path -Parent $PSScriptRoot),
    [string]$PythonExe = "python.exe"
)

$ErrorActionPreference = "Stop"

$Tasks = @(
    @{
        Name = "PSX_Shariah_Agent_Open"
        Description = "PSX Shariah AI Agent Morning Pre-Open/Open Run (09:35 AM PKT, Mon-Fri)"
        Args = "main.py --mode open"
        Trigger = New-ScheduledTaskTrigger -Weekly -DaysOfWeek Monday,Tuesday,Wednesday,Thursday,Friday -At "09:35"
    },
    @{
        Name = "PSX_Shariah_Agent_Close"
        Description = "PSX Shariah AI Agent Evening Post-Close Run (04:45 PM PKT, Mon-Fri)"
        Args = "main.py --mode close"
        Trigger = New-ScheduledTaskTrigger -Weekly -DaysOfWeek Monday,Tuesday,Wednesday,Thursday,Friday -At "16:45"
    },
    @{
        Name = "PSX_Shariah_Agent_Weekly"
        Description = "PSX Shariah AI Agent Weekly Trend Analysis Run (10:00 AM PKT, Saturday)"
        Args = "main.py --mode weekly"
        Trigger = New-ScheduledTaskTrigger -Weekly -DaysOfWeek Saturday -At "10:00"
    }
)

$Settings = New-ScheduledTaskSettingsSet `
    -AllowStartIfOnBatteries `
    -DontStopIfGoingOnBatteries `
    -StartWhenAvailable `
    -ExecutionTimeLimit (New-TimeSpan -Minutes 20)

foreach ($Task in $Tasks) {
    $Action = New-ScheduledTaskAction `
        -Execute $PythonExe `
        -Argument $Task.Args `
        -WorkingDirectory $ProjectDir

    Register-ScheduledTask `
        -TaskName $Task.Name `
        -Description $Task.Description `
        -Action $Action `
        -Trigger $Task.Trigger `
        -Settings $Settings `
        -Force | Out-Null

    Write-Host "Registered scheduled task: $($Task.Name)"
}

Write-Host "All 3 PSX Shariah Agent tasks registered. Verify system timezone is Asia/Karachi (PKT / UTC+5)."
