Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
$script:Product = 'windows-computer-mcp'

function Invoke-Native([string]$Exe, [string[]]$Arguments) {
    # Preferences are local to this function. Legacy hosts turn native stderr
    # (including download progress) into ErrorRecords; only exit codes decide
    # native success. Stream messages as text without hiding diagnostics.
    $ErrorActionPreference = 'Continue'
    $PSNativeCommandUseErrorActionPreference = $false
    # NativeCommandProcessor updates the global automatic variable. A local
    # variable with this name would shadow the actual process exit code.
    $global:LASTEXITCODE = $null
    & $Exe @Arguments 2>&1 | ForEach-Object {
        if ($_ -is [Management.Automation.ErrorRecord]) { $_.ToString() }
        else { $_ }
    }
    $nativeExitCode = $global:LASTEXITCODE
    if ($null -eq $nativeExitCode) { throw "Native command did not return an exit code: $([IO.Path]::GetFileName($Exe))" }
    if ($nativeExitCode -ne 0) { throw "Native command failed: $([IO.Path]::GetFileName($Exe)) (exit $nativeExitCode)" }
}
function Get-TailscaleStatus([string]$Exe) {
    # Invoke-Native is for human-readable progress and merges stderr. Status is
    # machine-readable: even a successful CLI can emit a version warning there.
    $process = New-Object Diagnostics.Process
    $process.StartInfo.FileName = $Exe
    $process.StartInfo.Arguments = 'status --json'
    $process.StartInfo.UseShellExecute = $false
    $process.StartInfo.CreateNoWindow = $true
    $process.StartInfo.RedirectStandardOutput = $true
    $process.StartInfo.RedirectStandardError = $true
    # Tailscale writes UTF-8. PowerShell 5.1's Korean CP949 decoding can consume
    # a closing JSON quote after a Hangul character, not just garble its value.
    $process.StartInfo.StandardOutputEncoding = New-Object Text.UTF8Encoding($false)
    $process.StartInfo.StandardErrorEncoding = New-Object Text.UTF8Encoding($false)
    try {
        [void]$process.Start()
        # Drain both pipes concurrently so a full stderr pipe cannot block JSON.
        $stdout = $process.StandardOutput.ReadToEndAsync()
        $stderr = $process.StandardError.ReadToEndAsync()
        if (-not $process.WaitForExit(30000)) {
            $process.Kill()
            $process.WaitForExit()
            throw 'Tailscale status timed out after 30 seconds.'
        }
        $output = $stdout.GetAwaiter().GetResult()
        $diagnostic = $stderr.GetAwaiter().GetResult().Trim()
        if ($process.ExitCode -ne 0) {
            throw ('Tailscale status failed (exit ' + $process.ExitCode + '). ' + $diagnostic)
        }
        if ($diagnostic) { Write-Warning $diagnostic }
        try { $state = $output | ConvertFrom-Json -ErrorAction Stop }
        catch {
            # Do not dump the whole tailnet into installer dialogs/logs.
            throw 'Tailscale returned invalid or unsupported status JSON. Run tailscale status --json in an administrator terminal to diagnose.'
        }
        if ($null -eq $state -or -not ($state.PSObject.Properties.Name -contains 'BackendState')) {
            throw 'Tailscale status JSON is missing BackendState.'
        }
        return $state
    } finally { $process.Dispose() }
}
function Read-Json([string]$Path) { Get-Content -Raw -LiteralPath $Path -Encoding UTF8 | ConvertFrom-Json }
function Write-Json([string]$Path, $Value) {
    $temp = $Path + '.' + [guid]::NewGuid().ToString('N') + '.tmp'
    [IO.File]::WriteAllText($temp, ($Value | ConvertTo-Json -Depth 15), (New-Object Text.UTF8Encoding($false)))
    if (Test-Path -LiteralPath $Path) { [IO.File]::Replace($temp, $Path, [NullString]::Value) }
    else { [IO.File]::Move($temp, $Path) }
}
function Assert-NoLinks([string]$Path) {
    $itemPath = [IO.Path]::GetFullPath($Path)
    while ($itemPath) {
        if (Test-Path -LiteralPath $itemPath) {
            if ((Get-Item -Force -LiteralPath $itemPath).Attributes -band [IO.FileAttributes]::ReparsePoint) { throw 'Links/junctions are not allowed in managed paths' }
        }
        $parent = [IO.Directory]::GetParent($itemPath)
        if ($null -eq $parent) { break }
        $itemPath = $parent.FullName
    }
}
function Resolve-SafeRoot([string]$Path) {
    if (-not [IO.Path]::IsPathRooted($Path) -or $Path.StartsWith('\\') -or $Path.Contains('"')) { throw 'Use a local absolute installation path' }
    $full = [IO.Path]::GetFullPath($Path).TrimEnd('\', '/')
    if ($full -notmatch '^[A-Za-z]:\\' -or $full.Length -lt 6) { throw 'Refusing drive root or relative installation path' }
    Assert-NoLinks $full
    return $full
}
function Assert-ChildPath([string]$Root, [string]$Path) {
    $rootFull = (Resolve-SafeRoot $Root).TrimEnd('\')
    $full = [IO.Path]::GetFullPath($Path)
    if (-not $full.StartsWith($rootFull + '\', [StringComparison]::OrdinalIgnoreCase)) { throw 'Path escapes installation root' }
    Assert-NoLinks $full
    return $full
}
function Remove-ManagedPath([string]$Root, [string]$Path) {
    $full = Assert-ChildPath $Root $Path
    if (Test-Path -LiteralPath $full) {
        $links = @(Get-ChildItem -LiteralPath $full -Recurse -Force | Where-Object { $_.Attributes -band [IO.FileAttributes]::ReparsePoint })
        if ($links.Count) { throw 'Refusing recursive deletion containing links/junctions' }
        Remove-Item -LiteralPath $full -Recurse -Force
    }
}
function Stop-GuiTools([string]$Root) {
    $tools = (Assert-ChildPath $Root (Join-Path $Root 'tools')).TrimEnd('\') + '\'
    # Rescan for bootloader children. Pin each process handle before inspecting
    # its executable so a recycled PID cannot cause another process to be killed.
    for ($attempt = 0; $attempt -lt 3; $attempt++) {
        $stopped = 0
        foreach ($process in Get-Process) {
            try {
                try { $null = $process.Handle; $exe = $process.Path } catch { continue }
                if (-not $exe -or -not $exe.StartsWith($tools, [StringComparison]::OrdinalIgnoreCase)) { continue }
                $null = Assert-ChildPath $Root $exe
                if ($process.HasExited) { continue }
                Write-Output ('Stopping installed helper: ' + $process.ProcessName + ' (PID ' + $process.Id + ')')
                try {
                    $process.Kill()
                    if (-not $process.WaitForExit(5000)) { throw 'Process did not exit within 5 seconds' }
                } catch {
                    if (-not $process.HasExited) { throw ('Could not stop installed helper ' + $exe + ': ' + $_.Exception.Message) }
                }
                $stopped++
            } finally { $process.Dispose() }
        }
        if ($stopped -eq 0) { break }
        Start-Sleep -Milliseconds 150
    }
}
function Assert-GuiToolsStopped([string]$Root) {
    $tools = (Assert-ChildPath $Root (Join-Path $Root 'tools')).TrimEnd('\') + '\'
    $running = @()
    foreach ($process in Get-Process) {
        try { $exe = $process.Path } catch { continue }
        if ($exe -and $exe.StartsWith($tools, [StringComparison]::OrdinalIgnoreCase)) {
            $running += ($process.ProcessName + ' (PID ' + $process.Id + ')')
        }
    }
    if ($running.Count) {
        throw ('Installed helpers are still running or restarting after automatic shutdown. Stop the application reconnecting to this installation and retry: ' + ($running -join ', '))
    }
    # A binary can also be loaded by an executable outside our tools directory.
    # Ask Windows for DELETE access without marking or deleting the file. Do
    # this before removing the server so a sharing/ACL failure is non-destructive.
    if (-not ('WcmDeleteProbe' -as [type])) {
        Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
using Microsoft.Win32.SafeHandles;
public static class WcmDeleteProbe {
 [DllImport("kernel32.dll", CharSet=CharSet.Unicode, SetLastError=true)]
 static extern SafeFileHandle CreateFile(string path, uint access, uint share, IntPtr security, uint creation, uint flags, IntPtr template);
 public static int Check(string path) {
  using (var handle = CreateFile(path, 0x10000, 7, IntPtr.Zero, 3, 0x80, IntPtr.Zero)) {
   return handle.IsInvalid ? Marshal.GetLastWin32Error() : 0;
  }
 }
}
'@
    }
    if (Test-Path -LiteralPath $tools) {
        foreach ($file in Get-ChildItem -LiteralPath $tools -Recurse -File) {
            if ($file.Extension -notin @('.exe','.dll','.pyd')) { continue }
            $errorCode = [WcmDeleteProbe]::Check($file.FullName)
            if ($errorCode -ne 0) {
                throw ('Cannot remove loaded or protected binary (Windows error ' + $errorCode + '): ' + $file.FullName + '. Close its application and retry; server files have not been removed.')
            }
        }
    }
}
function Show-UninstallFailure([string]$Message, [string]$LogPath) {
    Add-Type -AssemblyName System.Windows.Forms
    [System.Windows.Forms.MessageBox]::Show(($Message + [Environment]::NewLine + [Environment]::NewLine + 'Log: ' + $LogPath), 'Windows Computer MCP - uninstall details', 'OK', 'Error') | Out-Null
}
function Write-UninstallFailure($Failure) {
    $base = [Environment]::GetFolderPath('LocalApplicationData')
    if ($env:LOCALAPPDATA) { $base = $env:LOCALAPPDATA }
    $log = Join-Path $base 'WindowsComputerMCP/logs/uninstall.log'
    try {
        New-Item -ItemType Directory -Path (Split-Path -Parent $log) -Force | Out-Null
        $entry = @(
            ('[' + [DateTime]::Now.ToString('s') + ']'),
            ('Account SID: ' + [Security.Principal.WindowsIdentity]::GetCurrent().User.Value),
            $Failure.Exception.Message, $Failure.InvocationInfo.PositionMessage, $Failure.ScriptStackTrace
        ) -join [Environment]::NewLine
        [IO.File]::AppendAllText($log, $entry + [Environment]::NewLine, (New-Object Text.UTF8Encoding($false)))
    } catch { $log = '(log could not be written)' }
    Write-Host ('Removal failed: ' + $Failure.Exception.Message)
    Write-Host ('Diagnostic log: ' + $log)
    try { Show-UninstallFailure $Failure.Exception.Message $log } catch {}
}
function Remove-InstalledPythonAlias([string]$Root) {
    # A failed previous removal may already have deleted release metadata.
    # Derive only the recognized managed alias version, never an arbitrary target.
    $parent = Assert-ChildPath $Root (Join-Path $Root 'runtime/python')
    $alias = Join-Path $parent 'cpython-3.12-windows-x86_64-none'
    if (-not (Test-Path -LiteralPath $alias)) { return }
    $item = Get-Item -Force -LiteralPath $alias
    if ($item.LinkType -ne 'Junction' -or @($item.Target).Count -ne 1) { throw 'Unexpected managed Python alias' }
    $target = [IO.Path]::GetFullPath($item.Target[0])
    $leaf = [IO.Path]::GetFileName($target)
    if ($leaf -notmatch '^cpython-(3\.12\.\d+)-windows-x86_64-none$' -or [IO.Path]::GetDirectoryName($target) -ine $parent) {
        throw 'Unexpected managed Python alias target'
    }
    Remove-OwnedPythonAlias $Root $Matches[1]
}
function Assert-TailscaleIp([string]$Address) {
    $ip = $null
    if ($Address -notmatch '^\d+\.\d+\.\d+\.\d+$' -or -not [Net.IPAddress]::TryParse($Address, [ref]$ip)) { throw 'Expected one Tailscale IPv4 address' }
    $bytes = $ip.GetAddressBytes()
    if ($bytes.Length -ne 4 -or $bytes[0] -ne 100 -or $bytes[1] -lt 64 -or $bytes[1] -gt 127 -or $ip.ToString() -cne $Address) { throw 'Expected one canonical Tailscale IPv4 address' }
}
function Assert-HostIp([string]$Address) {
    $ip = $null
    if ($Address -notmatch '^\d+\.\d+\.\d+\.\d+$' -or -not [Net.IPAddress]::TryParse($Address, [ref]$ip)) { throw 'Expected one IPv4 address' }
    $bytes = $ip.GetAddressBytes()
    if ($bytes.Length -ne 4 -or $bytes[0] -eq 0 -or $bytes[0] -eq 127 -or $bytes[0] -ge 224 -or $ip.ToString() -cne $Address) { throw 'Expected one canonical non-loopback unicast IPv4 address' }
}
function Assert-Hash([string]$Path, [string]$Expected) {
    if ($Expected -notmatch '^[a-fA-F0-9]{64}$' -or (Get-FileHash -LiteralPath $Path -Algorithm SHA256).Hash -ine $Expected) { throw 'Download/package SHA256 mismatch' }
}
function Protect-Directory([string]$Path, [string]$OwnerSid, [string]$RuntimeSid = '') {
    $acl = New-Object Security.AccessControl.DirectorySecurity
    $acl.SetAccessRuleProtection($true, $false)
    foreach ($sid in @($OwnerSid, $RuntimeSid, 'S-1-5-18', 'S-1-5-32-544') | Where-Object { $_ } | Select-Object -Unique) {
        $identity = New-Object Security.Principal.SecurityIdentifier($sid)
        $rule = New-Object Security.AccessControl.FileSystemAccessRule($identity, 'FullControl', 'ContainerInherit,ObjectInherit', 'None', 'Allow')
        $acl.AddAccessRule($rule)
    }
    # Persist the SID-based DACL directly. The PowerShell ACL provider can
    # resolve account names and fail when a domain trust is unavailable.
    $directory = New-Object IO.DirectoryInfo($Path)
    if ($PSVersionTable.PSEdition -eq 'Core') {
        [IO.FileSystemAclExtensions]::SetAccessControl($directory, $acl)
    } else {
        $directory.SetAccessControl($acl)
    }
}
function Read-Installation([string]$InstallDir) {
    $root = Resolve-SafeRoot $InstallDir
    $meta = Read-Json (Join-Path $root 'installation.json')
    if ($meta.product -cne $script:Product -or $meta.root -ine $root -or $meta.instance -notmatch '^[a-f0-9]{32}$') { throw 'Installation identity mismatch' }
    return $meta
}
function Assert-Owner($Meta) {
    $sid = [Security.Principal.WindowsIdentity]::GetCurrent().User.Value
    if ($Meta.owner_sid -ne $sid -and (Get-RuntimeSid $Meta) -ne $sid) { throw 'Run as the installation owner or selected Windows control account' }
}
function Get-RuntimeSid($Meta) {
    if ($Meta.PSObject.Properties.Name -contains 'runtime_sid') { return $Meta.runtime_sid }
    return $Meta.owner_sid
}
function Assert-RuntimeUser($Meta) {
    if ((Get-RuntimeSid $Meta) -ne [Security.Principal.WindowsIdentity]::GetCurrent().User.Value) {
        throw 'Sign in to the Windows control account selected during installation. The server must run in that interactive session.'
    }
}
function Resolve-RuntimeAccount([string]$Sid) {
    $current = [Security.Principal.WindowsIdentity]::GetCurrent()
    if (-not $Sid -or $Sid -eq $current.User.Value) { return @{sid=$current.User.Value; name=$current.Name} }
    $user = @(Get-LocalUser | Where-Object { $_.Enabled -and $_.SID.Value -eq $Sid })
    if ($user.Count -ne 1) { throw 'Select an enabled local Windows account or the current installation account' }
    return @{sid=$user[0].SID.Value; name=($env:COMPUTERNAME + '\' + $user[0].Name)}
}
function Initialize-Installation([string]$InstallDir, [string]$BindAddress, [string[]]$AllowedClientIp, [int]$Port, [bool]$Headless, [string]$RuntimeSid = '') {
    $root = Resolve-SafeRoot $InstallDir
    Assert-HostIp $BindAddress
    if (-not $AllowedClientIp -or $Port -lt 1 -or $Port -gt 65535) { throw 'Invalid client list or port' }
    foreach ($ip in $AllowedClientIp) { Assert-HostIp $ip }
    $sid = [Security.Principal.WindowsIdentity]::GetCurrent().User.Value
    $runtimeAccount = Resolve-RuntimeAccount $RuntimeSid
    if (Test-Path -LiteralPath (Join-Path $root 'installation.json')) {
        $meta = Read-Installation $root
        Assert-Owner $meta
        $cfg = Read-Json (Join-Path $root 'shared/config/server.json')
        if ($cfg.bind_address -ne $BindAddress -or $cfg.port -ne $Port -or $cfg.headless -ne $Headless -or
            (@($cfg.allowed_client_ips | Sort-Object -Unique) -join ',') -ne (@($AllowedClientIp | Sort-Object -Unique) -join ',')) { throw 'Existing configuration differs; edit it explicitly and rerun doctor/configure-host' }
        foreach ($part in @('releases', 'runtime', 'shared/config', 'shared/secret', 'shared/data', 'shared/logs')) {
            $directory = Assert-ChildPath $root (Join-Path $root $part)
            New-Item -ItemType Directory -Path $directory -Force | Out-Null
        }
        return
    }
    if ((Test-Path -LiteralPath $root) -and @(Get-ChildItem -Force -LiteralPath $root | Where-Object { $_.Name -ne 'maintenance.lock' }).Count) { throw 'New installation directory must be empty' }
    New-Item -ItemType Directory -Path $root -Force | Out-Null
    Protect-Directory $root $sid $runtimeAccount.sid
    foreach ($part in @('releases', 'runtime', 'shared/config', 'shared/secret', 'shared/data', 'shared/logs')) {
        New-Item -ItemType Directory -Path (Join-Path $root $part) -Force | Out-Null
    }
    $bytes = New-Object byte[] 32
    $rng = [Security.Cryptography.RandomNumberGenerator]::Create()
    try { $rng.GetBytes($bytes) } finally { $rng.Dispose() }
    $token = [Convert]::ToBase64String($bytes).TrimEnd('=').Replace('+','-').Replace('/','_')
    [IO.File]::WriteAllText((Join-Path $root 'shared/secret/token.txt'), $token, (New-Object Text.UTF8Encoding($false)))
    $cfg = @{bind_address=$BindAddress; allowed_client_ips=@($AllowedClientIp | Select-Object -Unique); port=$Port;
        headless=$Headless; token_file=(Join-Path $root 'shared/secret/token.txt'); data_dir=(Join-Path $root 'shared/data'); allowed_apps=@{}}
    Write-Json (Join-Path $root 'shared/config/server.json') $cfg
    Write-Json (Join-Path $root 'installation.json') @{product=$script:Product; root=$root; owner_sid=$sid; runtime_sid=$runtimeAccount.sid; runtime_account=$runtimeAccount.name; instance=[guid]::NewGuid().ToString('N')}
}
function Get-CurrentRelease([string]$InstallDir) {
    $meta = Read-Installation $InstallDir
    $current = Read-Json (Join-Path $meta.root 'current.json')
    if ($current.release -notmatch '^\d+\.\d+\.\d+(?:-[A-Za-z0-9.-]+)?$') { throw 'Invalid release pointer' }
    return Assert-ChildPath $meta.root (Join-Path $meta.root ('releases/' + $current.release))
}
function Set-RuntimeEnvironment([string]$InstallDir) {
    $env:PLAYWRIGHT_BROWSERS_PATH = Join-Path $InstallDir 'runtime/browsers'
    $env:UV_CACHE_DIR = Join-Path $InstallDir 'runtime/cache'
    $env:UV_PYTHON_INSTALL_DIR = Join-Path $InstallDir 'runtime/python'
    $env:PYTHONUTF8 = '1'
}
function Get-ServerProcess([string]$InstallDir) {
    $pidFile = Join-Path $InstallDir 'shared/server-process.json'
    if (-not (Test-Path -LiteralPath $pidFile)) { return $null }
    $record = Read-Json $pidFile
    $process = Get-Process -Id $record.pid -ErrorAction SilentlyContinue
    if ($null -eq $process) { return $null }
    if ($process.StartTime.ToUniversalTime().Ticks.ToString() -ne $record.start_ticks -or $process.Path -ine $record.executable) { throw 'PID belongs to another process; refusing to act' }
    $null = Assert-ManagedExecutable $InstallDir $record.executable
    return $process
}
function Assert-Admin {
    $principal = New-Object Security.Principal.WindowsPrincipal([Security.Principal.WindowsIdentity]::GetCurrent())
    if (-not $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) { throw 'This host configuration step requires an elevated PowerShell window' }
}
function Get-OwnedPythonAlias([string]$Root, [string]$Version) {
    if ($Version -notmatch '^3\.12\.\d+$') { throw 'Invalid managed Python version' }
    $parent = Assert-ChildPath $Root (Join-Path $Root 'runtime/python')
    $alias = Join-Path $parent 'cpython-3.12-windows-x86_64-none'
    if (-not (Test-Path -LiteralPath $alias)) { return $null }
    $item = Get-Item -Force -LiteralPath $alias
    $target = Join-Path $parent ('cpython-' + $Version + '-windows-x86_64-none')
    if ($item.LinkType -ne 'Junction' -or @($item.Target).Count -ne 1 -or [IO.Path]::GetFullPath($item.Target[0]) -ine $target) { throw 'Unexpected managed Python alias target' }
    Assert-NoLinks $target
    return $alias
}
function Remove-OwnedPythonAlias([string]$Root, [string]$Version) {
    $alias = Get-OwnedPythonAlias $Root $Version
    if ($alias) { [IO.Directory]::Delete($alias) }
}
function Assert-ManagedExecutable([string]$Root, [string]$Path) {
    $full = [IO.Path]::GetFullPath($Path)
    $aliasExe = Join-Path $Root 'runtime/python/cpython-3.12-windows-x86_64-none/python.exe'
    if ($full -ieq $aliasExe) {
        $release = Get-CurrentRelease $Root
        $bootstrap = Read-Json (Join-Path $release 'deploy/bootstrap-manifest.json')
        $null = Get-OwnedPythonAlias $Root $bootstrap.python_version
        return $full
    }
    return Assert-ChildPath $Root $full
}
