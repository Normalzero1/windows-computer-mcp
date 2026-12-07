import json
from pathlib import Path
import secrets
import tomllib

import pytest

from windows_computer_mcp.client import ClientProfiles, Credentials, CredentialUnavailable, register_agent, validate_url


class MemoryCredentials:
    def __init__(self): self.values = {}
    def read(self, target): return self.values.get(target)
    def write(self, target, value): self.values[target] = value
    def delete(self, target): self.values.pop(target, None)


def test_profiles_keep_secrets_out_of_files(tmp_path):
    vault = MemoryCredentials()
    profiles = ClientProfiles(tmp_path/'profiles',vault)
    pid = profiles.create('개발 PC','http://192.168.1.20:8765/mcp')
    secret = next(iter(vault.values.values()))
    assert secret not in profiles.path(pid).read_text('utf-8')
    assert secret not in json.dumps(profiles.snapshot())
    with pytest.raises(ValueError): profiles.path('../outside')
    for url in ['http://user:pass@192.168.1.1:8765/mcp','http://evil.example:8765/mcp','http://192.168.1.1:8765/mcp?token=x']:
        with pytest.raises(ValueError): validate_url(url)


def test_agent_registration_preserves_other_settings_and_rejects_collision(tmp_path):
    home = tmp_path/'user'
    home.mkdir()
    (home/'.claude.json').write_text(json.dumps({'theme':'dark','mcpServers':{'other':{'url':'http://example'}}}))
    profile = tmp_path/'profile.json'
    register_agent('claude','lab-server',profile,home=home)
    config = json.loads((home/'.claude.json').read_text())
    assert config['theme'] == 'dark' and 'other' in config['mcpServers']
    assert config['mcpServers']['lab-server']['type'] == 'stdio'
    with pytest.raises(ValueError): register_agent('claude','lab-server',profile,home=home)
    root = home/'.codex'
    root.mkdir()
    (root/'config.toml').write_text('# keep comment\nmodel="example"\n[mcp_servers.other]\ncommand="other.exe"\n')
    register_agent('codex','lab-server',profile,home=home,codex_home=root)
    source = (root/'config.toml').read_text()
    config = tomllib.loads(source)
    assert '# keep comment' in source and config['model']=='example'
    assert {'other','lab-server'} == set(config['mcp_servers'])
    assert '--profile' in config['mcp_servers']['lab-server']['args']
    with pytest.raises(ValueError): register_agent('codex','bad.name',profile,home=home,codex_home=root)


def test_actual_windows_credential_roundtrip():
    vault = Credentials()
    target = 'WindowsComputerMCP/test-' + secrets.token_hex(16)
    value = secrets.token_urlsafe(32)
    try:
        try:
            vault.write(target,value)
        except CredentialUnavailable:
            pytest.skip('Windows Credential Manager unavailable in this execution logon session (1312)')
        assert vault.read(target)==value
    finally:
        vault.delete(target)
    assert vault.read(target) is None


def test_pywin32_credential_unicode_contract(monkeypatch):
    import win32cred
    captured = []
    def write(value, flags):
        if not isinstance(value['CredentialBlob'],str):
            raise TypeError('pywin32 312 expects Unicode')
        captured.append(value)
    monkeypatch.setattr(win32cred,'CredWrite',write)
    monkeypatch.setattr(win32cred,'CredRead',lambda *a:{'CredentialBlob':'test-value'.encode('utf-16-le')})
    vault = Credentials()
    vault.write('test','test-value')
    assert vault.read('test')=='test-value'
    assert captured[0]['TargetName']=='test'
