from pathlib import Path
import subprocess


def test_uninstall_blocks_before_deleting_and_recovers_partial_removal(tmp_path):
    root=Path(__file__).parents[1]
    result=subprocess.run(['powershell.exe','-NoProfile','-NonInteractive','-ExecutionPolicy','Bypass','-File',str(root/'tests/powershell/gui-uninstall.tests.ps1'),'-TestRoot',str(tmp_path/'uninstall')],capture_output=True,timeout=60)
    assert result.returncode==0,result.stdout+result.stderr
    assert b'PASS:' in result.stdout
