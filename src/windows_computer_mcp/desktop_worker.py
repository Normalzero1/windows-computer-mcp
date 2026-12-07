"""Windows API work remains on one COM-initialized worker process/thread."""
import base64
import json
import subprocess
import time
import uuid

from .capture import bounded_image
from .models import ToolFailure, ImageResult
from .session import desktop_status, enable_dpi_awareness


def validate_point(x, y, bounds):
    left, top, width, height = bounds
    if type(x) is not int or type(y) is not int or not (left <= x < left + width and top <= y < top + height):
        raise ToolFailure('INVALID_COORDINATE', 'Point is outside the virtual desktop')
    return x, y


class DesktopWorker:
    def __init__(self, settings):
        self.settings = settings
        self.elements = {}

    def require_desktop(self):
        status = desktop_status()
        if not status['input_desktop_available']:
            raise ToolFailure('DESKTOP_UNAVAILABLE', 'An active, unlocked user desktop is required')
        return status

    @staticmethod
    def window(handle):
        from pywinauto import Desktop
        if type(handle) is not int or handle <= 0:
            raise ToolFailure('INVALID_WINDOW', 'Supply a window handle from list_windows')
        try:
            return Desktop(backend='uia').window(handle=handle).wrapper_object()
        except Exception:
            raise ToolFailure('WINDOW_NOT_FOUND', 'Window no longer exists or is inaccessible') from None

    def element(self, element_id):
        entry = self.elements.get(element_id)
        if not entry or time.monotonic() - entry[0] > 120:
            raise ToolFailure('STALE_ELEMENT', 'Inspect the window again for a fresh element ID')
        return entry[1]

    def list_windows(self):
        self.require_desktop()
        from pywinauto import Desktop
        import win32gui
        active = win32gui.GetForegroundWindow()
        windows = []
        for w in Desktop(backend='win32').windows(visible_only=True):
            try:
                r = w.rectangle()
                windows.append({'handle': w.handle, 'pid': w.process_id(), 'title': w.window_text()[:512],
                    'active': w.handle == active, 'rectangle': [r.left, r.top, r.right, r.bottom]})
            except Exception:
                continue
            if len(windows) >= 200:
                break
        return {'windows': windows}

    def inspect(self, handle):
        self.require_desktop()
        root = self.window(handle)
        self.elements.clear()
        queue, result = [(root, 0)], []
        while queue and len(result) < 500:
            w, depth = queue.pop(0)
            try:
                info = w.element_info
                ref = uuid.uuid4().hex[:16]
                rect = w.rectangle()
                item = {'element_id': ref, 'depth': depth, 'name': info.name[:512],
                    'control_type': info.control_type, 'automation_id': info.automation_id,
                    'rectangle': [rect.left, rect.top, rect.right, rect.bottom]}
                try:
                    item['value'] = '[redacted]' if info.element.CurrentIsPassword else str(w.get_value())[:4096]
                except Exception:
                    pass
                result.append(item)
                self.elements[ref] = (time.monotonic(), w)
                if depth < 5:
                    queue.extend((child, depth + 1) for child in w.children()[:500 - len(result)])
            except Exception:
                continue
        return {'handle': handle, 'elements': result, 'truncated': bool(queue)}

    def focus(self, handle):
        self.require_desktop()
        w = self.window(handle)
        if w.is_minimized():
            w.restore()
        import win32gui
        top_handle = w.top_level_parent().handle
        # UIA SetFocus affects keyboard focus but does not necessarily activate a window.
        try:
            win32gui.SetForegroundWindow(top_handle)
        except Exception:
            pass
        w.set_focus()
        until = time.monotonic() + 1.0
        while win32gui.GetForegroundWindow() != top_handle and time.monotonic() < until:
            time.sleep(0.02)
        if win32gui.GetForegroundWindow() != top_handle:
            raise ToolFailure('FOCUS_FAILED', 'Windows did not grant foreground focus')
        return {'ok': True, 'handle': handle}

    def click(self, element_id=None, x=None, y=None, button='left', double=False):
        status = self.require_desktop()
        if button not in ('left', 'right', 'middle') or type(double) is not bool:
            raise ToolFailure('INVALID_ARGUMENT', 'Invalid click arguments')
        if element_id:
            if x is not None or y is not None:
                raise ToolFailure('INVALID_ARGUMENT', 'Use an element OR coordinates')
            target = self.element(element_id)
            self.focus(target.top_level_parent().handle)
            target.click_input(button=button, double=double)
        else:
            from pywinauto import mouse
            point = validate_point(x, y, status['screen_bounds'])
            (mouse.double_click if double else mouse.click)(button=button, coords=point)
        return {'ok': True}

    def type_text(self, element_id, text, clear=True):
        self.require_desktop()
        if not isinstance(text, str) or len(text) > 16384 or type(clear) is not bool:
            raise ToolFailure('INVALID_ARGUMENT', 'Text must be a string up to 16384 characters')
        target = self.element(element_id)
        self.focus(target.top_level_parent().handle)
        target.set_focus()
        if clear and hasattr(target, 'set_edit_text'):
            target.set_edit_text(text)
        else:
            from pywinauto.keyboard import send_keys
            if clear:
                send_keys('^a{BACKSPACE}')
            # Escape SendKeys grammar so text never becomes a key chord.
            escaped = ''.join('{' + c + '}' if c in '+^%~{}()' else c for c in text)
            send_keys(escaped, with_spaces=True, with_tabs=True, with_newlines=True, vk_packet=True, pause=0.001)
        return {'ok': True}

    def press_keys(self, handle, keys):
        self.focus(handle)
        if not isinstance(keys, str) or not 1 <= len(keys) <= 128:
            raise ToolFailure('INVALID_ARGUMENT', 'Supply a key chord up to 128 characters')
        # Small, explicit vocabulary; no arbitrary SendKeys repetitions.
        mapping = {'CTRL': '^', 'ALT': '%', 'SHIFT': '+', 'WIN': '{LWIN}',
                   'ENTER': '{ENTER}', 'TAB': '{TAB}', 'ESC': '{ESC}', 'BACKSPACE': '{BACKSPACE}',
                   'DELETE': '{DELETE}', 'UP': '{UP}', 'DOWN': '{DOWN}', 'LEFT': '{LEFT}',
                   'RIGHT': '{RIGHT}', 'HOME': '{HOME}', 'END': '{END}', 'SPACE': '{SPACE}'}
        parts = keys.upper().split('+')
        if not 1 <= len(parts) <= 4 or any(p not in mapping and not (len(p) == 1 and p.isalnum()) and not (p.startswith('F') and p[1:].isdigit() and 1 <= int(p[1:]) <= 12) for p in parts):
            raise ToolFailure('INVALID_ARGUMENT', 'Unsupported key chord')
        if 'WIN' in parts:
            raise ToolFailure('INVALID_ARGUMENT', 'Windows-key chords are not supported in this version')
        if any(p not in ('CTRL', 'ALT', 'SHIFT') for p in parts[:-1]) or parts[-1] in ('CTRL', 'ALT', 'SHIFT'):
            raise ToolFailure('INVALID_ARGUMENT', 'Use modifiers followed by one key')
        encoded = ''.join(mapping.get(p, '{' + p + '}' if p.startswith('F') and len(p) > 1 else p.lower()) for p in parts)
        from pywinauto.keyboard import send_keys
        send_keys(encoded, pause=0.01)
        return {'ok': True}

    def scroll(self, handle, amount, x=None, y=None):
        status = self.require_desktop()
        self.focus(handle)
        if type(amount) is not int or not -100 <= amount <= 100:
            raise ToolFailure('INVALID_ARGUMENT', 'Scroll amount must be between -100 and 100')
        from pywinauto import mouse
        if x is None and y is None:
            r = self.window(handle).rectangle()
            x, y = (r.left + r.right) // 2, (r.top + r.bottom) // 2
        mouse.scroll(coords=validate_point(x, y, status['screen_bounds']), wheel_dist=amount)
        return {'ok': True}

    def screenshot(self, handle=None):
        status = self.require_desktop()
        from PIL import ImageGrab
        if handle:
            self.focus(handle)
            r = self.window(handle).rectangle()
            image = ImageGrab.grab(bbox=(r.left, r.top, r.right, r.bottom), all_screens=True)
            left, top = r.left, r.top
        else:
            image = ImageGrab.grab(all_screens=True)
            left, top = status['screen_bounds'][:2]
        return bounded_image(image, {'left': left, 'top': top, 'handle': handle,
                                    'coordinate_space': 'physical virtual-desktop pixels'})

    def launch_app(self, app_id):
        app = self.settings.allowed_apps.get(app_id)
        if app is None:
            raise ToolFailure('APP_NOT_ALLOWED', 'App ID is not registered in server configuration')
        self.require_desktop()
        process = subprocess.Popen([app['executable'], *app.get('args', [])], cwd=app.get('cwd'), shell=False)
        return {'ok': True, 'pid': process.pid, 'app_id': app_id}

    def dispatch(self, operation, arguments):
        handlers = {name: getattr(self, name) for name in ('list_windows','inspect','focus','click','type_text','press_keys','scroll','screenshot','launch_app')}
        if operation == 'status':
            return desktop_status()
        if operation not in handlers:
            raise ToolFailure('INVALID_OPERATION', 'Unsupported desktop operation')
        return handlers[operation](**arguments)


