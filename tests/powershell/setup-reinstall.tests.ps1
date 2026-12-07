param([string]$TestRoot, [string]$Mode)
$ErrorActionPreference = 'Stop'
$TestRoot = [IO.Path]::GetFullPath($TestRoot)
$scripts = Join-Path $TestRoot 'payload/scripts'
New-Item -ItemType Directory -Path $scripts -Force | Out-Null
foreach ($name in @('common.ps1','setup-host.ps1')) {
    Copy-Item -LiteralPath (Join-Path $PSScriptRoot ('../../scripts/' + $name)) -Destination $scripts
}
# Test the actual setup router, identity/config handling and directory restore.
# Replace elevated host changes and dependency download/build with fixtures.
Add-Content -LiteralPath (Join-Path $scripts 'common.ps1') -Value @'
function Assert-Admin {}
function Get-ItemProperty { return @{Installed=1} }
function Test-Path {
    param([string]$LiteralPath, [string]$PathType)
    if ($LiteralPath -like '*System32\mfc140u.dll') { return $true }
    $argsForTest = @{LiteralPath=$LiteralPath}
    if ($PathType) { $argsForTest.PathType=$PathType }
    Microsoft.PowerShell.Management\Test-Path @argsForTest
}
'@
. (Join-Path $scripts 'common.ps1')
$root = Join-Path $TestRoot 'installation'
Initialize-Installation $root '192.168.0.10' @('192.168.0.20') 9876 $true
$configPath = Join-Path $root 'shared/config/server.json'
$cfg = Read-Json $configPath
$cfg | Add-Member -NotePropertyMembers @{managed=$true;server_name='Retained name';enrollment_networks=@('192.168.0.0/24');additional_bind_addresses=@('100.101.0.11');custom_sentinel='preserve'}
Write-Json $configPath $cfg
$configBefore = [IO.File]::ReadAllBytes($configPath)
$tokenBefore = [IO.File]::ReadAllBytes((Join-Path $root 'shared/secret/token.txt'))
$identityBefore = [IO.File]::ReadAllBytes((Join-Path $root 'installation.json'))
Set-Content -LiteralPath (Join-Path $root 'shared/data/registration-fixture') -Value 'preserve registration'
Remove-ManagedPath $root (Join-Path $root 'runtime')
Remove-ManagedPath $root (Join-Path $root 'releases')
if ($Mode -eq 'same-version') { Write-Json (Join-Path $root 'current.json') @{release='0.4.5'} }
if ($Mode -eq 'upgrade') { Write-Json (Join-Path $root 'current.json') @{release='0.3.1'} }
$env:WCM_SETUP_TEST_MODE=$Mode
Set-Content -LiteralPath (Join-Path $scripts 'install.ps1') -Value @'
param($InstallDir,$BindAddress,$AllowedClientIp,[int]$Port,[switch]$Headless,$RuntimeSid,[switch]$Managed)
. "$PSScriptRoot/common.ps1"
if ($Managed) { throw 'Restoring must not overwrite managed settings' }
Initialize-Installation $InstallDir $BindAddress $AllowedClientIp $Port $Headless.IsPresent $RuntimeSid
Set-Content -LiteralPath (Join-Path $InstallDir 'route') -Value 'install'
Write-Json (Join-Path $InstallDir 'current.json') @{release='0.4.5'}
if ($env:WCM_SETUP_TEST_MODE -eq 'failed-restore') {
    Set-Content -LiteralPath (Join-Path $InstallDir 'shared/config/server.json') -Value '{}'
    throw 'fixture bootstrap failed'
}
'@
Set-Content -LiteralPath (Join-Path $scripts 'update.ps1') -Value @'
param($InstallDir,$PackagePath)
. "$PSScriptRoot/common.ps1"
Set-Content -LiteralPath (Join-Path $InstallDir 'route') -Value 'update'
Write-Json (Join-Path $InstallDir 'current.json') @{release='0.4.5';previous='0.3.1'}
'@
foreach($name in @('stop.ps1','configure-host.ps1','register-startup.ps1')) {
    Set-Content -LiteralPath (Join-Path $scripts $name) -Value 'param($InstallDir)'
}
$settings = Join-Path $TestRoot 'setup.ini'
# Deliberately different GUI values must not overwrite the retained account/config.
Set-Content -LiteralPath $settings -Encoding Unicode -Value '[Setup]', ('InstallDir='+$root), 'Mode=server', 'BindAddresses=192.168.99.99', 'ServerName=Replacement name', 'RuntimeSid=invalid-new-selection'
$failed=$false
try { & (Join-Path $scripts 'setup-host.ps1') -SettingsFile $settings }
catch {
    if ($Mode -ne 'failed-restore' -or $_.Exception.Message -notmatch 'fixture bootstrap failed') { throw }
    $failed=$true
}
$route = (Get-Content -LiteralPath (Join-Path $root 'route') -Raw).Trim()
if (($Mode -eq 'upgrade' -and $route -ne 'update') -or ($Mode -ne 'upgrade' -and $route -ne 'install')) { throw 'Wrong setup route' }
if ($Mode -eq 'failed-restore') {
    if (-not $failed -or (Test-Path -LiteralPath (Join-Path $root 'current.json'))) { throw 'Failed restore left an active release pointer' }
    if ([Convert]::ToBase64String([IO.File]::ReadAllBytes($configPath)) -cne [Convert]::ToBase64String($configBefore)) { throw 'Failed restore did not restore config bytes' }
} else {
    if ((Read-Json (Join-Path $root 'current.json')).release -ne '0.4.5') { throw 'Release pointer missing' }
    $after=Read-Json $configPath
    if ($after.server_name -ne 'Retained name' -or $after.bind_address -ne '192.168.0.10' -or $after.port -ne 9876 -or -not $after.headless -or $after.custom_sentinel -ne 'preserve' -or $after.enrollment_networks[0] -ne '192.168.0.0/24' -or $after.additional_bind_addresses[0] -ne '100.101.0.11') { throw 'Retained settings changed' }
}
if ([Convert]::ToBase64String([IO.File]::ReadAllBytes((Join-Path $root 'shared/secret/token.txt'))) -cne [Convert]::ToBase64String($tokenBefore)) { throw 'Token changed' }
if ([Convert]::ToBase64String([IO.File]::ReadAllBytes((Join-Path $root 'installation.json'))) -cne [Convert]::ToBase64String($identityBefore)) { throw 'Identity changed' }
if ((Get-Content -LiteralPath (Join-Path $root 'shared/data/registration-fixture') -Raw).Trim() -ne 'preserve registration') { throw 'Registration data changed' }
Write-Output ('PASS: setup mode ' + $Mode + '; settings, credentials and identity preserved')
