"""Supervised worker. Requests are never replayed after an uncertain outcome."""
import asyncio
import base64
import json
import multiprocessing
import uuid

from .models import ImageResult, ToolFailure
from .desktop_worker import worker_main

OPERATIONS = frozenset(('status', 'list_windows', 'inspect', 'focus', 'click', 'type_text',
                        'press_keys', 'scroll', 'screenshot', 'launch_app'))
READ_OPERATIONS = frozenset(('status', 'list_windows', 'inspect', 'screenshot'))


class DesktopController:
    def __init__(self, settings):
        self.settings = settings
        self._process = self._pipe = None
        self._lock = asyncio.Lock()

    def _start(self):
        ctx = multiprocessing.get_context('spawn')
        self._pipe, child = ctx.Pipe(duplex=True)
        self._process = ctx.Process(target=worker_main, args=(child, self.settings), daemon=True)
        self._process.start()
        child.close()

    def _stop(self):
        if self._pipe:
            self._pipe.close()
        if self._process:
            if self._process.is_alive():
                self._process.terminate()
            self._process.join(timeout=3)
            if self._process.is_alive():
                self._process.kill()
                self._process.join(timeout=3)
            if self._process.is_alive():
                raise ToolFailure('WORKER_STOP_FAILED', 'Worker could not be stopped; restart server')
            self._process.close()
        self._pipe = self._process = None

    async def call(self, operation, arguments):
        if operation not in OPERATIONS:
            raise ToolFailure('INVALID_OPERATION', 'Unsupported desktop operation')
        encoded = json.dumps({'id': uuid.uuid4().hex, 'operation': operation, 'arguments': arguments}, ensure_ascii=False).encode()
        if len(encoded) > 1024 * 1024:
            raise ToolFailure('REQUEST_TOO_LARGE', 'Desktop request is too large')
        request_id = json.loads(encoded)['id']
        async with self._lock:
            if self._process is None or not self._process.is_alive():
                self._stop()
                self._start()
            try:
                async with asyncio.timeout(self.settings.desktop_timeout):
                    await asyncio.to_thread(self._pipe.send_bytes, encoded)
                    while not self._pipe.poll():
                        if not self._process.is_alive():
                            raise EOFError('worker exited')
                        await asyncio.sleep(0.01)
                    response = json.loads(await asyncio.to_thread(self._pipe.recv_bytes, 4 * 1024 * 1024))
                if not isinstance(response, dict) or response.get('id') != request_id:
                    raise ValueError('Mismatched response ID')
                if 'error' in response:
                    e = response['error']
                    if not isinstance(e, dict):
                        raise ValueError('Invalid worker error')
                    raise ToolFailure(e['error'], e['message'], e.get('outcome_unknown', False))
                result = response['result']
                if isinstance(result, dict) and result.get('_image'):
                    return ImageResult(base64.b64decode(result['data'], validate=True), result['mime_type'], result['metadata'])
                return result
            except TimeoutError:
                self._stop()
                raise ToolFailure('DESKTOP_TIMEOUT', 'Desktop worker timed out; operation was not retried', operation not in READ_OPERATIONS) from None
            except asyncio.CancelledError:
                self._stop()
                raise
            except (OSError, EOFError, ValueError, KeyError, TypeError):
                self._stop()
                raise ToolFailure('WORKER_PROTOCOL', 'Worker exited or returned an invalid response; operation was not retried', operation not in READ_OPERATIONS) from None

    async def close(self):
        async with self._lock:
            self._stop()
