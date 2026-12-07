param([Parameter(Mandatory=$true)][string]$InstallDir, [switch]$Foreground, [switch]$FromMaintenance)
. "$PSScriptRoot/common.ps1"
$meta = Read-Installation $InstallDir
Assert-RuntimeUser $meta
$root = $meta.root
$maintenance = $null
$gate = $null
try {
    if (-not $FromMaintenance) {
        try { $maintenance = [IO.File]::Open((Join-Path $root 'maintenance.lock'), 'OpenOrCreate', 'ReadWrite', 'None') }
        catch { throw 'Installation maintenance is in progress; retry after it completes' }
    }
    $gate = [IO.File]::Open((Join-Path $root 'start.lock'), 'OpenOrCreate', 'ReadWrite', 'None')
    $release = Get-CurrentRelease $root
    $existing = Get-ServerProcess $root
    if ($null -ne $existing) { Write-Output "Already running (PID $($existing.Id))"; return }
    Set-RuntimeEnvironment $root
    $python = Join-Path $release '.venv/Scripts/python.exe'
    $config = Join-Path $root 'shared/config/server.json'
    Invoke-Native $python @('-m','windows_computer_mcp','check','--config',$config,'--json')
    $stopFile = Join-Path $root 'shared/stop-request.json'
    if (Test-Path -LiteralPath $stopFile) { Remove-Item -LiteralPath $stopFile }
    $runtimeFile = Join-Path $root 'shared/server-runtime.json'
    if (Test-Path -LiteralPath $runtimeFile) { Remove-Item -LiteralPath $runtimeFile }
    $process = Start-Process -FilePath $python -ArgumentList ('-m windows_computer_mcp serve --config "' + $config + '"') -WindowStyle Hidden -PassThru -WorkingDirectory $release -RedirectStandardOutput (Join-Path $root 'shared/logs/server.out.log') -RedirectStandardError (Join-Path $root 'shared/logs/server.err.log')
    Write-Json (Join-Path $root 'shared/server-process.json') @{pid=$process.Id; start_ticks=$process.StartTime.ToUniversalTime().Ticks.ToString(); executable=$process.Path}
    $cfg = Read-Json $config
    $ready = $false
    $runtimeProcess = $process
    for ($i=0; $i -lt 60; $i++) {
        Start-Sleep -Milliseconds 250
        $process.Refresh()
        if ($process.HasExited) { throw 'Server exited during startup; inspect shared/logs/server.err.log' }
        if (Test-Path -LiteralPath $runtimeFile) {
            try { $runtime = Read-Json $runtimeFile } catch { continue }
            if ($runtime.parent_pid -ne $process.Id -and $runtime.pid -ne $process.Id) { throw 'Runtime PID is not owned by this launcher' }
            $runtimeProcess = Get-Process -Id $runtime.pid -ErrorAction Stop
            $null = Assert-ManagedExecutable $root $runtimeProcess.Path
            if ($runtimeProcess.StartTime -lt $process.StartTime) { throw 'Runtime process predates launcher' }
            Write-Json (Join-Path $root 'shared/server-process.json') @{pid=$runtimeProcess.Id; start_ticks=$runtimeProcess.StartTime.ToUniversalTime().Ticks.ToString(); executable=$runtimeProcess.Path}
            if ($runtime.ready) { $ready = $true; break }
        }
    }
    if (-not $ready) {
        Write-Json (Join-Path $root 'shared/stop-request.json') @{pid=$runtimeProcess.Id}
        throw 'Listener readiness timed out; stop requested. Inspect logs before retrying.'
    }
    Write-Output "Listener ready (PID $($runtimeProcess.Id)); remote client access remains unverified."
} finally {
    if ($null -ne $gate) { $gate.Dispose() }
    if ($null -ne $maintenance) { $maintenance.Dispose() }
}
if ($Foreground) { $process.WaitForExit(); exit $process.ExitCode }
