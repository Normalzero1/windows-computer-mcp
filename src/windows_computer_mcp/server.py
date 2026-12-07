"""Typed MCP tools; shared serialization and payload-free audit records."""
import asyncio
import base64
from contextlib import asynccontextmanager
import json
import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path
import time
from typing import Literal

from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings
from mcp.types import CallToolResult, TextContent, ImageContent
from playwright.async_api import Error as BrowserError, TimeoutError as BrowserTimeout
from starlette.applications import Starlette
from starlette.responses import JSONResponse
from starlette.routing import Mount, Route

from . import __version__
from .browser import BrowserController
from .config import load_token
from .desktop import DesktopController
from .models import ImageResult, ToolFailure
from .security import AccessMiddleware, audit_peer
from .control import actor, AGENT_GUIDE


class ToolRunner:
    def __init__(self, audit_path: Path, leases=None, recover=None):
        self.lock = asyncio.Lock()
        self.leases, self.recover = leases, recover
        self.allowed = lambda: True
        self.identity = actor.get
        self.peer = audit_peer.get
        audit_path.parent.mkdir(parents=True, exist_ok=True)
        self.logger = logging.Logger('windows-computer-mcp.audit')
        self.handler = RotatingFileHandler(audit_path, maxBytes=5 * 1024 * 1024, backupCount=3, encoding='utf-8')
        self.logger.addHandler(self.handler)

    async def run(self, name, operation):
        start, status = time.monotonic(), 'cancelled'
        guarded = self.leases is not None and name not in ('server_status', 'control_status', 'control_acquire', 'control_release')
        identity, epoch = self.identity(), None
        try:
            if guarded:
                epoch = self.leases.ticket(identity)
            async with self.lock:
                if not self.allowed():
                    raise ToolFailure('ACCESS_REVOKED', 'Connection no longer permitted; reconnect after administrator approval')
                if guarded:
                    self.leases.validate(identity, epoch)
                    self.leases.active += 1
                try:
                    async with asyncio.timeout(45):
                        result = await operation()
                except (TimeoutError, asyncio.CancelledError):
                    if guarded:
                        self.leases.revoke('OPERATION_INTERRUPTED')
                        try:
                            async with asyncio.timeout(10):
                                await self.recover()
                        except BaseException:
                            self.leases.fault = True
                    raise
                finally:
                    if guarded:
                        self.leases.active -= 1
                if guarded:
                    self.leases.validate(identity, epoch)
                    self.leases.last_activity = self.leases.clock()
            status = 'ok'
            if isinstance(result, ImageResult):
                return CallToolResult(content=[TextContent(type='text', text=json.dumps(result.metadata)),
                    ImageContent(type='image', mimeType=result.mime_type, data=base64.b64encode(result.data).decode())])
            return CallToolResult(content=[TextContent(type='text', text=json.dumps(result, ensure_ascii=False))])
        except ToolFailure as error:
            status = error.code
            return CallToolResult(isError=True, content=[TextContent(type='text', text=json.dumps(error.as_dict()))])
        except BrowserTimeout:
            status = 'BROWSER_TIMEOUT'
            return self.error(status, 'Browser action timed out; observe state before deciding whether to retry', True)
        except BrowserError:
            status = 'BROWSER_ERROR'
            return self.error(status, 'Browser operation failed; refresh tabs and inspect the target', True)
        except Exception:
            status = 'INTERNAL_ERROR'
            return self.error(status, 'Operation failed; check local runtime readiness', True)
        finally:
            self.logger.info(json.dumps({'timestamp': time.time(), 'peer': self.peer(), 'tool': name,
                                         'status': status, 'duration_ms': round((time.monotonic() - start) * 1000)}))

    @staticmethod
    def error(code, message, unknown=False):
        return CallToolResult(isError=True, content=[TextContent(type='text', text=json.dumps(ToolFailure(code, message, unknown).as_dict()))])

    def close(self):
        self.handler.close()


