param([string]$TestRoot)
$ErrorActionPreference = 'Stop'
. "$PSScriptRoot/../../scripts/common.ps1"
$selected = 'S-1-5-21-111111111-222222222-333333333-1101'
function Get-LocalUser {
    [pscustomobject]@{Enabled=$true;SID=(New-Object Security.Principal.SecurityIdentifier($selected));Name='fixture-control'}
}
Initialize-Installation $TestRoot '192.168.0.10' @('192.168.0.20') 8765 $false $selected
$meta = Read-Installation $TestRoot
if ((Get-RuntimeSid $meta) -ne $selected) { throw 'Selected SID was not persisted' }
Assert-Owner $meta
$blocked = $false
try { Assert-RuntimeUser $meta } catch { $blocked=$true }
if (-not $blocked) { throw 'Wrong interactive account could start the server' }
$acl = Get-Acl -LiteralPath (Join-Path $TestRoot 'shared/secret/token.txt')
$sids = @($acl.GetAccessRules($true,$true,[Security.Principal.SecurityIdentifier]) | ForEach-Object { $_.IdentityReference.Value })
if ($selected -notin $sids) { throw 'Selected account cannot access installed files' }
$legacy = [pscustomobject]@{owner_sid=[Security.Principal.WindowsIdentity]::GetCurrent().User.Value}
Assert-RuntimeUser $legacy
Write-Output 'PASS: selected account stored, granted scoped ACL, wrong runtime blocked, legacy owner supported'
