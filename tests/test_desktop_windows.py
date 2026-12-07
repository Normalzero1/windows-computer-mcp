import os
import subprocess
import asyncio
import io
import pytest
from PIL import Image
from windows_computer_mcp.config import Settings


@pytest.mark.desktop
@pytest.mark.skipif(os.environ.get('MCP_DESKTOP_TEST') != '1', reason='Set MCP_DESKTOP_TEST=1 in an interactive desktop')
async def test_own_notepad_korean_text_and_capture(tmp_path):
    from windows_computer_mcp.desktop import DesktopController
    from windows_computer_mcp.session import desktop_status
    if not desktop_status()['input_desktop_available']:
        pytest.skip('Execution desktop does not allow mouse/keyboard input; real GUI verification is pending')
    c = DesktopController(Settings('100.101.0.10', ('100.101.0.20',), tmp_path/'token', tmp_path))
    proc = subprocess.Popen([os.path.join(os.environ['WINDIR'], 'System32', 'notepad.exe')])
    try:
        handle = None
        for _ in range(30):
            windows = await c.call('list_windows', {})
            found = [w for w in windows['windows'] if w['pid'] == proc.pid]
            if found:
                handle = found[0]['handle']
                break
            await asyncio.sleep(0.2)
        assert handle, 'Test-owned Notepad did not open'
        tree = await c.call('inspect', {'handle': handle})
        edit = next(e for e in tree['elements'] if e['control_type'] in ('Edit', 'Document'))
        await c.call('type_text', {'element_id': edit['element_id'], 'text': '새 서버 배포 테스트', 'clear': True})
        tree = await c.call('inspect', {'handle': handle})
        assert any('새 서버 배포 테스트' in e.get('value', '') or '새 서버 배포 테스트' in e.get('name', '') for e in tree['elements'])
        capture = await c.call('screenshot', {'handle': handle})
        assert Image.open(io.BytesIO(capture.data)).width > 100
    finally:
        await c.close()
        if proc.poll() is None:
            proc.terminate()
            proc.wait(timeout=5)
