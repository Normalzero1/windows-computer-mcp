import asyncio
import socket
from dataclasses import asdict
import json

import pytest
import uvicorn
from playwright.async_api import async_playwright

from windows_computer_mcp.admin import LocalAdmin
from windows_computer_mcp.config import Settings
from windows_computer_mcp.server import create_app


@pytest.mark.browser
async def test_https_instructions_and_live_range_save(tmp_path, monkeypatch):
    token=tmp_path/'token'; token.write_text('a'*43)
    settings=Settings('100.101.0.10',('100.101.0.10',),token,tmp_path/'data',managed=True,
                      tls_hostname='test.tailnet.ts.net')
    monkeypatch.setattr('windows_computer_mcp.admin.local_addresses',lambda:[{'address':'100.101.0.10','adapter':'Tailscale'}])
    config=tmp_path/'config.json'
    raw=asdict(settings); raw['tls_pem_file']=str(tmp_path/'tls.pem')
    config.write_text(json.dumps(raw,default=str))
    app=create_app(settings)
    sock=socket.socket(); sock.bind(('127.0.0.1',0))
    admin=LocalAdmin(app.runtime,config,sock.getsockname()[1])
    server=uvicorn.Server(uvicorn.Config(admin,log_level='error',proxy_headers=False))
    task=asyncio.create_task(server.serve(sockets=[sock]))
    try:
        for _ in range(200):
            if server.started: break
            await asyncio.sleep(.01)
        async with async_playwright() as pw:
            browser=await pw.chromium.launch(headless=True)
            page=await browser.new_page(viewport={'width':1280,'height':1100})
            await page.goto(admin.launch_url())
            await page.locator('[data-action=instructions]').click()
            dialog=page.get_by_role('dialog')
            assert 'mcp_oauth_credentials_store = "file"' in await dialog.inner_text()
            assert '첫 [섹션]보다 앞' in await dialog.inner_text()
            await dialog.get_by_role('button',name='닫기').click()
            await page.get_by_role('button',name='서버 설정',exact=True).click()
            assert await page.locator('[data-action=restart]').count()==0
            await page.get_by_label('접속 허용 범위 (IP/CIDR, 쉼표 구분)').fill('0.0.0.0/0')
            await page.get_by_role('button',name='설정 저장',exact=True).click()
            await page.get_by_text('저장했습니다. 재시작 없이 적용되었습니다.',exact=True).wait_for()
            assert app.runtime.enrollment_open
            assert app.runtime.settings.enrollment_networks==('0.0.0.0/0',)
            assert await page.locator('[data-action=restart]').count()==0
            await page.reload()
            await page.get_by_label('접속 허용 범위 (IP/CIDR, 쉼표 구분)').wait_for()
            assert await page.locator('[data-action=restart]').count()==0
            await page.get_by_label('포트',exact=True).fill('9876')
            await page.get_by_role('button',name='설정 저장',exact=True).click()
            await page.locator('[data-action=restart]').wait_for()
            assert app.runtime.settings.port==8765
            await page.screenshot(path=str(tmp_path/'settings-pending.png'),full_page=True)
            await browser.close()
    finally:
        server.should_exit=True
        await task
        app.runtime.store.close()
        sock.close()


@pytest.mark.browser
async def test_real_browser_management_flow_and_screenshot(tmp_path, monkeypatch):
    token = tmp_path/'token'
    token.write_text('a'*43)
    settings = Settings('192.168.0.10',('192.168.0.10',),token,tmp_path/'data',managed=True,server_name='DEMO-SERVER')
    monkeypatch.setattr('windows_computer_mcp.admin.local_addresses',lambda:[{'address':'192.168.0.10','adapter':'LAN'},{'address':'100.101.0.11','adapter':'Tailscale'}])
    config = tmp_path/'config.json'
    config.write_text(json.dumps(asdict(settings),default=str))
    app = create_app(settings)
    # Tests substitute only OS credential sealing, unavailable in the sandbox logon.
    app.runtime.store.seal = lambda value:value.encode()
    app.runtime.store.unseal = lambda value:value.decode()
    app.runtime.store.request('x'*43,'개발 PC','192.168.0.20')
    sock = socket.socket()
    sock.bind(('127.0.0.1',0))
    admin = LocalAdmin(app.runtime,config,sock.getsockname()[1])
    server = uvicorn.Server(uvicorn.Config(admin,log_level='error',proxy_headers=False))
    task = asyncio.create_task(server.serve(sockets=[sock]))
    try:
        for _ in range(200):
            if server.started:break
            await asyncio.sleep(.01)
        assert server.started
        async with async_playwright() as pw:
            browser = await pw.chromium.launch(headless=True)
            page = await browser.new_page(viewport={'width':1280,'height':1100},device_scale_factor=1)
            errors=[]
            page.on('pageerror',lambda error:errors.append(str(error)))
            await page.goto(admin.launch_url())
            await page.get_by_role('heading',name='서버 개요').wait_for()
            assert '#launch=' not in page.url
            await page.get_by_role('switch',name='원격 사용 허용').click()
            await page.locator('[data-action=open][aria-checked=true]').wait_for()
            assert app.runtime.leases.open
            await page.get_by_role('button',name='승인',exact=True).click()
            await page.get_by_text('등록을 승인했습니다.',exact=True).wait_for()
            assert app.runtime.store.snapshot()['clients'][0]['name']=='개발 PC'
            await page.get_by_role('button',name='서버 설정',exact=True).click()
            lan=page.get_by_role('checkbox',name='192.168.0.10 · LAN',exact=True)
            vpn=page.get_by_role('checkbox',name='100.101.0.11 · Tailscale',exact=True)
            assert await lan.is_checked()
            assert not await vpn.is_checked()
            await lan.uncheck()
            await page.get_by_role('button',name='설정 저장',exact=True).click()
            await page.get_by_text('수신 주소를 1개 이상, 최대 9개 선택하세요.',exact=True).wait_for()
            await lan.check()
            await vpn.check()
            await page.get_by_role('button',name='주소 새로고침').click()
            assert await vpn.is_checked()
            await page.get_by_label('접속 허용 범위 (IP/CIDR, 쉼표 구분)').fill('192.168.0.0/24')
            await page.get_by_role('button',name='설정 저장',exact=True).click()
            await page.get_by_text('저장했습니다.',exact=False).wait_for()
            saved=json.loads(config.read_text('utf-8'))
            assert saved['additional_bind_addresses']==['100.101.0.11']
            assert saved['enrollment_networks']==['192.168.0.0/24']
            assert app.runtime.settings.enrollment_networks == ('192.168.0.0/24',)
            await page.reload()
            await vpn.wait_for()
            assert await vpn.is_checked()
            await page.screenshot(path=str(tmp_path/'manager.png'),full_page=True)
            assert not errors
            await browser.close()
    finally:
        server.should_exit=True
        await task
        app.runtime.store.close()
        sock.close()
