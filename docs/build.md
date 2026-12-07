# Build from source

Use Windows x64 and PowerShell. Development and source packaging do not require changing an existing server installation.

## Development

Install uv from Astral's official distribution. The deployment bootstrap pins uv 0.13.0 and Python 3.12.14; use the same versions for release verification.

```powershell
uv sync --frozen
uv run playwright install chromium
uv run pytest -q -rs
```

Tests requiring a real interactive desktop or a deliberately configured disposable installation are opt-in. Do not point destructive lifecycle tests at a production installation. Windows Credential Manager tests may skip in a noninteractive logon session.

## Verified source package

```powershell
uv run python scripts/package.py build . dist/windows-computer-mcp-0.4.5.zip
uv run python scripts/package.py extract dist/windows-computer-mcp-0.4.5.zip dist/payload
uv run python scripts/package.py verify dist/payload
uv sync --project dist/payload --python 3.12.14 --frozen --no-dev --no-editable --no-config
```

The extraction directory must not already exist. Copy the ZIP and its `.sha256` next to `release.json` in the payload before building the GUI installer. A GitHub-generated source archive is a checkout; generate the verified package before running deployment scripts.

## Windows executables and installer

Build dependencies are separate from the runtime lockfile. Install PyInstaller in a development environment, then:

```powershell
uv pip install pyinstaller
uv run python scripts/build-executables.py --output dist/apps --work build/gui
uv run python scripts/collect-notices.py dist/apps/WindowsComputer
Copy-Item dist/windows-computer-mcp-0.4.5.zip* dist/payload/
```

The executable build invokes Windows PowerShell and the installed .NET Framework C# compiler for `WindowsComputerSession.exe`. Install NSIS 3.13 from its official distribution, then run in the repository root:

```powershell
$payload = (Resolve-Path dist/payload).Path
$apps = (Resolve-Path dist/apps/WindowsComputer).Path
$output = [IO.Path]::GetFullPath('dist/WindowsComputer-Setup-0.4.5.exe')
& 'C:\Program Files (x86)\NSIS\makensis.exe' /V3 `
  "/DPAYLOAD=$payload" "/DAPP_DIR=$apps" "/DOUTPUT_EXE=$output" `
  deploy/windows-computer.nsi
if ($LASTEXITCODE -ne 0) { throw 'NSIS build failed' }
```

Keep all files in `dist/apps/WindowsComputer` together. PyInstaller's `_internal` directory is required by both manager and bridge. This repository does not provide a code-signing certificate.

Before publishing, verify the actual generated payload with frozen uv sync and run startup checks of the frozen applications. Source tests alone do not confirm a working installer.
