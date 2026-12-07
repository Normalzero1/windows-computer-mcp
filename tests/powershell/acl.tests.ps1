param([Parameter(Mandatory=$true)][string]$TestRoot)
$ErrorActionPreference = 'Stop'
. "$PSScriptRoot/../../scripts/common.ps1"

# Simulate the unavailable account-resolution path on the affected host.
# Real filesystem ACL writes and reads below remain enabled.
function Set-Acl { throw 'Simulated domain trust failure in PowerShell ACL provider' }

Initialize-Installation $TestRoot '100.101.0.11' @('100.101.0.20') 8765 $false
$sid = [Security.Principal.WindowsIdentity]::GetCurrent().User.Value
$expected = @($sid, 'S-1-5-18', 'S-1-5-32-544') | Sort-Object -Unique
$rootAcl = Get-Acl -LiteralPath $TestRoot
if (-not $rootAcl.AreAccessRulesProtected) { throw 'Installation root inherits permissions' }

$tokenPath = Join-Path $TestRoot 'shared/secret/token.txt'
foreach ($acl in @($rootAcl, (Get-Acl -LiteralPath $tokenPath))) {
    $rules = @($acl.GetAccessRules($true, $true, [Security.Principal.SecurityIdentifier]))
    $actual = @($rules | ForEach-Object { $_.IdentityReference.Value } | Sort-Object -Unique)
    if (($actual -join ',') -cne ($expected -join ',')) { throw 'Unexpected token/root principals' }
    foreach ($rule in $rules) {
        if ($rule.AccessControlType -ne 'Allow' -or $rule.FileSystemRights -ne 'FullControl') {
            throw 'Incorrect permissions'
        }
    }
}
$token = [IO.File]::ReadAllText($tokenPath)
if ($token -notmatch '^[A-Za-z0-9_-]{43}$') { throw 'Token was not initialized' }
Initialize-Installation $TestRoot '100.101.0.11' @('100.101.0.20') 8765 $false
if ([IO.File]::ReadAllText($tokenPath) -cne $token) { throw 'Reinstall changed token' }
Write-Output 'PASS: installation without ACL provider; restricted root/token ACLs and token preservation'
