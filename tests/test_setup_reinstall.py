import os
from pathlib import Path
import subprocess

import pytest


@pytest.mark.parametrize('mode', ['retained', 'same-version', 'upgrade', 'failed-restore'])
def test_gui_setup_preserved_installation(tmp_path, mode):
    root = Path(__file__).parents[1]
    env = dict(os.environ, PSModulePath=os.path.join(os.environ['SystemRoot'], 'System32', 'WindowsPowerShell', 'v1.0', 'Modules'))
    result = subprocess.run(['powershell.exe', '-NoProfile', '-NonInteractive', '-ExecutionPolicy', 'Bypass',
        '-File', str(root/'tests/powershell/setup-reinstall.tests.ps1'), '-TestRoot', str(tmp_path/'setup'), '-Mode', mode],
        env=env, capture_output=True, timeout=45)
    assert result.returncode == 0, result.stdout + result.stderr
    assert b'PASS:' in result.stdout
