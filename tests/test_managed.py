import asyncio
from contextlib import AsyncExitStack
from dataclasses import replace
import json
import secrets
import socket

import httpx
import pytest
import uvicorn
from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client

from windows_computer_mcp.admin import LocalAdmin
from windows_computer_mcp.config import Settings
from windows_computer_mcp.enrollment import EnrollmentStore
from windows_computer_mcp.server import create_app


def test_enrollment_once_preset_expiry_and_revocation(tmp_path):
    now = [1000.0]
    store = EnrollmentStore(tmp_path/'db', clock=lambda: now[0], seal=lambda x:x.encode(), unseal=lambda x:x.decode())
    secret = secrets.token_urlsafe(32)
    store.preset('192.168.1.20', 'PC')
    issued = store.request(secret, 'untrusted name', '192.168.1.20')
    assert issued['state'] == 'pending'  # Legacy IP presets no longer bypass approval.
    store.approve(issued['request_id'])
    issued = store.poll(secret, '192.168.1.20')
    assert store.authenticate(issued['token']) == issued['client_id']
    assert store.request(secret, 'PC', '192.168.1.20')['token'] == issued['token']
    store.acknowledge(secret, '192.168.1.20')
    assert 'token' not in store.poll(secret, '192.168.1.20')
    store.deny(issued['client_id'])
    assert store.authenticate(issued['token']) is None
    secret2 = secrets.token_urlsafe(32)
    pending = store.request(secret2, 'PC2', '192.168.1.21')
    store.approve(pending['request_id'], once=True)
    once = store.poll(secret2, '192.168.1.21')
    store.acquired(once['client_id'])
    now[0] += 601
    assert store.authenticate(once['token'])
    store.ended(once['client_id'])
    assert store.authenticate(once['token']) is None
    store.close()


async def test_admin_requires_launch_origin_session_and_csrf(tmp_path):
    token_file = tmp_path/'token'
    token_file.write_text('a'*43)
    config = tmp_path/'config.json'
    settings = Settings('127.0.0.1', ('127.0.0.1',), token_file, tmp_path/'data', managed=True)
    app = create_app(settings)
    admin = LocalAdmin(app.runtime, config, 8766)
    url = admin.launch_url()
    secret = url.split('#launch=')[1]
    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=admin, client=('127.0.0.1',1234)), base_url=admin.origin) as c:
            assert (await c.get('/api/status')).status_code == 401
            assert (await c.post('/api/claim', json={'launch':secret})).status_code == 403
            h = {'Origin': admin.origin}
            response = await c.post('/api/claim', headers=h, json={'launch':secret})
            assert response.status_code == 200
            assert (await c.post('/api/claim', headers=h, json={'launch':secret})).status_code == 401
            assert (await c.post('/api/action', headers=h, json={'action':'open','value':True})).status_code == 403
            h['X-CSRF-Token'] = response.json()['csrf']
            assert (await c.post('/api/action', headers=h, json={'action':'open','value':True})).status_code == 200
            assert (await c.get('/api/status')).json()['control']['state'] == 'AVAILABLE'
            assert (await c.post('/api/action', headers={**h,'Origin':'http://evil.example'}, json={'action':'kick'})).status_code == 403
            assert (await c.get('/', headers={'Host':'evil.example'})).status_code == 403
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=admin, client=('192.168.1.1',1)),base_url=admin.origin) as c:
            assert (await c.get('/')).status_code == 403
    finally:
        app.runtime.store.close()


async def test_real_stateful_sessions_own_control_not_ip(tmp_path, monkeypatch):
    from windows_computer_mcp.desktop import DesktopController
    async def fake_call(self, operation, arguments):
        return {'operation': operation, 'private': 'desktop-content'}
    monkeypatch.setattr(DesktopController, 'call', fake_call)
    token = 'a'*43
    token_file = tmp_path/'token'
    token_file.write_text(token)
    sock = socket.socket()
    sock.bind(('127.0.0.1',0))
    port = sock.getsockname()[1]
    settings = Settings('127.0.0.1', ('127.0.0.1',), token_file, tmp_path/'data', port=port, managed=True)
    app = create_app(settings)
    server = uvicorn.Server(uvicorn.Config(app, proxy_headers=False, log_level='error'))
    task = asyncio.create_task(server.serve(sockets=[sock]))
    try:
        for _ in range(200):
            if server.started: break
            await asyncio.sleep(.01)
        assert server.started
        url = f'http://127.0.0.1:{port}/mcp'
        async with AsyncExitStack() as stack:
            sessions = []
            for _ in range(2):
                read, write, get_id = await stack.enter_async_context(streamablehttp_client(url, headers={'Authorization':'Bearer '+token}))
                c = await stack.enter_async_context(ClientSession(read,write))
                initialized = await c.initialize()
                assert 'control_acquire' in initialized.instructions
                assert 'control_release' in initialized.instructions
                assert 'unnecessary calls' in initialized.instructions
                sessions.append((c,get_id()))
            a, b = sessions[0][0], sessions[1][0]
            assert sessions[0][1] != sessions[1][1]
            assert (await a.call_tool('desktop_list_windows')).isError
            app.runtime.leases.set_open(True)
            assert not (await a.call_tool('control_acquire')).isError
            assert (await b.call_tool('control_acquire')).isError
            assert not (await a.call_tool('desktop_list_windows')).isError
            assert (await b.call_tool('desktop_list_windows')).isError
            assert 'desktop-content' not in (await b.call_tool('server_status')).model_dump_json()
            for name in ('control_acquire', 'control_status', 'server_status', 'control_release'):
                response = (await b.call_tool(name)).model_dump_json()
                assert 'idle_minutes' not in response
                assert 'remaining_seconds' not in response
                assert 'IDLE_EXPIRED' not in response
            assert app.runtime.leases.owner is not None  # Another session cannot unlock the owner.
            await a.call_tool('control_release')
            assert not (await b.call_tool('control_acquire')).isError
            app.runtime.leases.set_open(False)
            assert (await b.call_tool('desktop_list_windows')).isError
    finally:
        server.should_exit = True
        await asyncio.wait_for(task,20)
        sock.close()
