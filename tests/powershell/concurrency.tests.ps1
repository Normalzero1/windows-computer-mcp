param([Parameter(Mandatory=$true)][string]$TestRoot)
$ErrorActionPreference='Stop'
. "$PSScriptRoot/../../scripts/common.ps1"
Initialize-Installation $TestRoot '100.101.0.10' @('100.101.0.20') 8765 $true
Write-Json (Join-Path $TestRoot 'current.json') @{release='0.1.0'}
$lock = [IO.File]::Open((Join-Path $TestRoot 'maintenance.lock'), 'OpenOrCreate', 'ReadWrite', 'None')
try {
    $rejected = $false
    try { & "$PSScriptRoot/../../scripts/start.ps1" -InstallDir $TestRoot }
    catch { if ($_.Exception.Message -like '*maintenance*') { $rejected = $true } else { throw } }
    if (-not $rejected) { throw 'Concurrent start was not rejected before reading the release or launching a process' }
} finally { $lock.Dispose() }
Write-Output 'PASS: concurrent start blocked by maintenance gate'
