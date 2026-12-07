"""HTTP connector for clients that require TLS for their native OAuth transport.

The Agent uses stdio. This process owns browser enrollment, Windows credential
storage and HTTP transport. No passwords or bearer values enter Agent config.
"""
import asyncio
import base64
import hashlib
import json
import secrets
import time
import webbrowser
from contextlib import asynccontextmanager
from urllib.parse import urlencode

import httpx
import uvicorn
from starlette.applications import Starlette
from starlette.responses import HTMLResponse, Response
from starlette.routing import Route

from .client import Credentials, validate_url


class HttpCredential(httpx.Auth):
    def __init__(self, url, credentials=None):
        self.url = validate_url(url)
        self.base = self.url.removesuffix('/mcp')
        self.key = hashlib.sha256(self.url.encode()).hexdigest()
        self.target = 'WindowsComputerMCP/OAuth/' + self.key
        self.credentials = credentials or Credentials()
        self.lock = asyncio.Lock()

    def read(self):
        value = self.credentials.read(self.target)
        return json.loads(value) if value else None

    def save(self, result, client_id):
        value = {key: result[key] for key in ('access_token', 'refresh_token')}
        value.update(client_id=client_id, expires_at=time.time()+result['expires_in'])
        self.credentials.write(self.target, json.dumps(value))
        return value

    @asynccontextmanager
    async def refresh_guard(self):
        # Shared credential + rotating refresh token: serialize across Agent
        # processes as well as tasks, then re-read the latest stored value.
        import win32event
        import win32api
        handle = win32event.CreateMutex(None, False, 'Local\\WcmOAuth-'+self.key)
        acquired = False
        try:
            async with asyncio.timeout(20):
                while not acquired:
                    result = win32event.WaitForSingleObject(handle, 0)
                    acquired = result in (0, 0x80)
                    if not acquired:
                        await asyncio.sleep(.05)
            yield
        finally:
            if acquired:
                win32event.ReleaseMutex(handle)
            win32api.CloseHandle(handle)

    async def token(self):
        async with self.lock:
            value = self.read()
            if not value:
                raise ValueError('새 닉네임으로 연결 신청이 필요합니다.')
            if value['expires_at'] > time.time()+60:
                return value['access_token']
            async with self.refresh_guard():
                value = self.read()
                if value['expires_at'] <= time.time()+60:
                    async with httpx.AsyncClient(trust_env=False, timeout=10) as http:
                        response = await http.post(self.base+'/oauth/token', data={
                            'grant_type':'refresh_token', 'client_id':value['client_id'],
                            'refresh_token':value['refresh_token'], 'resource':self.url})
                        if response.status_code != 200:
                            raise ValueError('인증이 만료되거나 폐기되었습니다. 새 닉네임으로 신청하세요.')
                        value = self.save(response.json(), value['client_id'])
                return value['access_token']

    async def async_auth_flow(self, request):
        request.headers['Authorization'] = 'Bearer ' + await self.token()
        yield request  # Never replay a desktop action after a transport failure.

    async def health(self):
        async with httpx.AsyncClient(auth=self, trust_env=False, timeout=5) as http:
            response = await http.get(self.base+'/health')
            response.raise_for_status()


