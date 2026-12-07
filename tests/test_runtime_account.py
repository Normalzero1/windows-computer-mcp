import subprocess
import os
from pathlib import Path


def test_installer_runtime_account_permissions_and_guard(tmp_path):
    root = Path(__file__).parents[1]
    result = subprocess.run(['powershell.exe', '-NoProfile', '-NonInteractive', '-ExecutionPolicy', 'Bypass',
        '-File', str(root/'tests/powershell/runtime-account.tests.ps1'), '-TestRoot', str(tmp_path/'server')],
        capture_output=True, timeout=30, env=dict(os.environ,
            PSModulePath=os.path.join(os.environ['SystemRoot'], 'System32', 'WindowsPowerShell', 'v1.0', 'Modules')))
    assert result.returncode == 0, result.stdout + result.stderr
    assert b'PASS:' in result.stdout
