"""A dedicated automation profile; no attachment to users' existing browsers."""
from collections import deque
import asyncio
import io
from urllib.parse import urlsplit
import uuid

from PIL import Image
from playwright.async_api import async_playwright

from .capture import bounded_image
from .config import Settings
from .models import ToolFailure


class BrowserController:
    def __init__(self, settings: Settings):
        self.settings = settings
        self._playwright = None
        self._context = None
        self._pages = {}
        self._logs = {}

    def _register(self, page):
        for key, existing in self._pages.items():
            if existing is page:
                return key
        key = uuid.uuid4().hex[:12]
        self._pages[key] = page
        errors = self._logs[key] = deque(maxlen=100)
        page.on('pageerror', lambda error: errors.append({'type': 'pageerror', 'text': str(error)[:2048]}))
        page.on('console', lambda msg: errors.append({'type': msg.type, 'text': msg.text[:2048]})
                if msg.type in ('error', 'warning') else None)
        return key

    async def start(self):
        if self._context is None:
            profile = self.settings.data_dir / 'browser-profile'
            profile.mkdir(parents=True, exist_ok=True)
            self._playwright = await async_playwright().start()
            try:
                self._context = await self._playwright.chromium.launch_persistent_context(
                    str(profile), headless=self.settings.headless, viewport={'width': 1280, 'height': 800},
                    accept_downloads=False, timeout=30000)
                self._context.set_default_timeout(self.settings.action_timeout * 1000)
                self._context.set_default_navigation_timeout(30000)
                self._context.on('page', self._register)
                for page in self._context.pages:
                    self._register(page)
            except BaseException:
                await self._playwright.stop()
                self._playwright = None
                raise
        return {'ok': True, 'headless': self.settings.headless}

    def _page(self, tab_id):
        page = self._pages.get(tab_id)
        if page is None or page.is_closed():
            raise ToolFailure('TAB_NOT_FOUND', 'Unknown tab; call browser_tabs again')
        return page

    async def _observe(self, operation):
        # Playwright action timeouts do not cover evaluate/title on a hung renderer.
        try:
            async with asyncio.timeout(self.settings.action_timeout):
                return await operation()
        except TimeoutError:
            raise ToolFailure('BROWSER_TIMEOUT', 'Browser observation timed out; inspect another tab or close the hung tab') from None

    @staticmethod
    def _url(url):
        if url == 'about:blank':
            return url
        parts = urlsplit(url)
        if parts.scheme not in ('http', 'https') or not parts.hostname or parts.username or parts.password:
            raise ToolFailure('INVALID_URL', 'Use an HTTP(S) URL without embedded credentials')
        return url

    async def tabs(self):
        await self.start()
        async def titles():
            return [{'tab_id': key, 'url': page.url, 'title': await page.title()}
                    for key, page in list(self._pages.items()) if not page.is_closed()]
        return await self._observe(titles)

    async def new_tab(self, url='about:blank'):
        self._url(url)
        await self.start()
        page = await self._context.new_page()
        tab_id = self._register(page)
        try:
            return await self.navigate(tab_id, url)
        except BaseException:
            await page.close()
            self._pages.pop(tab_id, None)
            self._logs.pop(tab_id, None)
            raise

    async def navigate(self, tab_id, url):
        self._url(url)
        page = self._page(tab_id)
        response = await page.goto(url, wait_until='domcontentloaded')
        return {'ok': True, 'tab_id': tab_id, 'url': page.url, 'title': await self._observe(page.title),
                'status': response.status if response else None}

    async def close_tab(self, tab_id):
        await self._page(tab_id).close()
        self._pages.pop(tab_id, None)
        self._logs.pop(tab_id, None)
        return {'ok': True}

    async def snapshot(self, tab_id):
        page = self._page(tab_id)
        result = await self._observe(lambda: page.evaluate('''() => {
          const all = [...document.querySelectorAll('button,input,textarea,select,a,[role],[aria-label]')];
          const visible = all.filter(e => e.getClientRects().length);
          return {text: (document.body?.innerText || '').slice(0, 32768),
            elements: visible.slice(0, 500).map(e => ({tag:e.tagName.toLowerCase(),
              id:e.id,role:e.getAttribute('role'),name:(e.getAttribute('aria-label') || e.innerText || e.placeholder || '').slice(0,256),
              type:e.type || null,value:e.type === 'password' ? '[redacted]' : (e.value || '').slice(0,256)})),
            truncated:visible.length > 500 || (document.body?.innerText.length || 0)>32768};
        }'''))
        # Ensure the complete UTF-8 result has a predictable upper bound.
        import json
        while len(json.dumps(result, ensure_ascii=False).encode()) > 65536:
            result['truncated'] = True
            if result['elements']:
                result['elements'].pop()
            else:
                result['text'] = result['text'][:len(result['text']) // 2]
        return dict(result, tab_id=tab_id, url=page.url)

    async def screenshot(self, tab_id):
        raw = await self._page(tab_id).screenshot(full_page=False, timeout=15000)
        return bounded_image(Image.open(io.BytesIO(raw)), {'tab_id': tab_id, 'left': 0, 'top': 0})

    async def console_errors(self, tab_id):
        self._page(tab_id)
        return list(self._logs[tab_id])

    async def interact(self, tab_id, action, locator, value=None, options=None):
        page = self._page(tab_id)
        options = options or {}
        if action not in ('click', 'fill', 'select', 'press', 'scroll'):
            raise ToolFailure('INVALID_ACTION', 'Unsupported browser action')
        if action == 'scroll':
            x, y = options.get('x', 0), options.get('y', 0)
            if any(type(v) not in (int, float) or not -10000 <= v <= 10000 for v in (x, y)):
                raise ToolFailure('INVALID_ARGUMENT', 'Scroll delta is out of range')
            await page.mouse.wheel(x, y)
        else:
            if locator.get('selector') and not locator.get('role'):
                target = page.locator(locator['selector'])
            elif locator.get('role') and locator.get('name') and not locator.get('selector'):
                target = page.get_by_role(locator['role'], name=locator['name'], exact=True)
            else:
                raise ToolFailure('INVALID_LOCATOR', 'Supply a selector OR an exact role/name pair')
            if action == 'click':
                await target.click()
            elif action in ('fill', 'select', 'press'):
                if not isinstance(value, str) or len(value) > 16384:
                    raise ToolFailure('INVALID_ARGUMENT', 'Supply a string up to 16384 characters')
                if action == 'fill':
                    await target.fill(value)
                elif action == 'select':
                    await target.select_option(value)
                else:
                    await target.press(value)
        return {'ok': True, 'tab_id': tab_id, 'action': action}

    async def close(self):
        try:
            if self._context:
                await self._context.close()
        finally:
            if self._playwright:
                await self._playwright.stop()
            self._context = self._playwright = None
            self._pages.clear()
            self._logs.clear()
