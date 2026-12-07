"""Opt-in destructive-to-test-install lifecycle check; never target a production root."""
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import tomllib
import uuid

import pytest

ROOT = Path(__file__).parents[1]
pytestmark = pytest.mark.skipif(not os.environ.get('MCP_TEST_INSTALL_ROOT'), reason='Dedicated disposable installation required')


def test_real_reinstall_start_failed_update_recovery_success_rollback_uninstall(tmp_path):
    root = Path(os.environ['MCP_TEST_INSTALL_ROOT']).resolve()
    # Explicit opt-in marker must be created by the operator in the disposable root.
    assert (root / 'DISPOSABLE-TEST-INSTALL').is_file()
    spec = importlib.util.spec_from_file_location('release_package', ROOT / 'scripts/package.py')
    package = importlib.util.module_from_spec(spec); spec.loader.exec_module(package)
    env = dict(os.environ, PSModulePath=os.path.join(os.environ['SystemRoot'], 'System32/WindowsPowerShell/v1.0/Modules'))
    def ps(script, *args, success=True):
        log = tmp_path / (uuid.uuid4().hex + '.log')
        with log.open('wb') as stream:
            result = subprocess.run(['powershell.exe', '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', str(script),
                '-InstallDir', str(root), *args], stdout=stream, stderr=stream, env=env, timeout=300)
        assert (result.returncode == 0) == success, log.read_text(errors='replace')
        return result
    def active():
        return json.loads((root / 'current.json').read_text('utf-8-sig'))['release']
    token_file = root / 'shared/secret/token.txt'
    token_hash = hashlib.sha256(token_file.read_bytes()).digest()
    baseline = tmp_path / 'base.zip'
    package.build(ROOT, baseline)
    source = tmp_path / 'base'
    package.extract(baseline, source)
    base_version = tomllib.loads((source / 'pyproject.toml').read_text('utf-8'))['project']['version']
    wheel_args = ['-UvWheelPath', os.environ['MCP_TEST_UV_WHEEL']] if os.environ.get('MCP_TEST_UV_WHEEL') else []
    # May start with a preserved-data installation after a prior uninstall.
    ps(source / 'scripts/install.ps1', '-BindAddress', '100.101.0.10', '-AllowedClientIp', '100.101.0.20', '-Headless', *wheel_args)
    assert hashlib.sha256(token_file.read_bytes()).digest() == token_hash
    ps(source / 'scripts/start.ps1')
    ps(source / 'scripts/start.ps1')  # Idempotent, no duplicate process.
    assert json.loads((root / 'shared/server-runtime.json').read_text())['ready']
    major, minor, patch = map(int, base_version.split('.'))
    versions = [(f'{major}.{minor}.{patch + 1}', True), (f'{major}.{minor}.{patch + 2}', False)]
    for version, broken in versions:
        variant = tmp_path / version
        package.extract(baseline, variant)
        for path in (variant / 'pyproject.toml', variant / 'uv.lock', variant / 'src/windows_computer_mcp/__init__.py'):
            path.write_text(path.read_text('utf-8').replace(base_version, version), encoding='utf-8')
        if broken:
            entry = variant / 'src/windows_computer_mcp/__main__.py'
            entry.write_text(entry.read_text().replace('args = parser.parse_args()',
                "args = parser.parse_args()\n    if args.command == 'serve':\n        raise RuntimeError('Injected startup failure')"))
        archive = tmp_path / (version + '.zip')
        package.build(variant, archive)
        ps(source / 'scripts/update.ps1', '-PackagePath', str(archive), success=not broken)
        assert active() == (base_version if broken else version)
        assert json.loads((root / 'shared/server-runtime.json').read_text())['ready']
        assert hashlib.sha256(token_file.read_bytes()).digest() == token_hash
    ps(source / 'scripts/rollback.ps1')
    assert active() == base_version
    ps(source / 'scripts/stop.ps1')
    (root / 'unrelated.txt').write_text('keep')
    ps(source / 'scripts/uninstall.ps1', '-SkipHostChanges')
    assert not (root / 'releases').exists()
    assert (root / 'unrelated.txt').read_text() == 'keep'
    assert hashlib.sha256(token_file.read_bytes()).digest() == token_hash
    ps(source / 'scripts/install.ps1', '-BindAddress', '100.101.0.10', '-AllowedClientIp', '100.101.0.20', '-Headless', *wheel_args)
    assert hashlib.sha256(token_file.read_bytes()).digest() == token_hash
    ps(source / 'scripts/start.ps1')
    ps(source / 'scripts/stop.ps1')
    ps(source / 'scripts/uninstall.ps1', '-SkipHostChanges')
