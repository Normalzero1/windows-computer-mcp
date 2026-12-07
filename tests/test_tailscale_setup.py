import os
from pathlib import Path
import subprocess

import pytest

ROOT = Path(__file__).parents[1]


@pytest.mark.parametrize('entry', ['setup', 'renew'])
@pytest.mark.parametrize('mode', ['warning', 'plain', 'failure', 'invalid', 'unicode', 'unicode-warning'])
def test_tailscale_json_at_installer_and_renewal_boundary(tmp_path, entry, mode):
    env = dict(os.environ, PSModulePath=os.path.join(
        os.environ['SystemRoot'], 'System32', 'WindowsPowerShell', 'v1.0', 'Modules'))
    result = subprocess.run([
        'powershell.exe', '-NoProfile', '-NonInteractive', '-ExecutionPolicy', 'Bypass',
        '-File', str(ROOT / 'tests/powershell/tailscale-setup.tests.ps1'),
        '-TestRoot', str(tmp_path / 'setup with spaces'), '-Entry', entry, '-Mode', mode,
    ], capture_output=True, env=env, timeout=45)
    assert result.returncode == 0, result.stdout + result.stderr
    assert b'PASS:' in result.stdout