class BrowserLogin:
    def __init__(self, credential, opener=webbrowser.open):
        self.credential, self.opener = credential, opener
        self.url = None
        self.state = 'NOT_CONNECTED'
        self.message = 'connection_start로 닉네임 신청 화면을 여세요.'
        self.task = None

    async def start(self):
        if self.task and not self.task.done():
            return
        self.url = None
        self.state, self.message = 'STARTING', '인증 화면을 준비하고 있습니다.'
        self.task = asyncio.create_task(self.run())
        for _ in range(100):
            if self.url or self.task.done():
                break
            await asyncio.sleep(.02)

    async def run(self):
        from .manager import listener
        sock = listener('127.0.0.1', 0)
        state = secrets.token_urlsafe(32)
        path = '/callback/' + secrets.token_hex(16)
        redirect = f'http://127.0.0.1:{sock.getsockname()[1]}' + path
        code = asyncio.get_running_loop().create_future()
        async def callback(request):
            if request.headers.get('host') != f'127.0.0.1:{sock.getsockname()[1]}' or not secrets.compare_digest(request.query_params.get('state', ''), state):
                return Response(status_code=403)
            value = request.query_params.get('code', '')
            if not value or len(value) > 256 or code.done():
                return Response(status_code=400)
            code.set_result(value)
            return HTMLResponse('<!doctype html><meta charset="utf-8"><title>MCP 연결</title><h1>승인을 확인했습니다.</h1><p>AI로 돌아가 연결 상태를 확인하세요. 이 창은 닫아도 됩니다.</p>', headers={'Cache-Control':'no-store','Referrer-Policy':'no-referrer'})
        server = uvicorn.Server(uvicorn.Config(Starlette(routes=[Route(path, callback)]),
            log_level='error', access_log=False, proxy_headers=False))
        task = asyncio.create_task(server.serve(sockets=[sock]))
        try:
            async with asyncio.timeout(600):
                async with httpx.AsyncClient(trust_env=False, follow_redirects=False, timeout=15) as http:
                    registered = await http.post(self.credential.base+'/oauth/register', json={
                        'redirect_uris':[redirect], 'token_endpoint_auth_method':'none'})
                    registered.raise_for_status()
                    client = registered.json()['client_id']
                    verifier = secrets.token_urlsafe(32)
                    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b'=').decode()
                    while not server.started:
                        if task.done():
                            raise ValueError('로컬 인증 수신기를 시작하지 못했습니다.')
                        await asyncio.sleep(.02)
                    self.url = self.credential.base+'/oauth/authorize?'+urlencode({
                        'client_id':client,'redirect_uri':redirect,'response_type':'code','state':state,
                        'code_challenge':challenge,'code_challenge_method':'S256','resource':self.credential.url,'scope':'computer'})
                    self.state, self.message = 'APPROVAL_PENDING', '브라우저에서 닉네임을 신청하고 서버 관리자의 승인을 기다리세요.'
                    await asyncio.to_thread(self.opener, self.url)
                    auth_code = await code
                    response = await http.post(self.credential.base+'/oauth/token', data={
                        'grant_type':'authorization_code','code':auth_code,'code_verifier':verifier,
                        'client_id':client,'redirect_uri':redirect,'resource':self.credential.url})
                    response.raise_for_status()
                    async with self.credential.lock:
                        async with self.credential.refresh_guard():
                            self.credential.save(response.json(), client)
                    self.state, self.message = 'AUTHORIZED', '승인 완료. 원격 연결을 준비합니다.'
        except asyncio.CancelledError:
            raise
        except Exception:
            self.state, self.message = 'ERROR', '신청 만료·접속 범위·서버 상태·Windows 자격 증명 저장소를 확인하고 다시 신청하세요.'
        finally:
            self.url = None
            server.should_exit = True
            await task
            sock.close()

    def status(self):
        value = {'state': self.state, 'message': self.message}
        if self.url:
            value['authorization_url'] = self.url
        return value


@asynccontextmanager
async def authenticated_connection(credential):
    from mcp import ClientSession
    from mcp.client.streamable_http import streamable_http_client
    async with httpx.AsyncClient(auth=credential, trust_env=False, follow_redirects=False,
            timeout=httpx.Timeout(30, read=65)) as http:
        async with streamable_http_client(credential.url, http_client=http) as (read, write, _):
            async with ClientSession(read, write) as remote:
                await remote.initialize()
                yield remote


