import asyncio
from contextlib import AsyncExitStack
import json
import os
from pathlib import Path
import socket
import sys

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
import uvicorn

from windows_computer_mcp.config import Settings
from windows_computer_mcp.server import create_app


async def test_stdio_preserves_process_streams(monkeypatch):
    import io
    from windows_computer_mcp.bridge import unavailable
    stdin = io.TextIOWrapper(io.BytesIO(), encoding='utf-8')
    stdout = io.TextIOWrapper(io.BytesIO(), encoding='utf-8')
    with monkeypatch.context() as patch:
        patch.setattr(sys, 'stdin', stdin)
        patch.setattr(sys, 'stdout', stdout)
        await unavailable('No profile')
        assert not stdin.closed
        assert not stdout.closed
        stdout.flush()


async def test_stdio_bridge_to_real_http_server(tmp_path):
    token_file = tmp_path/'token'
    token_file.write_text('a'*43)
    sock=socket.socket()
    sock.bind(('127.0.0.1',0))
    port=sock.getsockname()[1]
    app=create_app(Settings('127.0.0.1',('127.0.0.1',),token_file,tmp_path/'data',port=port,managed=True))
    app.runtime.leases.set_open(True)
    server=uvicorn.Server(uvicorn.Config(app,log_level='error',proxy_headers=False))
    task=asyncio.create_task(server.serve(sockets=[sock]))
    profile=tmp_path/'profile.json'
    profile.write_text(json.dumps({'target':'test-only','url':f'http://127.0.0.1:{port}/mcp'}))
    # A test-only process substitutes the inaccessible Windows vault. The
    # product has no environment-token fallback or test credential path.
    code="import asyncio,sys; from pathlib import Path; from windows_computer_mcp.client import Credentials; Credentials.read=lambda self,target:Path(sys.argv[2]).read_text(); from windows_computer_mcp.bridge import run; asyncio.run(run(sys.argv[1]))"
    try:
        for _ in range(200):
            if server.started:break
            await asyncio.sleep(.01)
        assert server.started
        env={**os.environ,'PYTHONPATH':str(Path(__file__).resolve().parents[1]/'src')}
        params=StdioServerParameters(command=sys.executable,args=['-c',code,str(profile),str(token_file)],env=env)
        async with stdio_client(params) as (read,write):
            async with ClientSession(read,write) as client:
                initialized = await client.initialize()
                assert 'control_acquire' in initialized.instructions
                assert 'control_release' in initialized.instructions
                assert 'unnecessary calls' in initialized.instructions
                assert 'control_acquire' in {t.name for t in (await client.list_tools()).tools}
                assert not (await client.call_tool('control_acquire')).isError
                assert app.runtime.leases.owner
                assert not (await client.call_tool('control_release')).isError
                assert app.runtime.leases.owner is None
    finally:
        server.should_exit=True
        await asyncio.wait_for(task,20)
        sock.close()
