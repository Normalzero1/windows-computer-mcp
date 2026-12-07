param([Parameter(Mandatory=$true)][string]$InstallDir)
. "$PSScriptRoot/common.ps1"
try {
Assert-Admin
$root = Resolve-SafeRoot $InstallDir
$marker = Join-Path $root 'gui-install.ini'
if (-not (Test-Path -LiteralPath $marker) -or (Get-Content -Raw -LiteralPath $marker) -notmatch 'Name=windows-computer-mcp') { throw 'GUI product identity mismatch' }
if (Test-Path -LiteralPath (Join-Path $root 'installation.json')) { Assert-Owner (Read-Installation $root) }
$uninstaller = Assert-ChildPath $root (Join-Path $root 'Uninstall.exe')
if (-not (Test-Path -LiteralPath $uninstaller -PathType Leaf)) { throw 'Original Uninstall.exe is missing; nothing was changed' }
$maintenance = Assert-ChildPath $root (Join-Path $root 'maintenance')
New-Item -ItemType Directory -Path $maintenance -Force | Out-Null
foreach ($name in @('common.ps1','stop.ps1','uninstall.ps1','gui-uninstall.ps1')) {
    $target = Assert-ChildPath $root (Join-Path $maintenance $name)
    Copy-Item -LiteralPath (Join-Path $PSScriptRoot $name) -Destination $target -Force
}
Write-Output 'Uninstaller repaired. No application data was deleted. Run the original uninstaller again.'
} catch {
    Write-UninstallFailure $_
    throw
}
