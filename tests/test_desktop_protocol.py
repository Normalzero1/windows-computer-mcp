import time
import json
import pytest
from windows_computer_mcp.config import Settings
from windows_computer_mcp.models import ToolFailure


def slow_worker(pipe, settings):
    pipe.send_bytes(b'READY')
    pipe.recv_bytes()
    time.sleep(5)


def wrong_id_worker(pipe, settings):
    pipe.send_bytes(b'READY')
    pipe.recv_bytes()
    pipe.send_bytes(json.dumps({'id': 'wrong', 'result': {}}).encode())


def malformed_worker(pipe, settings):
    pipe.send_bytes(b'READY')
    pipe.recv_bytes()
    pipe.send_bytes(b'[]')


def healthy_worker(pipe, settings):
    pipe.send_bytes(b'READY')
    while True:
        try:
            req = json.loads(pipe.recv_bytes())
            pipe.send_bytes(json.dumps({'id': req['id'], 'result': {'ok': True, 'worker': 'replacement'}}).encode())
        except EOFError:
            return


async def test_desktop_rejects_unknown_operation_before_start(tmp_path):
    from windows_computer_mcp.desktop import DesktopController
    c = DesktopController(Settings('100.101.0.10', ('100.101.0.20',), tmp_path/'token', tmp_path))
    with pytest.raises(ToolFailure) as error:
        await c.call('powershell', {'code': 'anything'})
    assert error.value.code == 'INVALID_OPERATION'
    await c.close()


@pytest.mark.parametrize('worker,code', [(slow_worker, 'DESKTOP_TIMEOUT'), (wrong_id_worker, 'WORKER_PROTOCOL'), (malformed_worker, 'WORKER_PROTOCOL')])
async def test_failed_worker_is_reaped_and_next_call_can_recover(tmp_path, monkeypatch, worker, code):
    import windows_computer_mcp.desktop as module
    monkeypatch.setattr(module, 'worker_main', worker)
    c = module.DesktopController(Settings('100.101.0.10', ('100.101.0.20',), tmp_path/'token', tmp_path, desktop_timeout=2.0))
    original_start = c._start
    def ready_start():
        original_start()
        # This test targets command timeout/protocol handling, not interpreter
        # startup speed. Keep the 2-second command limit and wait separately
        # for the synthetic worker to finish imports on loaded Windows hosts.
        assert c._pipe.poll(15), 'Synthetic worker did not start'
        assert c._pipe.recv_bytes() == b'READY'
    monkeypatch.setattr(c, '_start', ready_start)
    try:
        with pytest.raises(ToolFailure) as error:
            await c.call('click', {'x': 1, 'y': 1})
        assert error.value.code == code
        assert error.value.outcome_unknown is True
        assert c._process is None
        monkeypatch.setattr(module, 'worker_main', healthy_worker)
        assert (await c.call('status', {}))['worker'] == 'replacement'
    finally:
        await c.close()


def test_coordinate_validation_handles_negative_origin():
    from windows_computer_mcp.desktop_worker import validate_point
    assert validate_point(-100, 20, (-1920, 0, 3840, 1080)) == (-100, 20)
    with pytest.raises(ToolFailure):
        validate_point(1920, 20, (-1920, 0, 3840, 1080))
    with pytest.raises(ToolFailure):
        validate_point(True, 20, (-1920, 0, 3840, 1080))


def test_unknown_app_id_and_unobserved_element_are_rejected(tmp_path):
    from windows_computer_mcp.desktop_worker import DesktopWorker
    worker = DesktopWorker(Settings('100.101.0.10', ('100.101.0.20',), tmp_path/'token', tmp_path))
    with pytest.raises(ToolFailure) as error:
        worker.launch_app('not-registered')
    assert error.value.code == 'APP_NOT_ALLOWED'
    with pytest.raises(ToolFailure) as error:
        worker.element('invented-reference')
    assert error.value.code == 'STALE_ELEMENT'


def test_inspection_returns_values_redacts_password_and_expires_previous_refs(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from windows_computer_mcp.desktop_worker import DesktopWorker
    class Element:
        def __init__(self, password=False):
            self.element_info = SimpleNamespace(name='input', control_type='Edit', automation_id='id',
                                                 element=SimpleNamespace(CurrentIsPassword=password))
        def rectangle(self):
            return SimpleNamespace(left=0,top=0,right=100,bottom=20)
        def children(self):
            return []
        def get_value(self):
            return '한글 값'
    w = DesktopWorker(Settings('100.101.0.10', ('100.101.0.20',), tmp_path/'token', tmp_path))
    monkeypatch.setattr(w, 'require_desktop', lambda: {})
    monkeypatch.setattr(w, 'window', lambda handle: Element(handle == 2))
    first = w.inspect(1)['elements'][0]
    assert first['value'] == '한글 값'
    assert w.inspect(2)['elements'][0]['value'] == '[redacted]'
    with pytest.raises(ToolFailure):
        w.element(first['element_id'])
