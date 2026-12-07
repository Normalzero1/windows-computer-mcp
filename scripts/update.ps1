param([Parameter(Mandatory=$true)][string]$InstallDir, [Parameter(Mandatory=$true)][string]$PackagePath)
. "$PSScriptRoot/common.ps1"
$meta = Read-Installation $InstallDir
Assert-Owner $meta
$root = $meta.root
$lock = [IO.File]::Open((Join-Path $root 'maintenance.lock'), 'OpenOrCreate', 'ReadWrite', 'None')
$staging = Join-Path $root ('staging-' + [guid]::NewGuid().ToString('N'))
$switched = $false
$stopped = $false
$wasRunning = $false
$taskWasEnabled = $false
$taskName = 'WindowsComputerMCP-' + $meta.instance
try {
    $oldRelease = Get-CurrentRelease $root
    $old = Read-Json (Join-Path $root 'current.json')
    $python = Join-Path $oldRelease '.venv/Scripts/python.exe'
    Assert-Hash $PackagePath ((Get-Content -Raw -LiteralPath ($PackagePath + '.sha256')).Trim())
    # The updater's verifier understands the new release's bundled web assets.
    Invoke-Native $python @((Join-Path $PSScriptRoot 'package.py'),'extract',$PackagePath,$staging)
    $release = Read-Json (Join-Path $staging 'release.json')
    if ($release.version -eq $old.release) { throw 'This release is already active; immutable versions cannot be overwritten' }
    $destination = Assert-ChildPath $root (Join-Path $root ('releases/' + $release.version))
    if (Test-Path -LiteralPath $destination) { throw 'Release directory already exists; use rollback.ps1 or a new version' }
    # Move before building the venv: Windows entry points contain absolute paths.
    Move-Item -LiteralPath $staging -Destination $destination
    Set-RuntimeEnvironment $root
    $bootstrap = Read-Json (Join-Path $destination 'deploy/bootstrap-manifest.json')
    $uv = Join-Path $root 'runtime/uv.exe'
    $existingBootstrap = Read-Json (Join-Path $oldRelease 'deploy/bootstrap-manifest.json')
    if ($bootstrap.uv_sha256 -ne $existingBootstrap.uv_sha256 -or $bootstrap.python_version -ne $existingBootstrap.python_version) { throw 'Runtime bootstrap changes require a new installation; current runtime retained' }
    $basePython = Join-Path $env:UV_PYTHON_INSTALL_DIR ('cpython-' + $bootstrap.python_version + '-windows-x86_64-none/python.exe')
    Invoke-Native $uv @('sync','--project',$destination,'--python',$basePython,'--frozen','--no-dev','--no-editable','--no-config')
    $newPython = Join-Path $destination '.venv/Scripts/python.exe'
    Invoke-Native $newPython @('-m','playwright','install','chromium')
    Invoke-Native $newPython @('-m','windows_computer_mcp','check','--config',(Join-Path $root 'shared/config/server.json'),'--json')
    $task = Get-ScheduledTask -TaskName $taskName -ErrorAction SilentlyContinue
    if ($task -and $task.Description -ne $root) { throw 'Task ownership mismatch' }
    if ($task -and $task.State -ne 'Disabled') { Disable-ScheduledTask -TaskName $taskName | Out-Null; $taskWasEnabled = $true }
    $wasRunning = $null -ne (Get-ServerProcess $root)
    if ($wasRunning) { & (Join-Path $oldRelease 'scripts/stop.ps1') -InstallDir $root; $stopped = $true }
    Write-Json (Join-Path $root 'current.json') @{release=$release.version; previous=$old.release}
    $switched = $true
    if ($wasRunning) { & (Join-Path $destination 'scripts/start.ps1') -InstallDir $root -FromMaintenance }
    Write-Output "Activated $($release.version). Previous release retained: $($old.release). Remote connectivity unverified."
} catch {
    $failure = $_
    if ($switched) {
        & (Join-Path $destination 'scripts/stop.ps1') -InstallDir $root
        Write-Json (Join-Path $root 'current.json') $old
    }
    if ($wasRunning -and $stopped) { & (Join-Path $oldRelease 'scripts/start.ps1') -InstallDir $root -FromMaintenance }
    throw $failure
} finally {
    try {
        if ($taskWasEnabled) { Enable-ScheduledTask -TaskName $taskName | Out-Null }
        if (Test-Path -LiteralPath $staging) { Remove-ManagedPath $root $staging }
    } finally { $lock.Dispose() }
}
