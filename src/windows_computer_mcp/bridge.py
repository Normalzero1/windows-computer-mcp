"""One stdio process maps to one authenticated remote MCP session."""
import asyncio
from contextlib import asynccontextmanager
import json
from pathlib import Path
import sys

import anyio

from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client
from mcp.server.lowlevel import Server
from mcp.server.stdio import stdio_server
from mcp.types import CallToolResult, TextContent, Tool

from .client import Credentials, remote_connection
from .control import AGENT_GUIDE


@asynccontextmanager
async def process_stdio():
    # Reuse the process streams. SDK-created TextIOWrappers otherwise own and
    # close their shared buffers on collection, breaking the frozen bootloader's
    # final stdout flush. Reconfigure in place for Windows UTF-8 transport.
    sys.stdin.reconfigure(encoding='utf-8', errors='replace')
    sys.stdout.reconfigure(encoding='utf-8')
    async with stdio_server(stdin=anyio.wrap_file(sys.stdin),
                            stdout=anyio.wrap_file(sys.stdout)) as streams:
        yield streams


async def proxy(remote):
    server = Server('windows-computer-bridge', instructions=AGENT_GUIDE)
    @server.list_tools()
    async def list_tools():
        return (await remote.list_tools()).tools
    @server.call_tool()
    async def call_tool(name, arguments):
        # No implicit acquisition and no replay after uncertain outcomes.
        try:
            async with asyncio.timeout(60):
                return await remote.call_tool(name, arguments)
        except Exception:
            return CallToolResult(isError=True, content=[TextContent(type='text', text=json.dumps({
                'error':'REMOTE_CALL_FAILED','message':'Connection or authorization changed. Do not repeat input blindly; reconnect and observe state.', 'outcome_unknown':True}))])
    async with process_stdio() as (read,write):
        await server.run(read,write,server.create_initialization_options())


async def unavailable(message):
    server = Server('windows-computer-bridge')
    @server.list_tools()
    async def list_tools():
        return [Tool(name='connection_status',description='Explain why the computer connection is not ready',inputSchema={'type':'object','properties':{}})]
    @server.call_tool()
    async def call_tool(name, arguments):
        return CallToolResult(isError=True,content=[TextContent(type='text',text=message)])
    async with process_stdio() as (read,write):
        await server.run(read,write,server.create_initialization_options())


async def run(profile_path):
    try:
        profile = json.loads(Path(profile_path).read_text('utf-8'))
        token = Credentials().read(profile['target'])
    except Exception:
        return await unavailable('Profile or Windows credential is unavailable. Open the client registration manager.')
    if not token:
        return await unavailable('APPROVAL_PENDING: finish approval in the client registration manager, then reconnect MCP.')
    # Exceptions after stdio starts must terminate the transport, not initialize
    # a second server on the same streams or replay an interrupted operation.
    async with remote_connection(profile['url'],token) as remote:
        try:
            await proxy(remote)
        finally:
            try:
                async with asyncio.timeout(2):
                    await remote.call_tool('control_release')
            except BaseException:
                pass
