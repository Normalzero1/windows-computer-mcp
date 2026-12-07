param([Parameter(Mandatory=$true)][string]$InstallDir,[switch]$Server)
. "$PSScriptRoot/common.ps1"
$root = Resolve-SafeRoot $InstallDir
if ($Server) {
    $meta = Read-Installation $root
    Assert-Owner $meta
    Start-ScheduledTask -TaskName ('WindowsComputerMCP-' + $meta.instance)
    Write-Output 'Server startup requested in the owner interactive session. Open settings from its tray icon.'
}
