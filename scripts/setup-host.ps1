param([Parameter(Mandatory=$true)][string]$SettingsFile)
. "$PSScriptRoot/common.ps1"
$options = @{}
foreach ($line in Get-Content -LiteralPath $SettingsFile -Encoding Unicode) {
    if ($line -match '^([A-Za-z]+)=(.*)$') { $options[$Matches[1]] = $Matches[2] }
}
$root = Resolve-SafeRoot $options['InstallDir']
Assert-Admin
if ($options['Mode'] -eq 'server') {
    if ($options.ContainsKey('TailscaleHttps') -and $options['TailscaleHttps'] -eq '1') {
        $ts = Join-Path $env:ProgramFiles 'Tailscale/tailscale.exe'
        if (-not (Test-Path -LiteralPath $ts)) { throw 'Install and sign in to Tailscale first.' }
        $tsState = Get-TailscaleStatus $ts
        if ($tsState.BackendState -ne 'Running') { throw 'Tailscale must be signed in and running.' }
        $tsIp = @($tsState.Self.TailscaleIPs | Where-Object { $_ -match '^100\.' })
        if ($tsIp.Count -ne 1) { throw 'Expected one Tailscale IPv4.' }
        Assert-TailscaleIp $tsIp[0]
        $options['BindAddresses'] = $tsIp[0]
        Write-Output ('Binding MCP to Tailscale IPv4: ' + $tsIp[0] + '; HTTPS hostname: ' + $tsState.Self.DNSName)
    }
    $installedVC = Get-ItemProperty -LiteralPath 'HKLM:\SOFTWARE\Microsoft\VisualStudio\14.0\VC\Runtimes\x64' -ErrorAction SilentlyContinue
    if (-not $installedVC -or $installedVC.Installed -ne 1 -or -not (Test-Path -LiteralPath "$env:SystemRoot\System32\mfc140u.dll")) {
        $vc = Join-Path (Split-Path -Parent $SettingsFile) 'VC_redist.x64.exe'
        [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
        Invoke-WebRequest -UseBasicParsing -Uri 'https://aka.ms/vc14/vc_redist.x64.exe' -OutFile $vc
        $signature = Get-AuthenticodeSignature -LiteralPath $vc
        if ($signature.Status -ne 'Valid' -or $signature.SignerCertificate.Subject -notmatch 'O=Microsoft Corporation') { throw 'VC++ installer signature verification failed' }
        $process = Start-Process -FilePath $vc -ArgumentList '/install /quiet /norestart' -WindowStyle Hidden -Wait -PassThru
        if ($process.ExitCode -notin @(0,1638,3010)) { throw "VC++ installer failed: $($process.ExitCode)" }
        if ($process.ExitCode -eq 3010) { Write-Output 'VC++ runtime requests a Windows restart.' }
    }
    if (Test-Path -LiteralPath (Join-Path $root 'installation.json')) {
        $meta = Read-Installation $root
        Assert-Owner $meta
        $cfgPath = Join-Path $root 'shared/config/server.json'
        $oldConfig = [IO.File]::ReadAllBytes($cfgPath)
        $currentPath = Assert-ChildPath $root (Join-Path $root 'current.json')
        $oldCurrent = $null
        if (Test-Path -LiteralPath $currentPath) {
            $null = Get-CurrentRelease $root
            $oldCurrent = Read-Json $currentPath
        }
        Copy-Item -LiteralPath $cfgPath -Destination ($cfgPath + '.before-0.4.5') -Force
        if ($null -ne $oldCurrent -and [version]$oldCurrent.release -lt [version]'0.2.0' -and -not (Test-Path -LiteralPath ($cfgPath + '.before-0.2.0'))) {
            Copy-Item -LiteralPath $cfgPath -Destination ($cfgPath + '.before-0.2.0')
        }
        $upgradeCompleted = $false
        try {
            & "$PSScriptRoot/stop.ps1" -InstallDir $root
            if ($null -eq $oldCurrent -or $oldCurrent.release -eq '0.4.5') {
                # Uninstall retains identity/config but removes current/runtime.
                # Restore from this payload using retained values, not new UI defaults.
                # Do not pass -Managed: it would replace names/network settings.
                $retained = Read-Json $cfgPath
                $restore = @{
                    InstallDir=$root; BindAddress=$retained.bind_address
                    AllowedClientIp=@($retained.allowed_client_ips); Port=[int]$retained.port
                    Headless=[bool]$retained.headless; RuntimeSid=(Get-RuntimeSid $meta)
                }
                Write-Output 'Restoring application files; retaining server settings, credentials and Windows account.'
                & "$PSScriptRoot/install.ps1" @restore
            } else {
                & "$PSScriptRoot/update.ps1" -InstallDir $root -PackagePath (Join-Path (Split-Path -Parent $PSScriptRoot) 'windows-computer-mcp-0.4.5.zip')
                $upgradeCompleted = $true
            }
            $cfg = Read-Json $cfgPath
            $cfg | Add-Member -NotePropertyName managed -NotePropertyValue $true -Force
            if (-not ($cfg.PSObject.Properties.Name -contains 'server_name')) { $cfg | Add-Member -NotePropertyName server_name -NotePropertyValue $options['ServerName'] }
            Write-Json $cfgPath $cfg
            if ($options.ContainsKey('TailscaleHttps') -and $options['TailscaleHttps'] -eq '1') {
                & "$PSScriptRoot/configure-tailscale-https.ps1" -InstallDir $root
            }
            & "$PSScriptRoot/configure-host.ps1" -InstallDir $root
            & "$PSScriptRoot/register-startup.ps1" -InstallDir $root
        } catch {
            [IO.File]::WriteAllBytes($cfgPath,$oldConfig)
            if (-not $upgradeCompleted) {
                if ($null -ne $oldCurrent) { Write-Json $currentPath $oldCurrent }
                elseif (Test-Path -LiteralPath $currentPath) { Remove-Item -LiteralPath $currentPath }
            }
            # A completed upgrade can run the retained HTTP configuration. Keep
            # its pointer so a certificate/configuration failure can be retried.
            throw
        }
    } else {
        $addresses = @($options['BindAddresses'].Split(',') | ForEach-Object { $_.Trim() } | Where-Object { $_ } | Select-Object -Unique)
        if ($addresses.Count -lt 1 -or $addresses.Count -gt 9) { throw 'Select 1 to 9 local IPv4 addresses' }
        foreach ($address in $addresses) {
            Assert-HostIp $address
            if (-not (Get-NetIPAddress -AddressFamily IPv4 -IPAddress $address -ErrorAction SilentlyContinue)) { throw "Selected address is no longer local: $address" }
        }
        $additional = @($addresses | Select-Object -Skip 1)
        & "$PSScriptRoot/install.ps1" -InstallDir $root -BindAddress $addresses[0] -AdditionalBindAddress $additional -AllowedClientIp @($addresses[0]) -Managed -ServerName $options['ServerName'] -EnrollmentNetwork @('0.0.0.0/0') -RuntimeSid $options['RuntimeSid']
        if ($options.ContainsKey('TailscaleHttps') -and $options['TailscaleHttps'] -eq '1') {
            & "$PSScriptRoot/configure-tailscale-https.ps1" -InstallDir $root
        }
        & "$PSScriptRoot/configure-host.ps1" -InstallDir $root
        & "$PSScriptRoot/register-startup.ps1" -InstallDir $root
    }
} elseif ($options['Mode'] -eq 'client') {
    New-Item -ItemType Directory -Path $root -Force | Out-Null
} else { throw 'Invalid installation mode' }
Write-Output 'Installation stage complete. New servers start OFF; existing servers restore their saved remote control switch.'
