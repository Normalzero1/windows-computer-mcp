# Windows Computer MCP

Control Windows applications and a dedicated Chromium browser through MCP, with a local web console for approving clients and managing exclusive access.

**0.4.5 Preview · Windows Server 2022 Desktop Experience / Windows 11 x64**

[한국어 안내](README.ko.md) · [Operations](docs/operations.md) · [Build from source](docs/build.md) · [Agent control guide](docs/agent-control-guide.md) · [Changes](CHANGELOG.md)

## Features

- Desktop window discovery, UI Automation inspection, screenshots, mouse and keyboard input.
- Playwright browser tabs, navigation, DOM inspection, input and screenshots.
- Tray icon opens a loopback-only web console: approve nickname requests, revoke clients, configure IP/CIDR ranges and turn remote use on or off.
- One MCP session owns the computer at a time. Agents acquire and release control explicitly. Administrators can revoke control; the idle limit is configurable.
- The remote-use switch and enrollment switch survive server restarts. New installations start with remote use **OFF**. Sessions and control ownership are never restored.
- HTTP on selected LAN interfaces, or HTTPS bound to a Tailscale IPv4 using that device's hostname and certificate. Changes to allowed client ranges apply immediately.
- Optional separate Windows client helper keeps an authenticated 1920×1080 RDP session connected. It requires a running, logged-in client PC.

## Install and run

This publication contains source code. The older 0.4.4 installer does **not** contain 0.4.5 switch persistence. See [build instructions](docs/build.md) to produce a source package or Windows installer.

For a source installation, use 64-bit PowerShell on the target server. Package the source first; the installer verifies `release.json` and hashes. Replace the sample addresses with this server's actual IPv4 and the authorized client address:

```powershell
.\scripts\install.ps1 -InstallDir 'C:\MCP\WindowsComputer' `
  -BindAddress '192.168.50.10' -AllowedClientIp '192.168.50.20' `
  -Managed -ServerName 'Windows test server'
.\scripts\configure-host.ps1 -InstallDir 'C:\MCP\WindowsComputer'
.\scripts\register-startup.ps1 -InstallDir 'C:\MCP\WindowsComputer'
```

Run the last two commands as administrator under the installation owner account. The server itself runs in its selected Windows user's interactive logon session:

```powershell
& 'C:\MCP\WindowsComputer\launch.ps1'
```

The tray/web manager is available with a GUI build; see [operations](docs/operations.md) for launching it from source. The initial managed enrollment range is `0.0.0.0/0` (all IPv4), and remote use starts OFF. Configure the desired enrollment ranges and approve clients in the local console. Network reachability and other firewall rules still apply.

## Connect an Agent

For a server configured with Tailscale HTTPS, use direct HTTP transport. Replace `windows-mcp.example-tailnet.ts.net` with the hostname shown in the server console:

```powershell
claude mcp add --transport http --scope user windows-computer https://windows-mcp.example-tailnet.ts.net:8765/mcp
```

In Claude, open `/mcp`, select the server and authenticate in the browser. Submit a unique nickname and approve it in the server console.

For Codex, set this at the top level of the client PC's `%USERPROFILE%\.codex\config.toml` before the first `[section]` (or the configuration under `CODEX_HOME`). Replace an existing value rather than duplicating it:

```toml
mcp_oauth_credentials_store = "file"
```

```powershell
codex mcp add windows-computer --url https://windows-mcp.example-tailnet.ts.net:8765/mcp
codex mcp login windows-computer
```

For HTTP-only servers, use the local stdio bridge and browser enrollment. Install/extract the **complete** client directory including `_internal`; a path in a sample command does not install the executable. See [operations](docs/operations.md).

## Runtime requirements

Python 3.12.14, MCP Python SDK, Starlette/Uvicorn, Playwright, pywinauto, pywin32, Pillow and psutil. Versions and artifact hashes are pinned in `uv.lock` and `deploy/bootstrap-manifest.json`.

Windows desktop control requires a logged-in, unlocked interactive desktop. RDP is one way to provide it; an available console desktop also works. This server does not bypass Windows lock screens or UAC. Browser headless mode works separately.

## License

MIT for this project's code. Dependencies retain their own licenses. Build redistribution notices with `scripts/collect-notices.py`. No arbitrary shell, registry editing or file replacement MCP tools are exposed.
