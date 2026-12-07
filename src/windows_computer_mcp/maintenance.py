"""Only a fixed installed maintenance script can be elevated from local UI."""
import json
import os
from pathlib import Path
import re
import subprocess


def restart_installed(config_path, *, renew_certificate=False):
    config = Path(config_path).resolve()
    root = config.parent.parent.parent
    if config != root/'shared'/'config'/'server.json':
        raise ValueError('Use an installed server for host configuration')
    meta = json.loads((root/'installation.json').read_text('utf-8-sig'))
    if meta.get('product') != 'windows-computer-mcp' or Path(meta['root']).resolve() != root:
        raise ValueError('Installation identity mismatch')
    current = json.loads((root/'current.json').read_text('utf-8-sig'))['release']
    if not re.fullmatch(r'\d+\.\d+\.\d+(?:-[A-Za-z0-9.-]+)?',current):
        raise ValueError('Invalid current release')
    script = root/'releases'/current/'scripts'/('configure-tailscale-https.ps1' if renew_certificate else 'restart-managed.ps1')
    if not script.resolve().is_relative_to(root) or not script.is_file():
        raise ValueError('Installed maintenance script is unavailable')
    from win32com.shell import shell
    import win32con
    command = str(Path(os.environ['SystemRoot'])/'System32'/'WindowsPowerShell'/'v1.0'/'powershell.exe')
    args = ['-NoProfile','-NonInteractive','-ExecutionPolicy','Bypass','-File',str(script),'-InstallDir',str(root)]
    if renew_certificate:
        args.append('-RenewOnly')
    try:
        shell.ShellExecuteEx(lpVerb='runas',lpFile=command,lpParameters=subprocess.list2cmdline(args),nShow=win32con.SW_HIDE)
    except Exception:
        raise ValueError('관리자 권한 요청이 취소되었거나 유지보수 도구를 실행할 수 없습니다.') from None
