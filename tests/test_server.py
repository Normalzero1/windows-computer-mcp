import asyncio
import json
import socket
from dataclasses import replace

import httpx
import pytest
import uvicorn
from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client

from windows_computer_mcp.config import Settings
from windows_computer_mcp.models import ImageResult, ToolFailure
from windows_computer_mcp.server import create_app, ToolRunner


async def test_runner_serialization_errors_and_cancellation(tmp_path):
    runner = ToolRunner(tmp_path / 'audit.jsonl')
    active = peak = 0
    async def operation():
        nonlocal active, peak
        active += 1
        peak = max(peak, active)
        try:
            await asyncio.sleep(.02)
            return {'ok': True}
        finally:
            active -= 1
    await asyncio.gather(*(runner.run('test', operation) for _ in range(4)))
    assert peak == 1
    task = asyncio.create_task(runner.run('cancel', operation))
    await asyncio.sleep(.005)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert not (await runner.run('after', operation)).isError
    async def failure():
        raise ToolFailure('TEST_ERROR', 'safe message')
    assert json.loads((await runner.run('failure', failure)).content[0].text)['error'] == 'TEST_ERROR'
    async def secret_failure():
        raise RuntimeError('secret input must not be logged')
    result = await runner.run('failure', secret_failure)
    assert result.isError and 'secret input' not in result.model_dump_json()
    assert 'secret input' not in (tmp_path / 'audit.jsonl').read_text()


async def test_real_sdk_transport_tools_images_and_access(tmp_path):
    token = 'a' * 43
    token_file = tmp_path / 'token'
    token_file.write_text(token)
    sock = socket.socket()
    sock.bind(('127.0.0.1', 0))
    port = sock.getsockname()[1]
    settings = Settings('127.0.0.1', ('127.0.0.1',), token_file, tmp_path / 'data', port=port, headless=True)
    app = create_app(settings)
    server = uvicorn.Server(uvicorn.Config(app, log_level='error', proxy_headers=False))
    task = asyncio.create_task(server.serve(sockets=[sock]))
    try:
        for _ in range(200):
            if server.started:
                break
            await asyncio.sleep(.01)
        assert server.started
        url = f'http://127.0.0.1:{port}/mcp'
        async with httpx.AsyncClient() as client:
            assert (await client.get(url)).status_code == 401
            assert (await client.get(url, headers={'Authorization': 'Bearer wrong'})).status_code == 401
        async with streamablehttp_client(url, headers={'Authorization': f'Bearer {token}'}) as (read, write, _):
            async with ClientSession(read, write) as client:
                await client.initialize()
                names = {t.name for t in (await client.list_tools()).tools}
                assert {'browser_fill', 'desktop_inspect', 'server_status'} <= names
                assert not any('shell' in n or 'registry' in n or 'evaluate' in n for n in names)
                status = await client.call_tool('server_status')
                assert not status.isError
                assert 'input_desktop_available' in json.loads(status.content[0].text)['desktop']
                result = await client.call_tool('browser_new_tab', {'url': 'about:blank'})
                assert not result.isError
                tab = json.loads(result.content[0].text)['tab_id']
                shot = await client.call_tool('browser_screenshot', {'tab_id': tab})
                assert shot.content[1].type == 'image' and shot.content[1].mimeType == 'image/png'
                failure = await client.call_tool('browser_snapshot', {'tab_id': 'missing'})
                assert failure.isError and json.loads(failure.content[0].text)['error'] == 'TAB_NOT_FOUND'
        audit = [json.loads(line) for line in (tmp_path / 'logs/audit.jsonl').read_text().splitlines()]
        assert audit and all(row['peer'] == '127.0.0.1' for row in audit)
    finally:
        server.should_exit = True
        await asyncio.wait_for(task, 20)
        sock.close()
