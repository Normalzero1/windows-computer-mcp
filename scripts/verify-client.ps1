param([Parameter(Mandatory=$true)][string]$ServerUrl, [Parameter(Mandatory=$true)][string]$TokenFile)
$ErrorActionPreference='Stop'
$uri = [uri]$ServerUrl
if ($uri.Scheme -notin @('http','https') -or $uri.AbsolutePath -ne '/mcp' -or $uri.UserInfo) { throw 'Expected an HTTP(S) /mcp endpoint without URL credentials' }
$token = (Get-Content -Raw -LiteralPath $TokenFile -Encoding UTF8).Trim()
if ($token -notmatch '^[A-Za-z0-9_-]{43,256}$') { throw 'Invalid token file' }
$headers = @{Authorization=('Bearer ' + $token); Accept='application/json, text/event-stream'}
function Send-Rpc($Body) {
    $payload = [Text.Encoding]::UTF8.GetBytes(($Body | ConvertTo-Json -Depth 8 -Compress))
    try { $response = Invoke-WebRequest -UseBasicParsing -Uri $ServerUrl -Method Post -Headers $headers -ContentType 'application/json' -Body $payload -TimeoutSec 40 -MaximumRedirection 0 }
    catch { throw 'HTTP request failed: verify Tailscale reachability, allowed client IP, token, and server logs. Credentials were not printed.' }
    if ($response.Content) {
        $message = $response.Content | ConvertFrom-Json
        if ($message.PSObject.Properties.Name -contains 'error') { throw ('MCP error: ' + $message.error.code) }
        return $message
    }
}
$initialized = Send-Rpc @{jsonrpc='2.0';id=1;method='initialize';params=@{protocolVersion='2025-03-26';capabilities=@{};clientInfo=@{name='windows-computer-mcp-verifier';version='0.1.0'}}}
if (-not $initialized.result.protocolVersion) { throw 'Invalid initialization response' }
$headers['MCP-Protocol-Version']=$initialized.result.protocolVersion
$null = Send-Rpc @{jsonrpc='2.0';method='notifications/initialized'}
$list = Send-Rpc @{jsonrpc='2.0';id=2;method='tools/list';params=@{}}
if (-not ($list.result.tools.name -contains 'server_status')) { throw 'Expected server_status tool missing' }
$status = Send-Rpc @{jsonrpc='2.0';id=3;method='tools/call';params=@{name='server_status';arguments=@{}}}
if ($status.result.isError) { throw ('Status tool failed: ' + $status.result.content[0].text) }
Write-Output 'PASS: HTTP authentication, MCP initialization, tool listing and server_status'
$status.result.content[0].text
