param([Parameter(Mandatory=$true)][string]$InstallDir)
. "$PSScriptRoot/common.ps1"
try {
$root = Resolve-SafeRoot $InstallDir
if (-not (Test-Path -LiteralPath (Join-Path $root 'gui-install.ini'))) { throw 'GUI installation marker missing' }
if ((Get-Content -Raw -LiteralPath (Join-Path $root 'gui-install.ini')) -notmatch 'Name=windows-computer-mcp') { throw 'GUI product identity mismatch' }
Assert-Admin
if (Test-Path -LiteralPath (Join-Path $root 'installation.json')) { Assert-Owner (Read-Installation $root) }
Stop-GuiTools $root
Assert-GuiToolsStopped $root
if (Test-Path -LiteralPath (Join-Path $root 'installation.json')) {
    # Maintenance scripts survive removal of releases/current.json, so retries
    # work even after the old uninstaller deleted the server before failing.
    & (Join-Path $PSScriptRoot 'uninstall.ps1') -InstallDir $root
}
try { Remove-ManagedPath $root (Join-Path $root 'tools') }
catch {
    throw ('Could not remove GUI tools. A file may still be loaded or its ACL may deny deletion. Close this installation''s Agent/MCP/FHD helpers and retry; retained settings are untouched. Detail: ' + $_.Exception.Message)
}
$startup = [Environment]::GetFolderPath('Startup')
if (Test-Path -LiteralPath $startup) {
    $wsh = New-Object -ComObject WScript.Shell
    foreach ($link in Get-ChildItem -LiteralPath $startup -Filter 'WindowsComputerSession-*.lnk' -File) {
        if ($link.Name -notmatch '^WindowsComputerSession-[a-f0-9]{32}\.lnk$') { continue }
        $target = $wsh.CreateShortcut($link.FullName).TargetPath
        $toolsPrefix = [IO.Path]::GetFullPath((Join-Path $root 'tools')) + '\'
        if ($target -and [IO.Path]::GetFullPath($target).StartsWith($toolsPrefix,[StringComparison]::OrdinalIgnoreCase)) {
            Remove-Item -LiteralPath $link.FullName
        }
    }
}
Remove-ManagedPath $root (Join-Path $root 'maintenance')
Write-Output 'Application removed. Server data and client registrations are retained.'
} catch {
    Write-UninstallFailure $_
    throw
}
