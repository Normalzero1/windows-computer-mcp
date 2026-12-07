import pytest

from windows_computer_mcp.admin import LocalAdmin
from windows_computer_mcp.config import Settings
from windows_computer_mcp.runtime import ManagedRuntime


def runtime(tmp_path, networks=('192.168.50.0/24',)):
    return ManagedRuntime(Settings('192.168.50.10', ('192.168.50.20',),
        tmp_path / 'token', tmp_path / 'data', managed=True, enrollment_networks=networks))


def test_restart_restores_operator_switches_but_not_control_owner(tmp_path):
    rt = runtime(tmp_path)
    admin = LocalAdmin(rt, tmp_path / 'config.json', 8766)
    assert not rt.leases.open  # Fresh installations still start OFF.
    admin.action({'action': 'open', 'value': True})
    admin.action({'action': 'enrollment', 'value': False})
    rt.leases.acquire(('client', 'old-session'))
    # Normal shutdown closes access in memory without changing the saved choice.
    admin.action({'action': 'stop'})
    assert not rt.leases.open
    rt.store.close()

    restarted = runtime(tmp_path)
    try:
        assert restarted.leases.status()['state'] == 'AVAILABLE'
        assert restarted.leases.owner is None
        assert not restarted.sessions
        assert not restarted.enrollment_open
        assert restarted.leases.acquire(('other-client', 'new-session'))['owned_by_you']
    finally:
        restarted.store.close()


@pytest.mark.parametrize('value', [True, False])
def test_saved_remote_choice_and_enrollment_choice_survive_repeated_restarts(tmp_path, value):
    rt = runtime(tmp_path)
    admin = LocalAdmin(rt, tmp_path / 'config.json', 8766)
    admin.action({'action': 'open', 'value': not value})
    admin.action({'action': 'open', 'value': value})
    admin.action({'action': 'enrollment', 'value': value})
    rt.store.close()
    for _ in range(2):
        rt = runtime(tmp_path)
        assert rt.leases.open is value
        assert rt.enrollment_open is value
        rt.store.close()


def test_restored_enrollment_choice_still_requires_allowed_networks(tmp_path):
    rt = runtime(tmp_path)
    rt.set_enrollment_open(True)
    rt.store.close()
    rt = runtime(tmp_path, networks=())
    try:
        assert not rt.enrollment_open
        assert not rt.leases.open
    finally:
        rt.store.close()


def test_failed_preference_write_does_not_enable_remote_control(tmp_path, monkeypatch):
    rt = runtime(tmp_path)
    admin = LocalAdmin(rt, tmp_path / 'config.json', 8766)
    def fail(*args):
        raise OSError('disk unavailable')
    monkeypatch.setattr(rt.store, 'save_switch', fail, raising=False)
    try:
        with pytest.raises(OSError, match='disk unavailable'):
            admin.action({'action': 'open', 'value': True})
        assert not rt.leases.open
    finally:
        rt.store.close()
