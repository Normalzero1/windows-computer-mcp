import asyncio
import os
from pathlib import Path
import webbrowser

import httpx
import uvicorn
from starlette.responses import JSONResponse

from .admin import LocalAdmin
from .client import ClientProfiles
from .manager import listener
from .rdp_keeper import SessionKeepers


class ClientAdmin(LocalAdmin):
    def __init__(self, profiles, port, sessions_only=False):
        super().__init__(profiles, profiles.root/'unused', port)
        self.assets = Path(__file__).parent/'client_web'
        self.keepers = SessionKeepers(profiles.root,credentials=profiles.credentials)
        self.sessions_only = sessions_only

    def public_config(self):
        return {'sessions':self.keepers.snapshot(), 'sessions_only':self.sessions_only}

    def tls_status(self):
        return {'enabled': False}

    def restart_required(self, saved=None):
        # Client profiles and FHD keepers have no server listener settings.
        return False

    async def handle(self, request):
        try:
            return await super().handle(request)
        except (httpx.HTTPError, TimeoutError, ExceptionGroup):
            return JSONResponse({'error':'연결 확인에 실패했습니다. 서버 주소·승인 상태·방화벽을 확인하세요.'}, status_code=502)

    async def action(self, data):
        kind = data['action']
        if kind == 'session_create':
            return self.keepers.configure(data['name'],data['host'],data['username'],data.get('domain',''),data['password'],data.get('port',3389))
        if kind == 'session_start':
            return self.keepers.start(data['id'])
        if kind == 'session_stop':
            return self.keepers.signal(data['id'],'stop')
        if kind == 'session_show':
            return self.keepers.signal(data['id'],'show')
        if kind == 'session_autostart':
            return self.keepers.autostart(data['id'],data['enabled'])
        if kind == 'session_delete':
            return self.keepers.delete(data['id'])
        if self.sessions_only and kind != 'stop':
            raise ValueError('FHD 세션 도우미는 MCP 등록을 처리하지 않습니다.')
        if kind == 'create':
            pid = self.runtime.create(data['name'],data['url'])
            result = await self.runtime.poll(pid)
            return dict(result,id=pid)
        if kind == 'poll':
            return await self.runtime.poll(data['id'])
        if kind == 'verify':
            return await self.runtime.verify(data['id'])
        if kind == 'register':
            return await self.runtime.register(data['id'],data['agent'],data['name'])
        if kind == 'stop':
            self.runtime.stop_requested=True
            return {'ok':True}
        raise ValueError('Unknown action')


async def serve(root=None, startup_check=False, sessions_only=False):
    root = Path(root or Path(os.environ['LOCALAPPDATA'])/'WindowsComputerMCP'/'client')
    profiles = ClientProfiles(root)
    sock = listener('127.0.0.1',0)
    app = ClientAdmin(profiles,sock.getsockname()[1],sessions_only=sessions_only)
    server = uvicorn.Server(uvicorn.Config(app,access_log=False,proxy_headers=False,log_level='warning'))
    task = asyncio.create_task(server.serve(sockets=[sock]))
    try:
        for _ in range(200):
            if server.started:break
            if task.done():
                await task
                raise RuntimeError('Client manager startup failed')
            await asyncio.sleep(.05)
        else:
            raise RuntimeError('Client manager startup timed out')
        if startup_check:
            launch = app.launch_url().split('#launch=')[1]
            async with httpx.AsyncClient(base_url=app.origin, trust_env=False) as probe:
                response = await probe.post('/api/claim', headers={'Origin': app.origin}, json={'launch': launch})
                response.raise_for_status()
                response = await probe.get('/api/status')
                response.raise_for_status()
                assert 'profiles' in response.json()
            return
        await asyncio.to_thread(webbrowser.open,app.launch_url())
        while not profiles.stop_requested and not task.done():
            await asyncio.sleep(.25)
    finally:
        server.should_exit=True
        await task
        sock.close()
