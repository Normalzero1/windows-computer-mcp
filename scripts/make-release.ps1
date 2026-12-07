param([Parameter(Mandatory=$true)][string]$OutputPath, [string]$PythonExe='python')
. "$PSScriptRoot/common.ps1"
Invoke-Native $PythonExe @((Join-Path $PSScriptRoot 'package.py'),'build',(Split-Path -Parent $PSScriptRoot),[IO.Path]::GetFullPath($OutputPath))
