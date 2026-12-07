param([Parameter(Mandatory=$true)][string]$PythonExe,
      [Parameter(Mandatory=$true)][string]$Fixture,
      [Parameter(Mandatory=$true)][ValidateSet('success','failure','missing')][string]$Mode)
. "$PSScriptRoot/../../scripts/common.ps1"
$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $true
if ($Mode -eq 'success') {
    # Redirection reproduces legacy PowerShell's stderr-to-ErrorRecord host path.
    $output = @(Invoke-Native $PythonExe @($Fixture, '0') 2>&1)
    $text = $output | Out-String
    if ($text -notmatch 'Downloading progress' -or $text -notmatch 'Completed successfully') {
        throw 'Native progress/output lost or process interrupted'
    }
} else {
    $caught = $null
    try {
        if ($Mode -eq 'failure') { Invoke-Native $PythonExe @($Fixture, '7') 2>&1 | Out-Null }
        else { $LASTEXITCODE = 0; Invoke-Native ($Fixture + '.missing.exe') @() 2>&1 | Out-Null }
    } catch { $caught = $_ }
    if ($null -eq $caught) { throw 'Native failure was ignored' }
    if ($Mode -eq 'failure' -and $caught.ToString() -notmatch 'exit 7') {
        throw "Expected exit-code failure, got: $caught"
    }
}
if ($ErrorActionPreference -ne 'Stop' -or -not $PSNativeCommandUseErrorActionPreference) {
    throw 'Caller error preferences were changed'
}
Write-Output "PASS: $Mode"
