param([Parameter(Mandatory=$true)][string]$InstallDir)
. "$PSScriptRoot/common.ps1"
$meta = Read-Installation $InstallDir
Assert-Owner $meta
$process = Get-ServerProcess $meta.root
if ($null -eq $process) { Write-Output 'Server is not running'; return }
Write-Json (Join-Path $meta.root 'shared/stop-request.json') @{pid=$process.Id}
if (-not $process.WaitForExit(30000)) { throw 'Graceful stop timed out; process left intact for diagnosis' }
Remove-Item -LiteralPath (Join-Path $meta.root 'shared/server-process.json') -ErrorAction SilentlyContinue
Write-Output 'Server stopped; managed browser and worker closed.'
