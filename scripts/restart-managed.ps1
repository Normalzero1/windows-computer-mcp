param([Parameter(Mandatory=$true)][string]$InstallDir)
. "$PSScriptRoot/common.ps1"
$meta = Read-Installation $InstallDir
Assert-Owner $meta
Assert-Admin
$resultPath = Join-Path $meta.root 'shared/restart-result.json'
try {
    Start-Sleep -Seconds 2
    & "$PSScriptRoot/configure-host.ps1" -InstallDir $meta.root
    & "$PSScriptRoot/register-startup.ps1" -InstallDir $meta.root
    & "$PSScriptRoot/stop.ps1" -InstallDir $meta.root
    Start-ScheduledTask -TaskName ('WindowsComputerMCP-' + $meta.instance)
    Write-Json $resultPath @{ok=$true; message='Startup requested. Confirm readiness from the tray.'; timestamp=[DateTime]::UtcNow.ToString('o')}
} catch {
    Write-Json $resultPath @{ok=$false; message='Host configuration or restart failed. Run doctor.ps1 and inspect server.err.log.'; timestamp=[DateTime]::UtcNow.ToString('o')}
    exit 1
}
