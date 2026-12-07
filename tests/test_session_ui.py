import asyncio
import json
import socket
import pytest
import uvicorn
from playwright.async_api import async_playwright, expect
from windows_computer_mcp.client import ClientProfiles
from windows_computer_mcp.client_manager import ClientAdmin
from test_rdp_keeper import MemoryCredentials


@pytest.mark.browser
async def test_session_manager_browser_flow(tmp_path,monkeypatch):
    monkeypatch.setenv('APPDATA',str(tmp_path/'appdata'))
    profiles=ClientProfiles(tmp_path/'client',credentials=MemoryCredentials())
    sock=socket.socket(); sock.bind(('127.0.0.1',0))
    app=ClientAdmin(profiles,sock.getsockname()[1]); launched=[]
    app.keepers.launch=launched.append
    server=uvicorn.Server(uvicorn.Config(app,log_level='error',proxy_headers=False))
    task=asyncio.create_task(server.serve(sockets=[sock]))
    try:
        for _ in range(200):
            if server.started:break
            await asyncio.sleep(.01)
        assert server.started
        async with async_playwright() as pw:
            browser=await pw.chromium.launch(headless=True)
            page=await browser.new_page(viewport={'width':1280,'height':1100})
            errors=[]; page.on('pageerror',lambda error:errors.append(str(error)))
            await page.goto(app.launch_url())
            form=page.locator('#sessionCreate')
            for key,value in dict(name='개발 서버',host='192.0.2.20',username='testuser',domain='TEST',password='test-only-password').items():
                await form.locator('[name='+key+']').fill(value)
            await form.get_by_role('button',name='세션 계정 저장').click()
            await page.get_by_role('button',name='시작 / 재시도',exact=True).wait_for()
            assert await form.locator('[name=password]').input_value()==''
            assert 'test-only-password' not in await page.content()
            await page.get_by_role('button',name='시작 / 재시도',exact=True).click()
            await expect(page.locator('#notice')).to_contain_text('1920×1080')
            assert len(launched)==1
            path=launched[0]
            import time
            path.with_suffix('.status').write_text(json.dumps({'state':'CONNECTED_FHD','message':'FHD RDP 세션 유지 중','run_id':'test-run','updated':time.time(),'width':1920,'height':1080}))
            await page.locator('#sessions .label').filter(has_text='개발 서버 · FHD RDP 연결됨').wait_for()
            await page.screenshot(path=str(tmp_path/'session-keeper.png'),full_page=True)
            await page.get_by_role('button',name='중지',exact=True).click()
            await expect(page.locator('#notice')).to_contain_text('요청을 전달')
            assert json.loads(path.with_suffix('.stop').read_text())['run_id']=='test-run'
            assert not errors
            await browser.close()
    finally:
        server.should_exit=True
        await task
        sock.close()
