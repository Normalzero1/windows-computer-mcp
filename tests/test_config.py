import json
from pathlib import Path

import pytest


def write_config(tmp_path, **overrides):
    data = dict(bind_address='100.101.0.10', allowed_client_ips=['100.101.0.20/32'],
                port=8765, token_file=str(tmp_path / 'token'), data_dir=str(tmp_path / 'data'))
    data.update(overrides)
    path = tmp_path / 'settings.json'
    path.write_text(json.dumps(data), encoding='utf-8')
    return path


def test_valid_config_normalizes_peer_and_absolute_paths(tmp_path):
    from windows_computer_mcp.config import Settings
    s = Settings.load(write_config(tmp_path))
    assert s.allowed_client_ips == ('100.101.0.20',)
    assert s.authority == '100.101.0.10:8765'
    assert s.data_dir == tmp_path / 'data'


@pytest.mark.parametrize('override', [
    {'bind_address': '0.0.0.0'}, {'bind_address': '127.0.0.1'},
    {'allowed_client_ips': []}, {'allowed_client_ips': ['100.64.0.0/10']},
    {'allowed_client_ips': ['0.0.0.0']}, {'port': 0}, {'port': True},
    {'port': 65536}, {'token_file': 'relative'}, {'headless': 'false'},
    {'unexpected': 1}, {'allowed_apps': {'bad': {'executable': 'cmd.exe'}}},
])
def test_rejects_unsafe_or_ambiguous_configuration(tmp_path, override):
    from windows_computer_mcp.config import Settings
    with pytest.raises(ValueError):
        Settings.load(write_config(tmp_path, **override))


def test_token_validation_does_not_echo_secret(tmp_path):
    from windows_computer_mcp.config import load_token
    path = tmp_path / 'token'
    path.write_text('short-secret', encoding='utf-8')
    with pytest.raises(ValueError) as error:
        load_token(path)
    assert 'short-secret' not in str(error.value)
    path.write_text('a' * 43, encoding='utf-8')
    assert load_token(path) == 'a' * 43


def test_lan_managed_settings(tmp_path):
    from windows_computer_mcp.config import Settings
    s = Settings.load(write_config(tmp_path, bind_address='192.168.1.10',
        allowed_client_ips=['192.168.1.20'], managed=True,
        enrollment_networks=['192.168.1.0/24'], additional_bind_addresses=['100.101.0.11']))
    assert s.managed and s.enrollment_networks == ('192.168.1.0/24',)
