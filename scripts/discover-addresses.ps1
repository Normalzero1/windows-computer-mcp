param([Parameter(Mandatory=$true)][string]$OutputPath)
$ErrorActionPreference = 'Stop'
$addresses = @(
    foreach ($adapter in [Net.NetworkInformation.NetworkInterface]::GetAllNetworkInterfaces()) {
        if ($adapter.OperationalStatus -ne [Net.NetworkInformation.OperationalStatus]::Up) { continue }
        foreach ($entry in $adapter.GetIPProperties().UnicastAddresses) {
            $ip = $entry.Address
            if ($ip.AddressFamily -ne [Net.Sockets.AddressFamily]::InterNetwork) { continue }
            $bytes = $ip.GetAddressBytes()
            if ($bytes[0] -eq 0 -or $bytes[0] -eq 127 -or $bytes[0] -ge 224 -or ($bytes[0] -eq 169 -and $bytes[1] -eq 254)) { continue }
            [pscustomobject]@{ Address = $ip.ToString(); Label = ($adapter.Name -replace '[\r\n\x00-\x1f]', ' ') }
        }
    }
) | Sort-Object Address -Unique
$addresses = @($addresses)
$lines = @('[Network]', ('Count=' + $addresses.Count))
for ($index = 0; $index -lt $addresses.Count; $index++) {
    $lines += @(('[IP' + $index + ']'), ('Address=' + $addresses[$index].Address), ('Label=' + $addresses[$index].Address + ' - ' + $addresses[$index].Label), 'Selected=0')
}
[IO.File]::WriteAllLines([IO.Path]::GetFullPath($OutputPath), $lines, [Text.Encoding]::Unicode)
