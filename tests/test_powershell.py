import json
import os
import re
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import subprocess
import sys
import threading

import pytest

ROOT = Path(__file__).parents[1]
PS_ENV = dict(os.environ, PSModulePath=os.path.join(os.environ['SystemRoot'], 'System32', 'WindowsPowerShell', 'v1.0', 'Modules'))


@pytest.mark.parametrize('mode', ['success', 'failure', 'missing'])
def test_native_progress_uses_exit_code_and_preserves_caller_preferences(tmp_path, mode):
    fixture = tmp_path / 'native progress.py'
    fixture.write_text("import sys\nprint('Downloading progress', file=sys.stderr, flush=True)\n"
                       "print('Completed successfully', flush=True)\nsys.exit(int(sys.argv[1]))\n")
    result = subprocess.run(['powershell.exe', '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File',
        str(ROOT / 'tests/powershell/native.tests.ps1'), '-PythonExe', sys.executable,
        '-Fixture', str(fixture), '-Mode', mode], capture_output=True, env=PS_ENV)
    assert result.returncode == 0, result.stderr


def test_install_preserves_restricted_acls_when_provider_account_lookup_fails(tmp_path):
    result = subprocess.run(['powershell.exe', '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File',
        str(ROOT / 'tests/powershell/acl.tests.ps1'), '-TestRoot', str(tmp_path / 'server')],
        capture_output=True, env=PS_ENV)
    assert result.returncode == 0, result.stderr


def test_powershell_51_parse_and_install_contract(tmp_path):
    command = "$bad=@(); Get-ChildItem -LiteralPath 'scripts' -Filter '*.ps1' | ForEach-Object {$t=$null;$e=$null;[System.Management.Automation.Language.Parser]::ParseFile($_.FullName,[ref]$t,[ref]$e)|Out-Null;$bad += $e}; if($bad.Count){$bad|Out-String|Write-Error;exit 1}"
    result = subprocess.run(['powershell.exe', '-NoProfile', '-Command', command], cwd=ROOT, capture_output=True, env=PS_ENV)
    assert result.returncode == 0, result.stderr
    result = subprocess.run(['powershell.exe', '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File',
        str(ROOT / 'tests/powershell/install.tests.ps1'), '-TestRoot', str(tmp_path / '설치 테스트')], capture_output=True, env=PS_ENV)
    assert result.returncode == 0, result.stderr


def test_client_verifier_success_and_denial(tmp_path):
    seen = []
    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            if self.headers['Authorization'] != 'Bearer ' + 'x' * 43:
                self.send_response(403); self.end_headers(); return
            request = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
            seen.append(request['method'])
            if request['method'] == 'notifications/initialized':
                self.send_response(202); self.send_header('Content-Length', '0'); self.end_headers(); return
            result = {'protocolVersion': '2025-03-26'} if request['method'] == 'initialize' else (
                {'tools': [{'name': 'server_status'}]} if request['method'] == 'tools/list' else
                {'isError': False, 'content': [{'type': 'text', 'text': '{"ok":true}'}]})
            body = json.dumps({'jsonrpc': '2.0', 'id': request['id'], 'result': result}).encode()
            self.send_response(200); self.send_header('Content-Type', 'application/json')
            self.send_header('Content-Length', str(len(body))); self.end_headers(); self.wfile.write(body)
        def log_message(self, *_):
            pass
    server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        token = tmp_path / 'token.txt'
        token.write_text('x' * 43)
        args = ['powershell.exe', '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File',
                str(ROOT / 'scripts/verify-client.ps1'), '-ServerUrl', f'http://127.0.0.1:{server.server_port}/mcp', '-TokenFile', str(token)]
        result = subprocess.run(args, capture_output=True, env=PS_ENV)
        assert result.returncode == 0, result.stderr
        assert seen == ['initialize', 'notifications/initialized', 'tools/list', 'tools/call']
        token.write_text('z' * 43)
        result = subprocess.run(args, capture_output=True, env=PS_ENV)
        assert result.returncode != 0 and b'z' * 43 not in result.stderr
    finally:
        server.shutdown(); server.server_close(); thread.join()


def test_generated_startup_launcher_propagates_failure(tmp_path):
    installer = (ROOT / 'scripts/install.ps1').read_text()
    launcher = re.search(r"\$text = @'\n(.*?)\n'@", installer, re.S).group(1)
    (tmp_path / 'launch.ps1').write_text(launcher)
    (tmp_path / 'current.json').write_text('{"release":"0.1.0"}')
    scripts = tmp_path / 'releases/0.1.0/scripts'
    scripts.mkdir(parents=True)
    (scripts / 'start.ps1').write_text('param([string]$InstallDir,[switch]$Foreground)\nexit 7')
    result = subprocess.run(['powershell.exe', '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File',
        str(tmp_path / 'launch.ps1'), '-Foreground'], env=PS_ENV, capture_output=True)
    assert result.returncode == 7


def test_manual_start_cannot_interleave_maintenance(tmp_path):
    result = subprocess.run(['powershell.exe', '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File',
        str(ROOT / 'tests/powershell/concurrency.tests.ps1'), '-TestRoot', str(tmp_path / 'server')],
        capture_output=True, env=PS_ENV)
    assert result.returncode == 0, result.stderr