async def run_url(url, credential=None, login_factory=BrowserLogin):
    from mcp.server.lowlevel import Server
    from mcp.types import CallToolResult, TextContent, Tool
    from .bridge import process_stdio
    from .control import AGENT_GUIDE
    credential = credential or HttpCredential(url)
    login = login_factory(credential)
    remote = None
    client_session = None
    stopping = asyncio.Event()
    disconnect = asyncio.Event()
    started = asyncio.Event()
    server = Server('windows-computer-connector', instructions=AGENT_GUIDE + '\nIf not connected, call connection_start to open the human approval page. Ask the user to finish approval; do not repeatedly poll. After approval, call connection_status and refresh the tool list. Do not collect Windows passwords or tokens.')

    async def connect_loop():
        nonlocal remote
        try:
            try:
                saved = credential.read()
            except Exception:
                saved = None
            if not saved:
                started.set()
                while login.state != 'AUTHORIZED':
                    if stopping.is_set(): return
                    await asyncio.sleep(.2)
            async with authenticated_connection(credential) as active:
                remote = active
                login.state, login.message = 'CONNECTED', '연결됨. control_acquire로 사용권을 얻은 뒤 작업하세요.'
                started.set()
                if client_session:
                    await client_session.send_tool_list_changed()
                await disconnect.wait()
                try:
                    async with asyncio.timeout(2):
                        await active.call_tool('control_release')
                except BaseException:
                    pass
        except asyncio.CancelledError:
            raise
        except Exception:
            login.state, login.message = 'ERROR', '연결 또는 인증이 유효하지 않습니다. connection_start로 새 신청을 시작하거나 MCP를 다시 연결하세요.'
            started.set()
        finally:
            remote = None

    worker = asyncio.create_task(connect_loop())
    bootstrap = [Tool(name='connection_start', description='Open the browser nickname enrollment page for human approval. No tokens or Windows password are needed.',inputSchema={'type':'object','properties':{},'additionalProperties':False}),
                 Tool(name='connection_status', description='Check registration readiness once after the human finishes approval. This does not acquire control.',inputSchema={'type':'object','properties':{},'additionalProperties':False})]
    @server.list_tools()
    async def list_tools():
        nonlocal client_session
        client_session = server.request_context.session
        return bootstrap + ((await remote.list_tools()).tools if remote else [])

    @server.call_tool()
    async def call_tool(name, arguments):
        nonlocal worker, client_session
        client_session = server.request_context.session
        if name in ('connection_start', 'connection_status'):
            if name == 'connection_start' and remote is None:
                if disconnect.is_set():
                    await asyncio.gather(worker, return_exceptions=True)
                    disconnect.clear()
                await login.start()
                if worker.done():
                    # Retry starts from the browser approval, not the revoked
                    # stored credential, and never repeats a remote operation.
                    async def reconnect():
                        while login.state not in ('AUTHORIZED','ERROR'):
                            await asyncio.sleep(.2)
                        if login.state == 'AUTHORIZED': await connect_loop()
                    worker = asyncio.create_task(reconnect())
            return CallToolResult(content=[TextContent(type='text', text=json.dumps(login.status(), ensure_ascii=False))])
        if not remote:
            return CallToolResult(isError=True,content=[TextContent(type='text',text='CONNECTION_REQUIRED: use connection_start, then wait for human approval.')])
        try:
            # A revoked credential produces HTTP 401, not an MCP response.
            # Detect it before dispatch so the Agent does not wait for its
            # pending JSON-RPC timeout. Health does not touch the control lease.
            await credential.health()
        except (httpx.HTTPError, ValueError):
            disconnect.set()
            login.state, login.message = 'ERROR', '서버에 접근할 수 없거나 등록이 폐기되었습니다. 서버 상태를 확인한 뒤 MCP를 다시 연결하세요.'
            return CallToolResult(isError=True,content=[TextContent(type='text',text='CONNECTION_UNAVAILABLE: no remote action was dispatched. Check server access and reconnect.')])
        try:
            async with asyncio.timeout(60):
                return await remote.call_tool(name, arguments)
        except Exception:
            return CallToolResult(isError=True,content=[TextContent(type='text',text='REMOTE_CALL_FAILED: outcome may be unknown. Do not replay input; reconnect and observe state.')])
    try:
        async with asyncio.timeout(5):
            await started.wait()
    except TimeoutError:
        pass
    try:
        async with process_stdio() as (read, write):
            await server.run(read, write, server.create_initialization_options())
    finally:
        stopping.set()
        disconnect.set()
        if login.task and not login.task.done(): login.task.cancel()
        if login.task: await asyncio.gather(login.task, return_exceptions=True)
        try:
            async with asyncio.timeout(5): await worker
        except (TimeoutError, asyncio.CancelledError):
            worker.cancel()
            await asyncio.gather(worker, return_exceptions=True)
