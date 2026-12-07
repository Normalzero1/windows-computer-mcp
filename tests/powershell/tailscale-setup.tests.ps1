param([string]$TestRoot, [string]$Entry, [string]$Mode)
$ErrorActionPreference = 'Stop'
# Reproduce the Korean Windows PowerShell 5.1 console used by the installer.
# This changes only this test process, never the machine's locale.
[Console]::OutputEncoding = [Text.Encoding]::GetEncoding(949)
$scripts = Join-Path $TestRoot 'payload/scripts'
$tsDir = Join-Path $TestRoot 'Program Files/Tailscale'
New-Item -ItemType Directory -Path $scripts,$tsDir -Force | Out-Null
foreach ($name in @('common.ps1','setup-host.ps1','configure-tailscale-https.ps1')) {
    Copy-Item -LiteralPath (Join-Path $PSScriptRoot ('../../scripts/' + $name)) -Destination $scripts
}
# Native boundary fixture: real process, separate stdout/stderr, real PS 5.1 parser.
Add-Type -OutputType ConsoleApplication -OutputAssembly (Join-Path $tsDir 'tailscale.exe') -TypeDefinition @'
using System;
public class TailscaleFixture {
  public static int Main(string[] args) {
    if (args[0] == "cert") { Console.Error.WriteLine("fixture certificate boundary"); return 19; }
    string mode = Environment.GetEnvironmentVariable("WCM_TS_TEST_MODE");
    if (mode == "failure") { Console.Error.WriteLine("fixture daemon unavailable"); return 7; }
    if (mode == "warning" || mode == "unicode-warning") Console.Error.WriteLine("Warning: client version differs from tailscaled server version");
    if (mode == "invalid") { Console.WriteLine("not-json-private-sentinel"); return 0; }
    string display = mode.StartsWith("unicode") ? "\uc815\uc0c1\uc724" : "Fixture";
    string json = "{\"BackendState\":\"Running\",\"Self\":{\"DNSName\":\"fixture.tailfixture.ts.net.\",\"TailscaleIPs\":[\"100.101.0.11\",\"fd7a:115c:a1e0::1\"]},\"User\":{\"123\":{\"DisplayName\":\"" + display + "\"}},\"ClientVersion\":null}";
    // Go emits UTF-8 bytes regardless of the parent console's code page.
    byte[] bytes = new System.Text.UTF8Encoding(false).GetBytes(json);
    Console.OpenStandardOutput().Write(bytes, 0, bytes.Length);
    return 0;
  }
}
'@
$env:ProgramFiles = Split-Path -Parent $tsDir
$env:WCM_TS_TEST_MODE = $Mode
$env:WCM_TS_TEST_ROOT = Join-Path $TestRoot 'installation'
New-Item -ItemType Directory -Path (Join-Path $env:WCM_TS_TEST_ROOT 'shared/config'),(Join-Path $env:WCM_TS_TEST_ROOT 'shared/secret') -Force | Out-Null
Set-Content -LiteralPath (Join-Path $env:WCM_TS_TEST_ROOT 'shared/config/server.json') -Value '{"bind_address":"100.101.0.11","port":8765,"tls_hostname":"fixture.tailfixture.ts.net"}'
# Replace OS privilege/configuration boundaries only. Execute production router,
# native process invocation and status parsing without mocks.
Add-Content -LiteralPath (Join-Path $scripts 'common.ps1') -Value @'
function Assert-Admin {}
function Assert-Owner($Meta) {}
function Protect-Directory($Path,$Owner,$Runtime) {}
function Read-Installation($Path) { return @{root=$env:WCM_TS_TEST_ROOT;owner_sid='fixture'} }
function Get-RuntimeSid($Meta) { return 'fixture' }
function Get-ItemProperty { return @{Installed=1} }
function Get-NetIPAddress { return @{IPAddress='100.101.0.11'} }
function Test-Path {
    param([string]$LiteralPath, [string]$PathType)
    if ($LiteralPath -like '*System32\mfc140u.dll') { return $true }
    $params = @{LiteralPath=$LiteralPath}
    if ($PathType) { $params.PathType=$PathType }
    Microsoft.PowerShell.Management\Test-Path @params
}
'@
Set-Content -LiteralPath (Join-Path $scripts 'install.ps1') -Value @'
param($InstallDir,$BindAddress,$AdditionalBindAddress,$AllowedClientIp,[switch]$Managed,$ServerName,$EnrollmentNetwork,$RuntimeSid)
if ($BindAddress -ne '100.101.0.11') { throw 'Incorrect binding from status' }
if (@($EnrollmentNetwork).Count -ne 1 -or $EnrollmentNetwork[0] -ne '0.0.0.0/0') { throw 'Fresh installation must allow all IPv4 ranges' }
throw 'fixture install boundary reached'
'@
$settings = Join-Path $TestRoot 'setup.ini'
Set-Content -LiteralPath $settings -Encoding Unicode -Value '[Setup]',('InstallDir='+$env:WCM_TS_TEST_ROOT),'Mode=server','TailscaleHttps=1','ServerName=Fixture','RuntimeSid=fixture'
if ($Mode -like 'unicode*') {
    . (Join-Path $scripts 'common.ps1')
    # Preserve the actual text too: successful parsing alone misses mojibake.
    $state = Get-TailscaleStatus (Join-Path $tsDir 'tailscale.exe')
    $expectedName = [string][char]0xc815 + [char]0xc0c1 + [char]0xc724
    if ($state.User.'123'.DisplayName -cne $expectedName) { throw 'UTF-8 display name was corrupted' }
}
$caught = $null
try {
    if ($Entry -eq 'setup') { & (Join-Path $scripts 'setup-host.ps1') -SettingsFile $settings }
    else { & (Join-Path $scripts 'configure-tailscale-https.ps1') -InstallDir $env:WCM_TS_TEST_ROOT -RenewOnly }
} catch { $caught = $_ }
if ($null -eq $caught) { throw 'Expected fixture boundary or validation error' }
$message = $caught.Exception.Message
if ($Mode -eq 'failure') {
    if ($message -notmatch 'exit 7') { throw $caught }
} elseif ($Mode -eq 'invalid') {
    if ($message -notmatch 'Tailscale.*JSON' -or $message -match 'not-json-private-sentinel') { throw $caught }
} else {
    $expected = if ($Entry -eq 'setup') { 'fixture install boundary reached' } else { 'exit 19' }
    if ($message -notmatch $expected) { throw $caught }
}
Write-Output ('PASS: '+$Entry+' '+$Mode)