def create_app(settings):
    browser, desktop = BrowserController(settings), DesktopController(settings)
    from .runtime import ManagedRuntime
    runtime = ManagedRuntime(settings) if settings.managed else None
    async def recover():
        await desktop.close()
        await browser.close()
    runner = ToolRunner(settings.data_dir.parent / 'logs' / 'audit.jsonl', runtime.leases if runtime else None, recover)
    authorities = settings.authorities
    mcp = FastMCP(settings.server_name, host=settings.bind_address, port=settings.port,
        instructions=AGENT_GUIDE if runtime else None,
        stateless_http=not settings.managed, json_response=True, max_request_body_size=settings.max_body_bytes,
        session_idle_timeout=max(3600, settings.idle_minutes * 60 + 120),
        transport_security=TransportSecuritySettings(allowed_hosts=authorities,
            allowed_origins=[settings.scheme + '://' + a for a in authorities]))

    def request_scope():
        return mcp.get_context().request_context.request.scope

    def current_identity():
        return request_scope().get('control_actor')

    # Stateful SDK tasks outlive individual ASGI requests; use per-message
    # request metadata, never the context captured by initialize.
    if runtime:
        runner.identity = current_identity
        runner.peer = lambda: request_scope().get('audit_peer', 'unknown')
        runner.allowed = lambda: runtime.allows_peer(runner.peer()) and (current_identity()[0] != 'legacy' or runner.peer() in runtime.settings.allowed_client_ips)

    if runtime:
        @mcp.tool(structured_output=False)
        async def control_status() -> dict:
            """Check availability and whether this session owns control. No desktop content is returned. Do not poll repeatedly."""
            return runtime.leases.status(current_identity())

        @mcp.tool(structured_output=False)
        async def control_acquire() -> CallToolResult:
            """Lock this computer for this MCP session before ANY desktop/browser observation or input. Proceed only when owned_by_you is true. If IN_USE/OFF, stop and report unavailability. Call control_release when done or waiting for user input."""
            try:
                result = runtime.leases.acquire(current_identity())
                runtime.store.acquired(current_identity()[0])
                return CallToolResult(content=[TextContent(type='text', text=json.dumps(result))])
            except ToolFailure as e:
                return runner.error(e.code, str(e))

        @mcp.tool(structured_output=False)
        async def control_release() -> dict:
            """Unlock this computer for the next Agent when finished, cancelled, or waiting for user input. Releases only your own control; does not undo actions or log off Windows."""
            return runtime.leases.release(current_identity())

    @mcp.tool(structured_output=False)
    async def server_status() -> CallToolResult:
        """Report server version and interactive desktop availability without input."""
        async def status():
            if runtime and runtime.leases.owner != current_identity():
                return {'version': __version__, 'control': runtime.leases.status(current_identity())}
            return {'version': __version__, 'desktop': await desktop.call('status', {}),
                    'headless_browser': settings.headless, 'allowed_app_ids': sorted(settings.allowed_apps)}
        return await runner.run('server_status', status)

    @mcp.tool(structured_output=False)
    async def browser_tabs() -> CallToolResult:
        """List tabs in the server's dedicated Chromium profile (starts it if needed)."""
        return await runner.run('browser_tabs', browser.tabs)

    @mcp.tool(structured_output=False)
    async def browser_new_tab(url: str = 'about:blank') -> CallToolResult:
        """Open an HTTP(S) URL in a new dedicated tab."""
        return await runner.run('browser_new_tab', lambda: browser.new_tab(url))

    @mcp.tool(structured_output=False)
    async def browser_navigate(tab_id: str, url: str) -> CallToolResult:
        """Navigate an existing tab to an HTTP(S) URL."""
        return await runner.run('browser_navigate', lambda: browser.navigate(tab_id, url))

    @mcp.tool(structured_output=False)
    async def browser_close_tab(tab_id: str) -> CallToolResult:
        """Close one managed tab."""
        return await runner.run('browser_close_tab', lambda: browser.close_tab(tab_id))

    @mcp.tool(structured_output=False)
    async def browser_snapshot(tab_id: str) -> CallToolResult:
        """Observe visible text and element attributes; password values are redacted."""
        return await runner.run('browser_snapshot', lambda: browser.snapshot(tab_id))

    @mcp.tool(structured_output=False)
    async def browser_screenshot(tab_id: str) -> CallToolResult:
        """Capture viewport PNG with scale metadata."""
        return await runner.run('browser_screenshot', lambda: browser.screenshot(tab_id))

    @mcp.tool(structured_output=False)
    async def browser_console_errors(tab_id: str) -> CallToolResult:
        """Read up to 100 recent page errors and console warnings/errors."""
        return await runner.run('browser_console_errors', lambda: browser.console_errors(tab_id))

    @mcp.tool(structured_output=False)
    async def browser_click(tab_id: str, selector: str | None = None, role: str | None = None, name: str | None = None) -> CallToolResult:
        """Click a unique CSS selector OR exact accessible role/name."""
        return await runner.run('browser_click', lambda: browser.interact(tab_id, 'click', dict(selector=selector, role=role, name=name)))

    @mcp.tool(structured_output=False)
    async def browser_fill(tab_id: str, text: str, selector: str | None = None, role: str | None = None, name: str | None = None) -> CallToolResult:
        """Replace the value of an input; use a selector OR exact role/name."""
        return await runner.run('browser_fill', lambda: browser.interact(tab_id, 'fill', dict(selector=selector, role=role, name=name), text))

    @mcp.tool(structured_output=False)
    async def browser_select(tab_id: str, value: str, selector: str) -> CallToolResult:
        """Select a native select option by value."""
        return await runner.run('browser_select', lambda: browser.interact(tab_id, 'select', {'selector': selector}, value))

    @mcp.tool(structured_output=False)
    async def browser_press(tab_id: str, keys: str, selector: str) -> CallToolResult:
        """Press a Playwright key chord on a unique element, e.g. Control+Enter."""
        return await runner.run('browser_press', lambda: browser.interact(tab_id, 'press', {'selector': selector}, keys))

    @mcp.tool(structured_output=False)
    async def browser_scroll(tab_id: str, x: int = 0, y: int = 500) -> CallToolResult:
        """Scroll by up to 10000 pixels per axis."""
        return await runner.run('browser_scroll', lambda: browser.interact(tab_id, 'scroll', {}, options=dict(x=x, y=y)))

    @mcp.tool(structured_output=False)
    async def desktop_list_windows() -> CallToolResult:
        """List visible windows with their current handles, PIDs and rectangles."""
        return await runner.run('desktop_list_windows', lambda: desktop.call('list_windows', {}))

    @mcp.tool(structured_output=False)
    async def desktop_inspect(handle: int) -> CallToolResult:
        """Inspect UIA tree; returned element IDs replace previous IDs and expire after 120s."""
        return await runner.run('desktop_inspect', lambda: desktop.call('inspect', dict(handle=handle)))

    @mcp.tool(structured_output=False)
    async def desktop_focus(handle: int) -> CallToolResult:
        """Activate a window and verify foreground focus."""
        return await runner.run('desktop_focus', lambda: desktop.call('focus', dict(handle=handle)))

    @mcp.tool(structured_output=False)
    async def desktop_click(element_id: str | None = None, x: int | None = None, y: int | None = None,
                            button: Literal['left', 'right', 'middle'] = 'left', double: bool = False) -> CallToolResult:
        """Click a fresh element ID OR physical virtual-desktop coordinates (not scaled screenshot coordinates)."""
        return await runner.run('desktop_click', lambda: desktop.call('click', dict(element_id=element_id, x=x, y=y, button=button, double=double)))

    @mcp.tool(structured_output=False)
    async def desktop_type_text(element_id: str, text: str, clear: bool = True) -> CallToolResult:
        """Type Unicode text into a fresh inspected element, optionally replacing its value."""
        return await runner.run('desktop_type_text', lambda: desktop.call('type_text', dict(element_id=element_id, text=text, clear=clear)))

    @mcp.tool(structured_output=False)
    async def desktop_press_keys(handle: int, keys: str) -> CallToolResult:
        """Press CTRL/ALT/SHIFT plus one key, e.g. CTRL+S. WIN chords are unsupported."""
        return await runner.run('desktop_press_keys', lambda: desktop.call('press_keys', dict(handle=handle, keys=keys)))

    @mcp.tool(structured_output=False)
    async def desktop_scroll(handle: int, amount: int, x: int | None = None, y: int | None = None) -> CallToolResult:
        """Scroll a focused window by up to 100 wheel notches, optionally at a physical point."""
        return await runner.run('desktop_scroll', lambda: desktop.call('scroll', dict(handle=handle, amount=amount, x=x, y=y)))

    @mcp.tool(structured_output=False)
    async def desktop_screenshot(handle: int | None = None) -> CallToolResult:
        """Capture virtual desktop or window. Return origin and scale to map image pixels to input coordinates."""
        return await runner.run('desktop_screenshot', lambda: desktop.call('screenshot', dict(handle=handle)))

    @mcp.tool(structured_output=False)
    async def desktop_launch_app(app_id: str) -> CallToolResult:
        """Launch only a named app configured by the server owner, with fixed executable/arguments."""
        return await runner.run('desktop_launch_app', lambda: desktop.call('launch_app', dict(app_id=app_id)))

    http_app = mcp.streamable_http_app()

    @asynccontextmanager
    async def lifespan(app):
        timer = asyncio.create_task(runtime.tick()) if runtime else None
        try:
            async with mcp.session_manager.run():
                yield
        finally:
            if timer:
                timer.cancel()
                await asyncio.gather(timer, return_exceptions=True)
            try:
                await desktop.close()
            finally:
                await browser.close()
                runner.close()
                if runtime:
                    runtime.store.close()

    async def health(request):
        return JSONResponse({'ok': True, 'version': __version__})

    routes = [Route('/health', health)]
    if runtime:
        routes += [Route('/enrollment', runtime.enroll, methods=['POST']), Route('/enrollment/ack', runtime.enroll, methods=['POST'])]
        from .oauth import PUBLIC_PATHS
        for path in sorted(PUBLIC_PATHS):
            methods=['POST'] if path in ('/oauth/register','/oauth/token') else ['GET','POST'] if path=='/connect' else ['GET']
            routes.append(Route(path,runtime.oauth.handle,methods=methods))
    app = Starlette(routes=[*routes, Mount('/', http_app)], lifespan=lifespan)
    return AccessMiddleware(app, settings, load_token(settings.token_file), runtime)
