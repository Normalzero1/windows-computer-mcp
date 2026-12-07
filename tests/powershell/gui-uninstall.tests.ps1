param([string]$TestRoot)
$ErrorActionPreference = 'Stop'
$TestRoot = [IO.Path]::GetFullPath($TestRoot)
New-Item -ItemType Directory -Path $TestRoot -Force | Out-Null
$env:LOCALAPPDATA = Join-Path $TestRoot 'localappdata'
$harness = Join-Path $TestRoot 'scripts'
New-Item -ItemType Directory -Path $harness -Force | Out-Null
foreach ($name in @('common.ps1','stop.ps1','uninstall.ps1','gui-uninstall.ps1')) {
    Copy-Item -LiteralPath (Join-Path $PSScriptRoot ('../../scripts/' + $name)) -Destination $harness
}
# The only substitutes are elevated host resource operations. All file removal,
# ownership/path checks and process detection execute the product scripts.
Add-Content -LiteralPath (Join-Path $harness 'common.ps1') -Value @'
function Assert-Admin {}
function Get-ScheduledTask { return $null }
function Get-NetFirewallRule { return $null }
function Show-UninstallFailure([string]$Message, [string]$LogPath) { Write-Output ('Test captured failure: ' + $Message) }
'@
. (Join-Path $harness 'common.ps1')
$root = Join-Path $TestRoot 'installation'
Initialize-Installation $root '192.168.0.10' @('192.168.0.20') 8765 $true
Set-Content -LiteralPath (Join-Path $root 'gui-install.ini') -Value '[Product]', 'Name=windows-computer-mcp'
$tools = Join-Path $root 'tools/0.3.1'
New-Item -ItemType Directory -Path $tools -Force | Out-Null
$pyd = Join-Path $tools '_greenlet.cp312-win_amd64.pyd'
Set-Content -LiteralPath $pyd -Value 'fixture'
$token = [IO.File]::ReadAllBytes((Join-Path $root 'shared/secret/token.txt'))
$release = Join-Path $root 'releases/0.3.1'
New-Item -ItemType Directory -Path $release -Force | Out-Null
Set-Content -LiteralPath (Join-Path $release 'sentinel') -Value 'preserve until preflight passes'
Write-Json (Join-Path $root 'current.json') @{release='0.3.1'}
$source = Join-Path $TestRoot 'Locker.cs'
Set-Content -LiteralPath $source -Value 'using System; using System.IO; using System.Threading; class Locker { static void Main(string[] a) { using(var f=File.Open(a[0],FileMode.Open,FileAccess.Read,FileShare.Read)) { File.WriteAllText(a[1],"ready"); Thread.Sleep(60000); } } }'
$exe = Join-Path $tools 'WindowsComputerManager.exe'
& "$env:SystemRoot\Microsoft.NET\Framework64\v4.0.30319\csc.exe" /nologo /target:exe "/out:$exe" $source
if ($LASTEXITCODE -ne 0) { throw 'Fixture compilation failed' }
$ready = Join-Path $TestRoot 'ready'
$ready2 = Join-Path $TestRoot 'ready2'
$child = Start-Process -FilePath $exe -ArgumentList ('"' + $pyd + '" "' + $ready + '"') -WindowStyle Hidden -PassThru
$child2 = Start-Process -FilePath $exe -ArgumentList ('"' + $pyd + '" "' + $ready2 + '"') -WindowStyle Hidden -PassThru
try {
    for ($i=0; $i -lt 50 -and (-not (Test-Path -LiteralPath $ready) -or -not (Test-Path -LiteralPath $ready2)); $i++) { Start-Sleep -Milliseconds 100 }
    if (-not (Test-Path -LiteralPath $ready) -or -not (Test-Path -LiteralPath $ready2)) { throw 'Fixtures did not start' }
    # Reproduce the original failure on a genuinely open native-like file.
    $locked = $false
    try { Remove-Item -LiteralPath $pyd -Force } catch { $locked=$true }
    if (-not $locked) { throw 'Expected Windows to deny deletion of the locked file' }
    Stop-GuiTools $root
    if (-not $child.WaitForExit(2000) -or -not $child2.WaitForExit(2000)) { throw 'Owned processes were not stopped' }
    Assert-GuiToolsStopped $root
    if (-not (Test-Path -LiteralPath (Join-Path $release 'sentinel'))) { throw 'Stop unexpectedly removed server files' }
} finally {
    if (-not $child.HasExited) { Stop-Process -Id $child.Id -Force; $child.WaitForExit() }
    if (-not $child2.HasExited) { Stop-Process -Id $child2.Id -Force; $child2.WaitForExit() }
}
# A loader outside tools must also be detected before server files are removed.
$externalTools = Join-Path $TestRoot 'installation-other/tools'
New-Item -ItemType Directory -Path $externalTools -Force | Out-Null
$externalExe = Join-Path $externalTools 'WindowsComputerManager.exe'
Copy-Item -LiteralPath $exe -Destination $externalExe
Remove-Item -LiteralPath $ready
$child = Start-Process -FilePath $externalExe -ArgumentList ('"' + $pyd + '" "' + $ready + '"') -WindowStyle Hidden -PassThru
try {
    for ($i=0; $i -lt 50 -and -not (Test-Path -LiteralPath $ready); $i++) { Start-Sleep -Milliseconds 100 }
    if (-not (Test-Path -LiteralPath $ready)) { throw 'External fixture did not start' }
    $blocked = $false
    try { & (Join-Path $harness 'gui-uninstall.ps1') -InstallDir $root }
    catch { if ($_.Exception.Message -notmatch 'Cannot remove loaded or protected binary') { throw }; $blocked=$true }
    if (-not $blocked -or -not (Test-Path -LiteralPath (Join-Path $release 'sentinel'))) { throw 'External file lock was not detected before removing server' }
    if ($child.HasExited) { throw 'Same-name process from a different installation was terminated' }
    $log = Join-Path $env:LOCALAPPDATA 'WindowsComputerMCP/logs/uninstall.log'
    if (-not (Test-Path -LiteralPath $log) -or (Get-Content -Raw -LiteralPath $log) -notmatch 'Cannot remove loaded or protected binary') { throw 'Underlying error was not logged' }
} finally {
    if (-not $child.HasExited) { Stop-Process -Id $child.Id -Force; $child.WaitForExit() }
}

