import asyncio
from contextlib import AsyncExitStack
import json
import os
from pathlib import Path
import re
import socket
import sys
import time

import httpx
import psutil
import uvicorn
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from windows_computer_mcp.config import Settings
from windows_computer_mcp.server import create_app


async def test_stdio_browser_enrollment_refresh_and_shared_credential_sessions(tmp_path):
    ip=next(a.address for rows in psutil.net_if_addrs().values() for a in rows if a.family==socket.AF_INET and not a.address.startswith('127.'))
    sock=socket.socket();sock.bind((ip,0))
    token=tmp_path/'token';token.write_text('z'*43)
    app=create_app(Settings(ip,(ip,),token,tmp_path/'data',port=sock.getsockname()[1],managed=True,enrollment_networks=(ip+'/32',)))
    app.runtime.leases.set_open(True)
    server=uvicorn.Server(uvicorn.Config(app,proxy_headers=False,access_log=False,log_level='error'))
    task=asyncio.create_task(server.serve(sockets=[sock]))
    url=f'http://{ip}:{sock.getsockname()[1]}/mcp'
    vault=tmp_path/'test-only-vault.json'
    child=tmp_path/'connector-test.py'
    child.write_text('''import asyncio,json,sys
from pathlib import Path
from windows_computer_mcp.client import save_json
from windows_computer_mcp.connector import HttpCredential,BrowserLogin,run_url
class Vault:
 def read(self,key):return Path(sys.argv[2]).read_text('utf-8') if Path(sys.argv[2]).exists() else None
 def write(self,key,value):save_json(Path(sys.argv[2]),json.loads(value))
asyncio.run(run_url(sys.argv[1],HttpCredential(sys.argv[1],Vault()),lambda c:BrowserLogin(c,opener=lambda url:None)))
''','utf-8')
    params=StdioServerParameters(command=sys.executable,args=[str(child),url,str(vault)],env={**os.environ,'PYTHONUTF8':'1','PYTHONPATH':str(Path(__file__).parents[1]/'src')})
    try:
        for _ in range(200):
            if server.started:break
            await asyncio.sleep(.01)
        assert server.started
        async with AsyncExitStack() as stack:
            read,write=await stack.enter_async_context(stdio_client(params))
            a=await stack.enter_async_context(ClientSession(read,write));await a.initialize()
            assert {t.name for t in (await a.list_tools()).tools}=={'connection_start','connection_status'}
            result=await a.call_tool('connection_start')
            status=json.loads(result.content[0].text)
            assert status['state']=='APPROVAL_PENDING',status
            async with httpx.AsyncClient(trust_env=False,follow_redirects=True) as browser:
                page=await browser.get(status['authorization_url'])
                assert page.status_code==200
                csrf=re.search('id="csrf" value="([^"]+)"',page.text)[1]
                response=await browser.post(str(page.url),headers={'Origin':url.removesuffix('/mcp'),'X-CSRF-Token':csrf},json={'name':'stdio-browser-client'})
                assert response.status_code==200
                rid=app.runtime.store.snapshot()['requests'][0]['id'];app.runtime.store.approve(rid)
                approved=(await browser.get(str(page.url).replace('/connect?','/connect/status?'))).json()
                assert (await browser.get(approved['redirect'])).status_code==200
            for _ in range(100):
                state=json.loads((await a.call_tool('connection_status')).content[0].text)
                if state['state']=='CONNECTED':break
                await asyncio.sleep(.1)
            assert state['state']=='CONNECTED',state
            assert 'control_acquire' in {t.name for t in (await a.list_tools()).tools}
            assert not (await a.call_tool('control_acquire')).isError
            read2,write2=await stack.enter_async_context(stdio_client(params))
            b=await stack.enter_async_context(ClientSession(read2,write2));await b.initialize()
            assert 'control_acquire' in {t.name for t in (await b.list_tools()).tools}
            assert (await b.call_tool('control_acquire')).isError
            # Both processes share a rotating credential, never a control lease.
            stored=json.loads(vault.read_text('utf-8'));stored['expires_at']=time.time()-1
            vault.write_text(json.dumps(stored),'utf-8')
            future=time.time()+901;app.runtime.store.clock=lambda:future
            replies=await asyncio.gather(a.call_tool('server_status'),b.call_tool('server_status'))
            assert not any(r.isError for r in replies)
            assert not (await a.call_tool('control_release')).isError
            assert not (await b.call_tool('control_acquire')).isError
            assert not (await b.call_tool('control_release')).isError
            app.runtime.revoke_client(rid)
            assert (await b.call_tool('server_status')).isError
    finally:
        server.should_exit=True
        await asyncio.wait_for(task,20)
        sock.close()
