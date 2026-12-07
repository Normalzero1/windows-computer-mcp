import pytest

TOKEN = 'test_token_' + 'x' * 43


async def request(peer='100.101.0.20', headers=None, chunks=None, path='/mcp'):
    from windows_computer_mcp.config import Settings
    from windows_computer_mcp.security import AccessMiddleware
    from pathlib import Path
    settings = Settings(bind_address='100.101.0.10', allowed_client_ips=('100.101.0.20',),
                        token_file=Path('C:/token'), data_dir=Path('C:/data'), max_body_bytes=12)
    events, called = [], []
    async def downstream(scope, receive, send):
        body = b''
        while True:
            event = await receive()
            body += event.get('body', b'')
            if not event.get('more_body', False):
                break
        called.append(body)
        await send({'type': 'http.response.start', 'status': 200, 'headers': []})
        await send({'type': 'http.response.body', 'body': b'ok'})
    raw = headers if headers is not None else [(b'host', b'100.101.0.10:8765'),
           (b'authorization', ('Bearer ' + TOKEN).encode())]
    parts = list(chunks or [b'{}'])
    async def receive():
        return {'type': 'http.request', 'body': parts.pop(0), 'more_body': bool(parts)}
    async def send(event):
        events.append(event)
    await AccessMiddleware(downstream, settings, TOKEN)(
        {'type': 'http', 'method': 'POST', 'path': path, 'headers': raw,
         'client': (peer, 50000) if peer else None}, receive, send)
    return events[0]['status'], called


@pytest.mark.asyncio
@pytest.mark.parametrize('peer', ['100.101.0.20', '::ffff:100.101.0.20'])
async def test_allowed_peer_executes_request(peer):
    assert await request(peer) == (200, [b'{}'])


@pytest.mark.asyncio
@pytest.mark.parametrize('peer', ['100.93.75.73', '127.0.0.1', '::1', None])
async def test_wrong_peer_denied_on_every_path(peer):
    for path in ['/mcp', '/health', '/unknown']:
        assert await request(peer, path=path) == (403, [])


@pytest.mark.asyncio
async def test_forwarded_header_cannot_impersonate_allowed_client():
    headers = [(b'host', b'100.101.0.10:8765'), (b'authorization', ('Bearer ' + TOKEN).encode()),
               (b'x-forwarded-for', b'100.101.0.20')]
    assert await request('100.93.75.73', headers) == (403, [])


@pytest.mark.asyncio
@pytest.mark.parametrize('extra,status', [
    ([(b'authorization', b'Bearer wrong')], 401),
    ([(b'origin', b'http://evil.example')], 403),
    ([(b'host', b'evil.example')], 403),
    ([(b'content-length', b'9999')], 413),
])
async def test_rejects_bad_or_duplicate_headers(extra, status):
    headers = [(b'host', b'100.101.0.10:8765'), (b'authorization', ('Bearer ' + TOKEN).encode())] + extra
    assert await request(headers=headers) == (status, [])


@pytest.mark.asyncio
async def test_body_limit_is_enforced_before_dispatch_even_without_length():
    assert await request(chunks=[b'1234567', b'8901234']) == (413, [])


@pytest.mark.asyncio
async def test_missing_token_and_invalid_host_rejected():
    assert await request(headers=[(b'host', b'100.101.0.10:8765')]) == (401, [])
    assert await request(headers=[(b'host', b'evil'), (b'authorization', ('Bearer ' + TOKEN).encode())]) == (403, [])
