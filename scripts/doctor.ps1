param([Parameter(Mandatory=$true)][string]$InstallDir)
. "$PSScriptRoot/common.ps1"
$meta = Read-Installation $InstallDir
$release = Get-CurrentRelease $meta.root
Set-RuntimeEnvironment $meta.root
Invoke-Native (Join-Path $release '.venv/Scripts/python.exe') @('-m','windows_computer_mcp','check','--config',(Join-Path $meta.root 'shared/config/server.json'),'--json')
$cfg = Read-Json (Join-Path $meta.root 'shared/config/server.json')
$expectedLocals = @($cfg.bind_address)
$expectedRemotes = @($cfg.allowed_client_ips)
if ($cfg.PSObject.Properties.Name -contains 'additional_bind_addresses') { $expectedLocals += @($cfg.additional_bind_addresses) }
if (($cfg.PSObject.Properties.Name -contains 'managed') -and $cfg.managed -and ($cfg.PSObject.Properties.Name -contains 'enrollment_networks')) { $expectedRemotes += @($cfg.enrollment_networks) }
if (($cfg.PSObject.Properties.Name -contains 'managed') -and $cfg.managed) { $expectedRemotes = @('Any') }
$report = [ordered]@{firewall='unverified'; startup='unverified'; remote_connectivity='unverified'; broad_allow_rule_candidates=@(); process_running=($null -ne (Get-ServerProcess $meta.root))}
try {
    $profiles = @(Get-NetFirewallProfile -PolicyStore ActiveStore)
    $name = 'WindowsComputerMCP-' + $meta.instance
    $rule = Get-NetFirewallRule -PolicyStore ActiveStore -Name $name -ErrorAction Stop
    $address = $rule | Get-NetFirewallAddressFilter
    $port = $rule | Get-NetFirewallPortFilter
    $enabled = @($profiles | Where-Object { -not $_.Enabled }).Count -eq 0
    $exact = $rule.Enabled -eq 'True' -and $rule.Action -eq 'Allow' -and $port.LocalPort -eq $cfg.port -and $port.Protocol -eq 'TCP' -and
        (@($address.LocalAddress | Sort-Object -Unique) -join ',') -eq (@($expectedLocals | Sort-Object -Unique) -join ',') -and
        (@($address.RemoteAddress | Sort-Object -Unique) -join ',') -eq (@($expectedRemotes | Sort-Object -Unique) -join ',')
    $report.firewall = if ($enabled -and $exact) { 'product_rule_verified' } else { 'fail' }
    $candidates = @(Get-NetFirewallRule -PolicyStore ActiveStore -Direction Inbound -Enabled True -Action Allow | Where-Object { $_.Name -ne $name } | Get-NetFirewallPortFilter | Where-Object { $_.Protocol -in @('TCP','Any') -and ($_.LocalPort -eq 'Any' -or $_.LocalPort -contains [string]$cfg.port -or ($_.LocalPort -join ',') -match '-') })
    $report.broad_allow_rule_candidates = @($candidates | Select-Object -First 30 -ExpandProperty InstanceID)
    if ($candidates.Count) { $report.firewall = 'review_other_allow_rules' }
} catch { $report.firewall = 'unverified: rule absent or policy query denied' }
try {
    $task = Get-ScheduledTask -TaskName ('WindowsComputerMCP-' + $meta.instance) -ErrorAction Stop
    $report.startup = if ($task.Principal.UserId -eq $meta.owner_sid -and $task.Principal.LogonType -eq 'Interactive') { 'verified' } else { 'review' }
} catch { $report.startup = 'unverified: absent or query denied' }
$report | ConvertTo-Json -Depth 5