def worker_main(pipe, settings):
    enable_dpi_awareness()
    import pythoncom
    pythoncom.CoInitializeEx(pythoncom.COINIT_APARTMENTTHREADED)
    worker = DesktopWorker(settings)
    try:
        while True:
            try:
                request = json.loads(pipe.recv_bytes(1024 * 1024))
            except (EOFError, OSError):
                break
            request_id = request.get('id')
            try:
                result = worker.dispatch(request['operation'], request['arguments'])
                if isinstance(result, ImageResult):
                    result = {'_image': True, 'data': base64.b64encode(result.data).decode(),
                              'mime_type': result.mime_type, 'metadata': result.metadata}
                response = {'id': request_id, 'result': result}
            except ToolFailure as error:
                response = {'id': request_id, 'error': error.as_dict()}
            except (TypeError, ValueError):
                response = {'id': request_id, 'error': ToolFailure('INVALID_ARGUMENT', 'Invalid desktop arguments').as_dict()}
            except Exception:
                response = {'id': request_id, 'error': ToolFailure('DESKTOP_ERROR', 'Windows API operation failed; refresh observation and check permissions', True).as_dict()}
            pipe.send_bytes(json.dumps(response, ensure_ascii=False).encode())
    finally:
        pythoncom.CoUninitialize()
        pipe.close()
