"""Interactive runtime with separate remote MCP and loopback management sockets."""
import asyncio
from dataclasses import replace
import json
import os
from pathlib import Path
import socket
import webbrowser

import uvicorn

from .admin import LocalAdmin
from .server import create_app
from .tray import Tray


def listener(host, port):
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        if hasattr(socket, 'SO_EXCLUSIVEADDRUSE'):
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        sock.bind((host, port))
        sock.listen(128)
        sock.setblocking(False)
        return sock
    except BaseException:
        sock.close()
        raise


async def serve(settings, config_path, open_browser=True, tray_enabled=True):
    settings = replace(settings, managed=True)
    sockets, tasks, tray = [], [], None
    remote = local = None
    runtime_file = settings.data_dir.parent / 'server-runtime.json'
    identity = {'pid': os.getpid(), 'parent_pid': os.getppid(), 'ready': False}
    app = create_app(settings)
    rt = app.runtime
    try:
        for host in (settings.bind_address, *settings.additional_bind_addresses):
            sockets.append(listener(host, settings.port))
        try:
            admin_socket = listener('127.0.0.1', 8766)
        except OSError as error:
            if getattr(error, 'winerror', None) != 10048 and error.errno not in (98, 10048):
                raise
            admin_socket = listener('127.0.0.1', 0)
        sockets.append(admin_socket)
        admin = LocalAdmin(rt, config_path, admin_socket.getsockname()[1])
        remote = uvicorn.Server(uvicorn.Config(app, proxy_headers=False, access_log=False, log_level='warning', timeout_graceful_shutdown=55, **settings.tls_options))
        local = uvicorn.Server(uvicorn.Config(admin, proxy_headers=False, access_log=False, log_level='warning', timeout_graceful_shutdown=5))
        tasks = [asyncio.create_task(remote.serve(sockets=sockets[:-1])), asyncio.create_task(local.serve(sockets=[admin_socket]))]
        for _ in range(200):
            if remote.started and local.started:
                break
            if any(t.done() for t in tasks):
                await asyncio.gather(*[t for t in tasks if t.done()])
                raise RuntimeError('Manager listener failed to start')
            await asyncio.sleep(.05)
        else:
            raise RuntimeError('Manager startup timed out')
        loop = asyncio.get_running_loop()
        def action(name):
            if name == 'settings':
                url = admin.launch_url()
                loop.run_in_executor(None, webbrowser.open, url)
            elif name == 'open':
                rt.set_control_open(True)
            elif name == 'close':
                rt.set_control_open(False)
            elif name == 'kick':
                rt.leases.revoke('ADMIN_KICK')
            elif name == 'stop':
                rt.leases.set_open(False)
                rt.stop_requested = True
        if tray_enabled:
            tray = Tray(lambda name: loop.call_soon_threadsafe(action, name))
            tray.start()
        identity.update(ready=True, management_url=admin.origin)
        runtime_file.write_text(json.dumps(identity), 'utf-8')
        if open_browser:
            action('settings')
        cert_stamp = None
        while not rt.stop_requested and not any(t.done() for t in tasks):
            if tray:
                state = rt.leases.status()['state']
                tray.set_status({'OFF':'접속 차단','AVAILABLE':'사용 가능','IN_USE':'사용 중','DRAINING':'작업 종료 대기'}[state])
            if settings.tls_pem_file:
                try:
                    stamp = settings.tls_pem_file.stat().st_mtime_ns
                    if stamp != cert_stamp:
                        from .tls import validate_certificate
                        validate_certificate(settings)
                        remote.config.ssl.load_cert_chain(str(settings.tls_pem_file))
                        cert_stamp = stamp
                except (OSError, ValueError):
                    pass  # Keep serving the previous valid certificate; console shows expiry.
            stop_path = settings.data_dir.parent / 'stop-request.json'
            try:
                if json.loads(stop_path.read_text('utf-8-sig'))['pid'] == os.getpid():
                    stop_path.unlink(missing_ok=True)
                    rt.stop_requested = True
            except (OSError, ValueError, KeyError):
                pass
            await asyncio.sleep(.25)
    finally:
        rt.leases.set_open(False)
        if tray:
            tray.close()
        if remote:
            remote.should_exit = True
        if local:
            local.should_exit = True
        if tasks:
            await asyncio.gather(*tasks)
        else:
            rt.store.close()
        for sock in sockets:
            sock.close()
        runtime_file.unlink(missing_ok=True)
