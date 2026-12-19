# Registers a daily Windows Task Scheduler job that runs an encrypted HealthVault backup.
# Run it yourself (it creates a user-level scheduled task; no admin rights required):
#
#   .\scripts\backup_task.ps1 -PasswordFile "$env:USERPROFILE\.healthvault-backup-pass"
#
# The password file holds the backup password on its first line. Keep it somewhere
# different from the backups so a lost laptop does not take both.
# Pass -Unregister to remove the task.
param(
    [string]$TaskName = "HealthVault Backup",
    [string]$Time = "02:00",
    [string]$OutDir = "$env:USERPROFILE\HealthVaultBackups",
    [string]$PasswordFile = "",
    [switch]$ExcludeDerived,
    [switch]$Unregister
)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
$Python = "python"

if ($Unregister) {
    Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false
    Write-Host "Removed scheduled task '$TaskName'."
    exit 0
}

if (-not (Get-Command $Python -ErrorAction SilentlyContinue)) {
    throw "Python not found on PATH."
}
if (-not $PasswordFile) {
    throw "Pass -PasswordFile pointing at a file whose first line is your backup password (encrypted backups are recommended)."
}
if (-not (Test-Path $PasswordFile)) {
    throw "Password file not found: $PasswordFile"
}
$PasswordFile = (Resolve-Path $PasswordFile).Path
$OutDir = [System.IO.Path]::GetFullPath($OutDir)

$script = Join-Path $Root "scripts\backup_vault.py"
$argParts = @(
    "`"$script`"",
    "backup",
    "--out-dir", "`"$OutDir`"",
    "--encrypt",
    "--password-file", "`"$PasswordFile`""
)
if ($ExcludeDerived) { $argParts += "--exclude-derived" }
$arguments = $argParts -join " "

try {
    $action = New-ScheduledTaskAction -Execute $Python -Argument $arguments -WorkingDirectory $Root
    $trigger = New-ScheduledTaskTrigger -Daily -At $Time
    $settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -DontStopIfGoingOnBatteries -ExecutionTimeLimit (New-TimeSpan -Hours 2)
    Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $trigger -Settings $settings -Description "Encrypted HealthVault vault backup (see docs/BACKUP.md)" -Force | Out-Null
} catch {
    throw "Could not register the scheduled task (run PowerShell without elevation or use Task Scheduler manually): $_"
}

Write-Host "Registered '$TaskName' daily at $Time"
Write-Host "  Python:        $Python"
Write-Host "  Script:        $script"
Write-Host "  Out dir:       $OutDir"
Write-Host "  Password file: $PasswordFile"
Write-Host "Test it now with: $Python $arguments"
Write-Host ""
Write-Host "Retention, the restore drill (scripts/backup_vault.py verify) and deletion are in docs/BACKUP.md."
