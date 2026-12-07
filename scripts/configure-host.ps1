param([Parameter(Mandatory=$true)][string]$InstallDir)
. "$PSScriptRoot/common.ps1"
Assert-Admin
$meta = Read-Installation $InstallDir
$cfg = Read-Json (Join-Path $meta.root 'shared/config/server.json')
Assert-HostIp $cfg.bind_address
foreach ($ip in $cfg.allowed_client_ips) { Assert-HostIp $ip }
Set-RuntimeEnvironment $meta.root
$release = Get-CurrentRelease $meta.root
Invoke-Native (Join-Path $release '.venv/Scripts/python.exe') @('-m','windows_computer_mcp','check','--config',(Join-Path $meta.root 'shared/config/server.json'),'--json')
$locals = @($cfg.bind_address)
$remotes = @($cfg.allowed_client_ips)
if ($cfg.PSObject.Properties.Name -contains 'additional_bind_addresses') { $locals += @($cfg.additional_bind_addresses) }
if (($cfg.PSObject.Properties.Name -contains 'managed') -and $cfg.managed -and ($cfg.PSObject.Properties.Name -contains 'enrollment_networks')) { $remotes += @($cfg.enrollment_networks) }
if (-not $cfg.allowed_client_ips -or $cfg.port -lt 1 -or $cfg.port -gt 65535) { throw 'Invalid network configuration' }
foreach ($local in $locals) { if (-not (Get-NetIPAddress -AddressFamily IPv4 -IPAddress $local -ErrorAction SilentlyContinue)) { throw 'Selected bind address is not local' } }
# Managed mode checks the live allowlist before dispatching every request/tool.
# Firewall stays scoped to the selected local addresses and port.
if (($cfg.PSObject.Properties.Name -contains 'managed') -and $cfg.managed) { $remotes = @('Any') }
$name = 'WindowsComputerMCP-' + $meta.instance
$old = Get-NetFirewallRule -Name $name -ErrorAction SilentlyContinue
if ($old) {
    if ($old.Description -ne $meta.root) { throw 'Existing firewall rule has different ownership' }
    $old | Remove-NetFirewallRule
}
New-NetFirewallRule -Name $name -DisplayName $name -Description $meta.root -Direction Inbound -Action Allow -Enabled True -Profile Any -Protocol TCP -LocalAddress @($locals | Select-Object -Unique) -LocalPort $cfg.port -RemoteAddress @($remotes | Select-Object -Unique) | Out-Null
Write-Output 'Product allow rule applied. Run doctor.ps1 to inspect effective firewall policy and other allow rules.'
