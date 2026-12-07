param([string]$TestRoot = (Join-Path $env:TEMP ('mcp-tests-' + [guid]::NewGuid())))
$ErrorActionPreference = 'Stop'
. "$PSScriptRoot/../../scripts/common.ps1"
function Assert-Throws([scriptblock]$Action) {
    $didThrow = $false
    try { & $Action } catch { $didThrow = $true }
    if (-not $didThrow) { throw 'Expected rejection' }
}
$TestRoot = [IO.Path]::GetFullPath($TestRoot)
New-Item -ItemType Directory -Path $TestRoot -Force | Out-Null
Assert-Throws { Assert-TailscaleIp '0.0.0.0' }
Assert-Throws { Assert-TailscaleIp '127.0.0.1' }
Assert-Throws { Assert-TailscaleIp '100.101.0.20/24' }
Assert-TailscaleIp '100.101.0.20'
Assert-Throws { Resolve-SafeRoot 'C:\' }
Assert-Throws { Assert-ChildPath $TestRoot (Join-Path $TestRoot '../outside') }
$one = Join-Path $TestRoot 'server one'
$two = Join-Path $TestRoot 'server two'
Initialize-Installation $one '100.101.0.10' @('100.101.0.20') 8765 $true
$token = Get-Content -Raw -LiteralPath "$one/shared/secret/token.txt"
Initialize-Installation $one '100.101.0.10' @('100.101.0.20') 8765 $true
if ((Get-Content -Raw -LiteralPath "$one/shared/secret/token.txt") -cne $token) { throw 'Reinstall rotated token' }
Initialize-Installation $two '100.122.24.47' @('100.101.0.20') 8766 $true
if ((Get-Content -Raw -LiteralPath "$two/shared/secret/token.txt") -ceq $token) { throw 'Duplicate token' }
Remove-ManagedPath $one (Join-Path $one 'releases')
Remove-ManagedPath $one (Join-Path $one 'runtime')
Initialize-Installation $one '100.101.0.10' @('100.101.0.20') 8765 $true
if (-not (Test-Path -LiteralPath (Join-Path $one 'runtime')) -or -not (Test-Path -LiteralPath (Join-Path $one 'releases'))) { throw 'Reinstall did not recreate removed program directories' }
if ((Get-Content -Raw -LiteralPath "$one/shared/secret/token.txt") -cne $token) { throw 'Reinstall rotated token' }
Assert-Throws { Initialize-Installation $one '100.122.24.48' @('100.101.0.20') 8765 $true }
$file = Join-Path $TestRoot 'download'
Set-Content -LiteralPath $file -Value 'payload'
Assert-Throws { Assert-Hash $file ('0' * 64) }
Assert-Hash $file (Get-FileHash -LiteralPath $file -Algorithm SHA256).Hash
$json = Join-Path $TestRoot 'atomic.json'
Write-Json $json @{value='first'}
Write-Json $json @{value='second'}
if ((Read-Json $json).value -ne 'second') { throw 'Atomic JSON replacement failed' }
$pythonRoot = Join-Path $one 'runtime/python'
$actual = Join-Path $pythonRoot 'cpython-3.12.14-windows-x86_64-none'
New-Item -ItemType Directory -Path $actual -Force | Out-Null
$alias = Join-Path $pythonRoot 'cpython-3.12-windows-x86_64-none'
New-Item -ItemType Junction -Path $alias -Target $actual | Out-Null
Remove-OwnedPythonAlias $one '3.12.14'
if (Test-Path -LiteralPath $alias) { throw 'Owned alias was not removed' }
if (-not (Test-Path -LiteralPath $actual)) { throw 'Alias target was removed' }
New-Item -ItemType Junction -Path $alias -Target $two | Out-Null
Assert-Throws { Remove-OwnedPythonAlias $one '3.12.14' }
Write-Output 'PASS: IP/path validation, distinct tokens, reinstall preservation, changed config rejection, hash rejection'
