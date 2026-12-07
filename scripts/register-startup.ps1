param([Parameter(Mandatory=$true)][string]$InstallDir)
. "$PSScriptRoot/common.ps1"
Assert-Admin
$meta = Read-Installation $InstallDir
Assert-Owner $meta
$name = 'WindowsComputerMCP-' + $meta.instance
$old = Get-ScheduledTask -TaskName $name -ErrorAction SilentlyContinue
if ($old -and $old.Description -ne $meta.root) { throw 'Existing scheduled task has different ownership' }
$launcher = Join-Path $meta.root 'launch.ps1'
$action = New-ScheduledTaskAction -Execute "$env:SystemRoot/System32/WindowsPowerShell/v1.0/powershell.exe" -Argument ('-NoProfile -NonInteractive -WindowStyle Hidden -ExecutionPolicy Bypass -File "' + $launcher + '" -Foreground') -WorkingDirectory $meta.root
$runtimeSid = Get-RuntimeSid $meta
$trigger = New-ScheduledTaskTrigger -AtLogOn -User $runtimeSid
$principal = New-ScheduledTaskPrincipal -UserId $runtimeSid -LogonType Interactive -RunLevel Limited
$settings = New-ScheduledTaskSettingsSet -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1) -ExecutionTimeLimit ([TimeSpan]::Zero) -MultipleInstances IgnoreNew -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
Register-ScheduledTask -TaskName $name -Action $action -Trigger $trigger -Principal $principal -Settings $settings -Description $meta.root -Force | Out-Null
Write-Output 'Interactive logon task registered (limited privilege); applies on the next logon.'
