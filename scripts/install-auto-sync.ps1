# Registers the "Fundly AutoSync" scheduled task for your Windows account.
# Runs every 15 minutes and at sign-in. If the PC was off or offline, it runs
# as soon as the PC is back and online. Re-running this script is safe.

$script = Join-Path $PSScriptRoot "auto-sync.ps1"
$action = New-ScheduledTaskAction -Execute "powershell.exe" `
    -Argument "-NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File `"$script`""
$every15 = New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(1) `
    -RepetitionInterval (New-TimeSpan -Minutes 15)
$atLogOn = New-ScheduledTaskTrigger -AtLogOn
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -RunOnlyIfNetworkAvailable `
    -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -MultipleInstances IgnoreNew `
    -ExecutionTimeLimit (New-TimeSpan -Minutes 5)
$me = [System.Security.Principal.WindowsIdentity]::GetCurrent().Name
$principal = New-ScheduledTaskPrincipal -UserId $me -LogonType Interactive -RunLevel Limited
try {
    Register-ScheduledTask -TaskName "Fundly AutoSync" -Action $action `
        -Trigger @($every15, $atLogOn) -Settings $settings -Principal $principal -Force `
        -ErrorAction Stop | Out-Null
} catch {
    Write-Host "Could not create the task: $($_.Exception.Message)"
    Write-Host "Close this window, open PowerShell with 'Run as administrator', and run this script again."
    exit 1
}
Write-Host "Installed. Log file: $env:LOCALAPPDATA\fundly-autosync.log"
Start-ScheduledTask -TaskName "Fundly AutoSync"
