from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import threading
import io
import os
import asyncio
import json
from dataclasses import replace

import pytest
from PIL import Image

from windows_computer_mcp.config import Settings


@pytest.fixture
def fixture_url():
    class QuietHandler(SimpleHTTPRequestHandler):
        def log_message(self, *args):
            pass
    server = ThreadingHTTPServer(('127.0.0.1', 0), partial(QuietHandler, directory=str(Path(__file__).parent / 'fixtures')))
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f'http://127.0.0.1:{server.server_port}/browser.html'
    server.shutdown()
    server.server_close()
    thread.join()


@pytest.fixture
async def browser(tmp_path):
    from windows_computer_mcp.browser import BrowserController
    settings = Settings('100.101.0.10', ('100.101.0.20',), tmp_path/'token', tmp_path/'브라우저 data', headless=os.environ.get('MCP_HEADED_TEST') != '1')
    controller = BrowserController(settings)
    yield controller
    await controller.close()


@pytest.mark.browser
async def test_browser_korean_input_delayed_elements_and_screenshot(browser, fixture_url):
    tab = await browser.new_tab(fixture_url)
    tab_id = tab['tab_id']
    await browser.interact(tab_id, 'fill', {'selector': '#name'}, '배포 테스트', {})
    await browser.interact(tab_id, 'click', {'role': 'button', 'name': '저장'}, None, {})
    assert '배포 테스트' in (await browser.snapshot(tab_id))['text']
    await browser.interact(tab_id, 'click', {'selector': '#late'}, None, {})
    assert 'late done' in (await browser.snapshot(tab_id))['text']
    await browser.interact(tab_id, 'select', {'selector': '#choice'}, 'b', {})
    await browser.interact(tab_id, 'press', {'selector': '#name'}, 'Control+A', {})
    await browser.interact(tab_id, 'scroll', {}, None, {'x': 0, 'y': 400})
    capture = await browser.screenshot(tab_id)
    assert Image.open(io.BytesIO(capture.data)).width > 100
    assert any('fixture diagnostic' in item['text'] for item in await browser.console_errors(tab_id))
    assert any(t['tab_id'] == tab_id for t in await browser.tabs())
    await browser.close_tab(tab_id)
    from windows_computer_mcp.models import ToolFailure
    with pytest.raises(ToolFailure, match='Unknown tab'):
        await browser.snapshot(tab_id)


@pytest.mark.browser
async def test_browser_rejects_unbounded_execution_and_file_urls(browser, fixture_url):
    from windows_computer_mcp.models import ToolFailure
    with pytest.raises(ToolFailure):
        await browser.new_tab('file:///C:/Windows/win.ini')
    tab_id = (await browser.new_tab(fixture_url))['tab_id']
    with pytest.raises(ToolFailure):
        await browser.interact(tab_id, 'evaluate', {}, '1+1', {})
    with pytest.raises(ToolFailure):
        await browser.interact(tab_id, 'click', {}, None, {})


def test_capture_reports_scale_for_large_multimonitor_image():
    from windows_computer_mcp.capture import bounded_image
    result = bounded_image(Image.new('RGB', (4000, 2000), 'blue'), {'left': -1920, 'top': 0})
    picture = Image.open(io.BytesIO(result.data))
    assert picture.width < 4000
    assert result.metadata['original_width'] == 4000
    assert result.metadata['left'] == -1920
    assert result.metadata['scale_x'] == picture.width / 4000


async def test_hung_renderer_observation_times_out_and_releases_global_lock(browser, tmp_path):
    from windows_computer_mcp.server import ToolRunner
    browser.settings = replace(browser.settings, action_timeout=1)
    tab = await browser.new_tab('about:blank')
    page = browser._page(tab['tab_id'])
    await page.evaluate('() => {setTimeout(() => {while (true) {}}, 10)}')
    await asyncio.sleep(.1)
    runner = ToolRunner(tmp_path / 'audit.jsonl')
    try:
        for name, call in [('snapshot', lambda: browser.snapshot(tab['tab_id'])), ('tabs', browser.tabs)]:
            result = await asyncio.wait_for(runner.run(name, call), 3)
            assert result.isError
            assert json.loads(result.content[0].text)['error'] == 'BROWSER_TIMEOUT'
        async def status():
            return {'ok': True}
        assert not (await asyncio.wait_for(runner.run('status', status), 1)).isError
    finally:
        runner.close()
