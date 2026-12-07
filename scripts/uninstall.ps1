param([Parameter(Mandatory=$true)][string]$InstallDir, [switch]$RemoveData, [switch]$SkipHostChanges)
. "$PSScriptRoot/common.ps1"
$meta = Read-Installation $InstallDir
Assert-Owner $meta
$root = $meta.root
$lock = [IO.File]::Open((Join-Path $root 'maintenance.lock'), 'OpenOrCreate', 'ReadWrite', 'None')
try {
    if (-not $SkipHostChanges) {
        Assert-Admin
        $name = 'WindowsComputerMCP-' + $meta.instance
        $task = Get-ScheduledTask -TaskName $name -ErrorAction SilentlyContinue
        if ($task) {
            if ($task.Description -ne $root) { throw 'Task ownership mismatch' }
            Disable-ScheduledTask -TaskName $name | Out-Null
            Unregister-ScheduledTask -TaskName $name -Confirm:$false
        }
        $rule = Get-NetFirewallRule -Name $name -ErrorAction SilentlyContinue
        if ($rule) {
            if ($rule.Description -ne $root) { throw 'Firewall ownership mismatch' }
            $rule | Remove-NetFirewallRule
        }
    }
    & (Join-Path $PSScriptRoot 'stop.ps1') -InstallDir $root
    Remove-InstalledPythonAlias $root
    foreach ($part in @('releases','runtime')) { Remove-ManagedPath $root (Join-Path $root $part) }
    foreach ($part in @('current.json','launch.ps1','start.lock')) {
        $path = Assert-ChildPath $root (Join-Path $root $part)
        if (Test-Path -LiteralPath $path) { Remove-Item -LiteralPath $path }
    }
    if ($RemoveData) {
        Remove-ManagedPath $root (Join-Path $root 'shared')
        Remove-Item -LiteralPath (Join-Path $root 'installation.json')
    }
    Write-Output 'Application removed. Unrelated files retained.'
    if (-not $RemoveData) { Write-Output 'Configuration, token, profile and installation identity retained for reinstall.' }
    if ($SkipHostChanges) { Write-Output 'Host firewall/startup resources were not changed.' }
} finally { $lock.Dispose() }
