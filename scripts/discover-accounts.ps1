param([Parameter(Mandatory=$true)][string]$OutputPath)
$ErrorActionPreference = 'Stop'
$current = [Security.Principal.WindowsIdentity]::GetCurrent()
$accounts = @(@{sid=$current.User.Value; name=$current.Name + ' (현재 계정)'})
foreach ($user in Get-LocalUser | Where-Object { $_.Enabled -and $_.SID.Value -ne $current.User.Value }) {
    $accounts += @{sid=$user.SID.Value; name=$env:COMPUTERNAME + '\' + $user.Name}
}
$lines = @('[Accounts]', ('Count=' + $accounts.Count))
for ($i=0; $i -lt $accounts.Count; $i++) {
    $lines += ('[Account' + $i + ']'), ('Sid=' + $accounts[$i].sid), ('Label=' + $accounts[$i].name)
}
[IO.File]::WriteAllLines($OutputPath, $lines, [Text.Encoding]::Unicode)
