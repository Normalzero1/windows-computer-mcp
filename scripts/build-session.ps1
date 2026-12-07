param([string]$OutputDir = (Join-Path $PSScriptRoot '../native/bin'))
$ErrorActionPreference = 'Stop'
$compiler = Join-Path $env:SystemRoot 'Microsoft.NET/Framework64/v4.0.30319/csc.exe'
if (-not (Test-Path -LiteralPath $compiler)) { throw '.NET Framework 4.x x64 compiler is required' }
New-Item -ItemType Directory -Path $OutputDir -Force | Out-Null
$out = Join-Path (Resolve-Path -LiteralPath $OutputDir).Path 'WindowsComputerSession.exe'
& $compiler /nologo /target:winexe /platform:x64 /optimize+ /codepage:65001 "/out:$out" /reference:System.Windows.Forms.dll /reference:System.Drawing.dll /reference:System.Web.Extensions.dll /reference:Microsoft.CSharp.dll (Join-Path $PSScriptRoot '../native/SessionKeeper.cs')
if ($LASTEXITCODE -ne 0) { throw "Session keeper compilation failed ($LASTEXITCODE)" }
Write-Output $out
