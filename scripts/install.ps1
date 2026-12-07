param(
    [Parameter(Mandatory=$true)][string]$InstallDir,
    [Parameter(Mandatory=$true)][string]$BindAddress,
    [Parameter(Mandatory=$true)][string[]]$AllowedClientIp,
    [int]$Port = 8765,
    [switch]$Headless,
    [string]$UvWheelPath,
    [switch]$Managed,
    [string]$ServerName = 'Windows Computer MCP',
    [string[]]$EnrollmentNetwork = @('0.0.0.0/0'),
    [string[]]$AdditionalBindAddress = @(),
    [string]$RuntimeSid = ''
)
. "$PSScriptRoot/common.ps1"
$source = Split-Path -Parent $PSScriptRoot
$root = Resolve-SafeRoot $InstallDir
New-Item -ItemType Directory -Path $root -Force | Out-Null
$lock = [IO.File]::Open((Join-Path $root 'maintenance.lock'), 'OpenOrCreate', 'ReadWrite', 'None')
try {
    Initialize-Installation $root $BindAddress $AllowedClientIp $Port $Headless.IsPresent $RuntimeSid
    if ($Managed) {
        $configPath = Join-Path $root 'shared/config/server.json'
        $cfg = Read-Json $configPath
        $cfg | Add-Member -NotePropertyName managed -NotePropertyValue $true -Force
        $cfg | Add-Member -NotePropertyName server_name -NotePropertyValue $ServerName -Force
        $cfg | Add-Member -NotePropertyName enrollment_networks -NotePropertyValue @($EnrollmentNetwork) -Force
        $cfg | Add-Member -NotePropertyName additional_bind_addresses -NotePropertyValue @($AdditionalBindAddress) -Force
        Write-Json $configPath $cfg
    }
    Set-RuntimeEnvironment $root
    $manifest = Read-Json (Join-Path $source 'deploy/bootstrap-manifest.json')
    $uv = Join-Path $root 'runtime/uv.exe'
    if (-not (Test-Path -LiteralPath $uv)) {
        [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
        $wheel = Join-Path $root 'runtime/uv.whl'
        if ($UvWheelPath) { Copy-Item -LiteralPath $UvWheelPath -Destination $wheel -Force }
        else { Invoke-WebRequest -UseBasicParsing -Uri $manifest.uv_url -OutFile $wheel }
        Assert-Hash $wheel $manifest.uv_sha256
        Add-Type -AssemblyName System.IO.Compression.FileSystem
        $zip = [IO.Compression.ZipFile]::OpenRead($wheel)
        try {
            $entry = $zip.GetEntry(('uv-' + $manifest.uv_version + '.data/scripts/uv.exe'))
            if ($null -eq $entry) { throw 'uv binary missing from verified wheel' }
            [IO.Compression.ZipFileExtensions]::ExtractToFile($entry, $uv, $false)
        } finally { $zip.Dispose() }
        Remove-Item -LiteralPath $wheel
    }
    $uvVersion = & $uv --version
    if ($LASTEXITCODE -ne 0 -or $uvVersion -notmatch ('^uv ' + [regex]::Escape($manifest.uv_version) + '( |$)')) { throw 'Installed uv version mismatch' }
    Invoke-Native $uv @('python','install',$manifest.python_version,'--no-bin','--no-registry','--install-dir',$env:UV_PYTHON_INSTALL_DIR,'--no-config')
    $python = Join-Path $env:UV_PYTHON_INSTALL_DIR ('cpython-' + $manifest.python_version + '-windows-x86_64-none/python.exe')
    Invoke-Native $python @((Join-Path $source 'scripts/package.py'),'verify',$source)
    $release = Read-Json (Join-Path $source 'release.json')
    $destination = Assert-ChildPath $root (Join-Path $root ('releases/' + $release.version))
    if (-not (Test-Path -LiteralPath $destination)) {
        New-Item -ItemType Directory -Path $destination | Out-Null
        foreach ($property in $release.files.PSObject.Properties) {
            $target = Assert-ChildPath $destination (Join-Path $destination $property.Name)
            New-Item -ItemType Directory -Path (Split-Path -Parent $target) -Force | Out-Null
            Copy-Item -LiteralPath (Join-Path $source $property.Name) -Destination $target
        }
        Copy-Item -LiteralPath (Join-Path $source 'release.json') -Destination $destination
    }
    Invoke-Native $python @((Join-Path $source 'scripts/package.py'),'verify',$destination)
    Invoke-Native $uv @('sync','--project',$destination,'--python',$python,'--frozen','--no-dev','--no-editable','--no-config')
    $runtimePython = Join-Path $destination '.venv/Scripts/python.exe'
    Invoke-Native $runtimePython @('-m','playwright','install','chromium')
    Invoke-Native $runtimePython @('-m','windows_computer_mcp','check','--config',(Join-Path $root 'shared/config/server.json'),'--json')
    $currentFile = Join-Path $root 'current.json'
    if (-not (Test-Path -LiteralPath $currentFile)) { Write-Json $currentFile @{release=$release.version} }
    elseif ((Read-Json $currentFile).release -ne $release.version) { throw 'Another version is active; use update.ps1 for switching' }
    $launcher = Join-Path $root 'launch.ps1'
    if (-not (Test-Path -LiteralPath $launcher)) {
        # Static launcher reads the release pointer, so startup survives updates.
        $text = @'
param([switch]$Foreground)
$ErrorActionPreference = 'Stop'
$current = Get-Content -Raw -LiteralPath (Join-Path $PSScriptRoot 'current.json') | ConvertFrom-Json
if ($current.release -notmatch '^\d+\.\d+\.\d+(?:-[A-Za-z0-9.-]+)?$') { throw 'Invalid release pointer' }
& (Join-Path $PSScriptRoot ('releases/' + $current.release + '/scripts/start.ps1')) -InstallDir $PSScriptRoot -Foreground:$Foreground
if ($Foreground) { exit $LASTEXITCODE }
'@
        [IO.File]::WriteAllText($launcher, $text, (New-Object Text.UTF8Encoding($false)))
    }
    Write-Output "Installed $($release.version). Host firewall/startup not configured; server not started. Run doctor.ps1."
} finally { $lock.Dispose() }