# Simulate exactly the old failure: server folders/current gone, GUI tools remain.
Remove-ManagedPath $root (Join-Path $root 'releases')
Remove-ManagedPath $root (Join-Path $root 'runtime')
Remove-Item -LiteralPath (Join-Path $root 'current.json')
Remove-Item -LiteralPath $ready
$child = Start-Process -FilePath $exe -ArgumentList ('"' + $pyd + '" "' + $ready + '"') -WindowStyle Hidden -PassThru
try {
    for ($i=0; $i -lt 50 -and -not (Test-Path -LiteralPath $ready); $i++) { Start-Sleep -Milliseconds 100 }
    if (-not (Test-Path -LiteralPath $ready)) { throw 'Retry fixture did not start' }
    & (Join-Path $harness 'gui-uninstall.ps1') -InstallDir $root
    if (-not $child.WaitForExit(2000)) { throw 'GUI uninstall did not stop its manager' }
} finally {
    if (-not $child.HasExited) { Stop-Process -Id $child.Id -Force; $child.WaitForExit() }
}
if (Test-Path -LiteralPath (Join-Path $root 'tools')) { throw 'Tools remain after retry' }
if (-not (Test-Path -LiteralPath (Join-Path $root 'installation.json'))) { throw 'Installation identity was deleted' }
if ([Convert]::ToBase64String([IO.File]::ReadAllBytes((Join-Path $root 'shared/secret/token.txt'))) -cne [Convert]::ToBase64String($token)) { throw 'Token changed' }
# A second cleanup is idempotent while the GUI marker remains for NSIS completion.
& (Join-Path $harness 'gui-uninstall.ps1') -InstallDir $root
Write-Output 'PASS: owned managers terminated; other installation survives; external locks preserve server; partial retry succeeds; data retained'
