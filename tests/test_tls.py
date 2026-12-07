from dataclasses import replace
from datetime import datetime, timedelta, timezone
import json
import ssl

import httpx
import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID

from windows_computer_mcp.config import Settings
from windows_computer_mcp.server import create_app
from windows_computer_mcp.tls import validate_certificate, certificate_status


async def test_real_tls_listener_checks_certificate_and_publishes_https(tmp_path):
    import asyncio
    import socket
    import uvicorn
    pem = make_pem(tmp_path)
    token = tmp_path/'token'; token.write_text('a'*43)
    sock = socket.socket(); sock.bind(('127.0.0.1', 0))
    port = sock.getsockname()[1]
    settings = Settings('100.101.0.10', ('127.0.0.1',), token, tmp_path/'data',
                        managed=True, port=port, tls_hostname='test.tailnet.ts.net', tls_pem_file=pem)
    app = create_app(settings)
    server = uvicorn.Server(uvicorn.Config(app, proxy_headers=False, log_level='error', **settings.tls_options))
    task = asyncio.create_task(server.serve(sockets=[sock]))
    try:
        for _ in range(200):
            if server.started: break
            await asyncio.sleep(.01)
        assert server.started
        context = ssl.create_default_context(cafile=str(pem))
        reader, writer = await asyncio.open_connection('127.0.0.1', port, ssl=context, server_hostname=settings.tls_hostname)
        writer.write(f'GET /.well-known/oauth-authorization-server HTTP/1.1\r\nHost: test.tailnet.ts.net:{port}\r\nConnection: close\r\n\r\n'.encode())
        await writer.drain()
        response = await asyncio.wait_for(reader.read(), 5)
        assert b'200 OK' in response
        assert f'"issuer":"https://test.tailnet.ts.net:{port}"'.encode() in response
        writer.close(); await writer.wait_closed()
    finally:
        server.should_exit = True
        await asyncio.wait_for(task, 10)
        sock.close()


async def test_manager_reloads_rotated_certificate_without_restart(tmp_path):
    import asyncio
    import os
    import socket
    from windows_computer_mcp.manager import serve
    pem = make_pem(tmp_path)
    token=tmp_path/'token'; token.write_text('a'*43)
    with socket.socket() as reserved:
        reserved.bind(('127.0.0.1', 0)); port = reserved.getsockname()[1]
    settings = Settings('127.0.0.1', ('127.0.0.1',), token, tmp_path/'data',
        managed=True, port=port, tls_hostname='test.tailnet.ts.net', tls_pem_file=pem)
    task=asyncio.create_task(serve(settings, tmp_path/'config.json', open_browser=False, tray_enabled=False))
    async def serial():
        context=ssl.create_default_context(cafile=str(pem))
        reader, writer=await asyncio.open_connection('127.0.0.1',port,ssl=context,server_hostname=settings.tls_hostname)
        certificate=writer.get_extra_info('ssl_object').getpeercert()
        writer.close(); await writer.wait_closed()
        return certificate['serialNumber']
    try:
        for _ in range(100):
            if (tmp_path/'server-runtime.json').is_file(): break
            if task.done(): await task
            await asyncio.sleep(.05)
        identity=json.loads((tmp_path/'server-runtime.json').read_text())
        before=await serial()
        make_pem(tmp_path)
        for _ in range(30):
            await asyncio.sleep(.1)
            try:
                after=await serial()
                if before != after: break
            except ssl.SSLError:
                continue
        else:
            pytest.fail('TLS listener did not reload the renewed certificate')
        assert json.loads((tmp_path/'server-runtime.json').read_text())['pid']==identity['pid']
    finally:
        (tmp_path/'stop-request.json').write_text(json.dumps({'pid':os.getpid()}))
        await asyncio.wait_for(task,15)


def make_pem(tmp_path, hostname='test.tailnet.ts.net', expired=False):
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, hostname)])
    now = datetime.now(timezone.utc)
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name)
            .public_key(key.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(now-timedelta(days=2))
            .not_valid_after(now+timedelta(days=-1 if expired else 20))
            .add_extension(x509.SubjectAlternativeName([x509.DNSName(hostname)]), critical=False)
            .sign(key, hashes.SHA256()))
    pem = tmp_path/'tls.pem'
    pem.write_bytes(cert.public_bytes(serialization.Encoding.PEM) + key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
    return pem


def test_certificate_match_expiry_and_config_validation(tmp_path):
    token = tmp_path/'token'; token.write_text('a'*43)
    pem = make_pem(tmp_path)
    raw = dict(bind_address='100.101.0.10', allowed_client_ips=['100.101.0.21'],
               managed=True, data_dir=str(tmp_path/'data'), token_file=str(token),
               tls_hostname='test.tailnet.ts.net', tls_pem_file=str(pem))
    cfg = tmp_path/'config.json'; cfg.write_text(json.dumps(raw))
    settings = Settings.load(cfg)
    assert validate_certificate(settings)
    assert certificate_status(settings)['valid']
    with pytest.raises(ValueError, match='match'):
        validate_certificate(replace(settings, tls_hostname='other.tailnet.ts.net'))
    make_pem(tmp_path, expired=True)
    with pytest.raises(ValueError, match='expired'):
        validate_certificate(settings)
    for changes in ({'bind_address':'192.168.0.10'}, {'additional_bind_addresses':['192.168.0.10']},
                    {'tls_hostname':'evil.example'}, {'tls_pem_file':None}):
        cfg.write_text(json.dumps({**raw, **changes}))
        with pytest.raises((ValueError, TypeError)):
            Settings.load(cfg)


async def test_https_metadata_host_and_forwarded_headers(tmp_path):
    token=tmp_path/'token'; token.write_text('a'*43)
    settings=Settings('100.101.0.10',('100.101.0.21',),token,tmp_path/'data',managed=True,
        tls_hostname='test.tailnet.ts.net',tls_pem_file=make_pem(tmp_path))
    app=create_app(settings)
    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app,client=('100.101.0.21',1234)),
                                    base_url='https://test.tailnet.ts.net:8765') as c:
            response=await c.get('/mcp')
            assert 'https://test.tailnet.ts.net:8765/.well-known/' in response.headers['www-authenticate']
            response=await c.get('/.well-known/oauth-authorization-server',headers={'X-Forwarded-Host':'evil.example','X-Forwarded-Proto':'http'})
            assert response.json()['issuer']=='https://test.tailnet.ts.net:8765'
            assert (await c.get('/.well-known/oauth-authorization-server',headers={'Host':'evil.example'})).status_code==403
            assert (await c.get('/.well-known/oauth-authorization-server',headers={'Host':'100.101.0.10:8765'})).status_code==403
    finally:
        app.runtime.store.close()
