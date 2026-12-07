"""Build Windows Manager and stdio Bridge with a shared dependency directory."""
import argparse
from pathlib import Path
import subprocess
import sys

parser = argparse.ArgumentParser()
parser.add_argument('--output', type=Path, required=True)
parser.add_argument('--work', type=Path, required=True)
args = parser.parse_args()
args.output = args.output.resolve()
args.work = args.work.resolve()
root = Path(__file__).resolve().parents[1]
args.work.mkdir(parents=True, exist_ok=True)
spec = args.work/'windows-computer.spec'
spec.write_text(f'''
from PyInstaller.utils.hooks import collect_data_files, collect_submodules
from copy import deepcopy
root = {str(root)!r}
common = dict(pathex=[root + '/src'],
    datas=[(root + '/src/windows_computer_mcp/web', 'windows_computer_mcp/web'),
           (root + '/src/windows_computer_mcp/client_web', 'windows_computer_mcp/client_web')] + collect_data_files('playwright'),
    hiddenimports=collect_submodules('uvicorn') + ['win32cred', 'win32crypt', 'win32gui', 'win32api', 'win32con', 'win32ts', 'win32timezone'],
    excludes=['pytest', 'PyInstaller'], noarchive=False)
gui = Analysis([root + '/scripts/gui_entry.py'], **deepcopy(common))
bridge = Analysis([root + '/scripts/bridge_entry.py'], **deepcopy(common))
gexe = EXE(PYZ(gui.pure), gui.scripts, [], exclude_binaries=True, name='WindowsComputerManager', console=False)
bexe = EXE(PYZ(bridge.pure), bridge.scripts, [], exclude_binaries=True, name='WindowsComputerBridge', console=True)
COLLECT(gexe, bexe, gui.binaries, gui.datas, bridge.binaries, bridge.datas, name='WindowsComputer')
''', 'utf-8')
subprocess.run([sys.executable,'-m','PyInstaller','--noconfirm','--distpath',str(args.output),
    '--workpath',str(args.work/'build'),str(spec)],check=True,cwd=root)
subprocess.run(['powershell.exe','-NoProfile','-NonInteractive','-ExecutionPolicy','Bypass','-File',
    str(root/'scripts/build-session.ps1'),'-OutputDir',str(args.output.resolve()/'WindowsComputer')],check=True,cwd=root)
