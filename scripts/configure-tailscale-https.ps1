param([Parameter(Mandatory=$true)][string]$InstallDir, [switch]$RenewOnly)
. "$PSScriptRoot/common.ps1"
Assert-Admin
$meta = Read-Installation $InstallDir
Assert-Owner $meta
$resultPath = Join-Path $meta.root 'shared/tls-renewal-result.json'
Write-Json $resultPath @{state='running';time=[DateTime]::UtcNow.ToString('o')}
try {
$cfgPath = Join-Path $meta.root 'shared/config/server.json'
$cfg = Read-Json $cfgPath
$exe = Join-Path $env:ProgramFiles 'Tailscale/tailscale.exe'
if (-not (Test-Path -LiteralPath $exe)) { throw 'Install and sign in to Tailscale first.' }
$status = Get-TailscaleStatus $exe
if ($status.BackendState -ne 'Running') { throw 'Sign in to Tailscale before enabling HTTPS.' }
$dns = $status.Self.DNSName.TrimEnd('.').ToLowerInvariant()
if ($dns -notmatch '^[a-z0-9][a-z0-9-]*\.[a-z0-9][a-z0-9-]*\.ts\.net$') { throw 'A full Tailscale MagicDNS hostname is required.' }
$ipv4 = @($status.Self.TailscaleIPs | Where-Object { $_ -match '^100\.' })
if ($ipv4.Count -ne 1) { throw 'Expected one Tailscale IPv4 address.' }
Assert-TailscaleIp $ipv4[0]
if ($RenewOnly -and ((-not ($cfg.PSObject.Properties.Name -contains 'tls_hostname')) -or $cfg.tls_hostname -cne $dns -or $cfg.bind_address -ne $ipv4[0])) {
    throw 'Device identity changed. Run the installer to select the new Tailscale endpoint.'
}
$secret = Assert-ChildPath $meta.root (Join-Path $meta.root 'shared/secret')
Protect-Directory $secret $meta.owner_sid (Get-RuntimeSid $meta)
$stamp = [guid]::NewGuid().ToString('N')
$crt = Join-Path $secret ($stamp + '.crt')
$key = Join-Path $secret ($stamp + '.key')
$pending = Join-Path $secret ($stamp + '.pem')
$pem = Join-Path $secret 'tailscale.pem'
try {
    Write-Output ('Requesting HTTPS certificate for ' + $dns + '. Enable HTTPS certificates in the Tailscale DNS console if requested.')
    Invoke-Native $exe @('cert',('--cert-file='+$crt),('--key-file='+$key),$dns)
    [IO.File]::WriteAllText($pending, ([IO.File]::ReadAllText($crt) + "`n" + [IO.File]::ReadAllText($key)), [Text.Encoding]::ASCII)
    # Check key/certificate match, SAN and expiry before replacing the live PEM.
    $release = Get-CurrentRelease $meta.root
    $python = Join-Path $release '.venv/Scripts/python.exe'
    Invoke-Native $python @('-c','import sys; from types import SimpleNamespace; from windows_computer_mcp.tls import validate_certificate; validate_certificate(SimpleNamespace(tls_pem_file=sys.argv[1],tls_hostname=sys.argv[2]))',$pending,$dns)
    if (Test-Path -LiteralPath $pem) { [IO.File]::Replace($pending,$pem,[NullString]::Value) }
    else { [IO.File]::Move($pending,$pem) }
    if (-not $RenewOnly) {
        $cfg.bind_address = $ipv4[0]
        $cfg | Add-Member -NotePropertyName additional_bind_addresses -NotePropertyValue @() -Force
        $cfg | Add-Member -NotePropertyName managed -NotePropertyValue $true -Force
        $cfg | Add-Member -NotePropertyName tls_hostname -NotePropertyValue $dns -Force
        $cfg | Add-Member -NotePropertyName tls_pem_file -NotePropertyValue $pem -Force
        Write-Json $cfgPath $cfg
    }
    Write-Output ('HTTPS ready: https://' + $dns + ':' + $cfg.port + '/mcp')
    Write-Output 'Certificate renewal is manual. Renew from the server console before the displayed expiry; renewing does not restart MCP.'
    Write-Json $resultPath @{state='ok';time=[DateTime]::UtcNow.ToString('o')}
} finally {
    foreach ($temp in @($crt,$key,$pending)) {
        if (Test-Path -LiteralPath $temp) { Remove-Item -LiteralPath $temp -Force }
    }
}
} catch {
    Write-Json $resultPath @{state='failed';time=[DateTime]::UtcNow.ToString('o');message=$_.Exception.Message}
    throw
}
