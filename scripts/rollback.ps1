param([Parameter(Mandatory=$true)][string]$InstallDir)
. "$PSScriptRoot/common.ps1"
$meta = Read-Installation $InstallDir
Assert-Owner $meta
$root = $meta.root
$lock = [IO.File]::Open((Join-Path $root 'maintenance.lock'), 'OpenOrCreate', 'ReadWrite', 'None')
$wasRunning = $false
$switched = $false
$taskWasEnabled = $false
$taskName = 'WindowsComputerMCP-' + $meta.instance
$configPath = Join-Path $root 'shared/config/server.json'
$configRestored = $false
$runningConfig = [IO.File]::ReadAllBytes($configPath)
try {
    $oldRelease = Get-CurrentRelease $root
    $current = Read-Json (Join-Path $root 'current.json')
    if (-not ($current.PSObject.Properties.Name -contains 'previous') -or $current.previous -notmatch '^\d+\.\d+\.\d+(?:-[A-Za-z0-9.-]+)?$') { throw 'No previous release is recorded' }
    $target = Assert-ChildPath $root (Join-Path $root ('releases/' + $current.previous))
    $checkConfig = $configPath
    $preGuiConfig = Join-Path $root 'shared/config/server.json.before-0.2.0'
    if ([version]$current.previous -lt [version]'0.2.0' -and (Test-Path -LiteralPath $preGuiConfig)) { $checkConfig = $preGuiConfig }
    Set-RuntimeEnvironment $root
    Invoke-Native (Join-Path $target '.venv/Scripts/python.exe') @('-m','windows_computer_mcp','check','--config',$checkConfig,'--json')
    $task = Get-ScheduledTask -TaskName $taskName -ErrorAction SilentlyContinue
    if ($task -and $task.Description -ne $root) { throw 'Task ownership mismatch' }
    if ($task -and $task.State -ne 'Disabled') { Disable-ScheduledTask -TaskName $taskName | Out-Null; $taskWasEnabled = $true }
    $wasRunning = $null -ne (Get-ServerProcess $root)
    if ($wasRunning) { & (Join-Path $oldRelease 'scripts/stop.ps1') -InstallDir $root }
    if ($checkConfig -ne $configPath) {
        [IO.File]::WriteAllBytes($configPath,[IO.File]::ReadAllBytes($checkConfig))
        $configRestored = $true
    }
    Write-Json (Join-Path $root 'current.json') @{release=$current.previous; previous=$current.release}
    $switched = $true
    if ($wasRunning) { & (Join-Path $target 'scripts/start.ps1') -InstallDir $root -FromMaintenance }
} catch {
    $failure = $_
    if ($switched) { & (Join-Path $target 'scripts/stop.ps1') -InstallDir $root; Write-Json (Join-Path $root 'current.json') $current }
    if ($configRestored) { [IO.File]::WriteAllBytes($configPath,$runningConfig) }
    if ($wasRunning) { & (Join-Path $oldRelease 'scripts/start.ps1') -InstallDir $root -FromMaintenance }
    throw $failure
} finally {
    try { if ($taskWasEnabled) { Enable-ScheduledTask -TaskName $taskName | Out-Null } }
    finally { $lock.Dispose() }
}
