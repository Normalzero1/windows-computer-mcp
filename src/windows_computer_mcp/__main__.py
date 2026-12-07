import argparse
import importlib
import json
from pathlib import Path
import sys

from .config import Settings, load_token
from .session import desktop_status


def check(settings):
    import psutil
    from playwright.sync_api import sync_playwright
    load_token(settings.token_file)
    if settings.tls_hostname:
        from .tls import validate_certificate
        # Keep the local management console available for certificate renewal.
        # Remote TLS clients still reject an expired certificate normally.
        validate_certificate(settings, allow_expired=True)
    addresses = {a.address for values in psutil.net_if_addrs().values() for a in values}
    if settings.bind_address not in addresses:
        raise ValueError('Configured bind_address is not present on a local network interface')
    for module in ('win32gui', 'pywinauto', 'mcp'):
        importlib.import_module(module)
    with sync_playwright() as pw:
        installed = Path(pw.chromium.executable_path).is_file()
    if not installed:
        raise ValueError('Chromium runtime is not installed in PLAYWRIGHT_BROWSERS_PATH')
    return {'ok': True, 'bind_address': settings.bind_address, 'port': settings.port,
            'chromium_installed': installed, 'desktop': desktop_status(), 'remote_connectivity': 'unverified'}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('command', choices=['serve', 'check', 'manager', 'client', 'sessions', 'bridge'])
    parser.add_argument('--config', type=Path)
    parser.add_argument('--profile', type=Path)
    parser.add_argument('--url', help='HTTP MCP URL for the stdio connector')
    parser.add_argument('--json', action='store_true')
    parser.add_argument('--startup-check', action='store_true', help='Check client UI startup without opening a browser')
    args = parser.parse_args()
    try:
        if args.command in ('client','sessions','bridge'):
            import asyncio
            if args.command in ('client', 'sessions'):
                from .client_manager import serve
                asyncio.run(serve(startup_check=args.startup_check, sessions_only=args.command=='sessions'))
                if args.startup_check:
                    print('CLIENT_STARTUP_OK', file=sys.stderr)
            else:
                if bool(args.profile) == bool(args.url):
                    parser.error('bridge requires exactly one of --profile or --url')
                if args.url:
                    from .connector import run_url
                    asyncio.run(run_url(args.url))
                else:
                    from .bridge import run
                    asyncio.run(run(args.profile))
            return 0
        if not args.config:
            parser.error('server commands require --config')
        if args.command == 'manager':
            import win32gui
            hwnd = win32gui.FindWindow('WindowsComputerMCPTray','Windows Computer MCP')
            if hwnd:
                win32gui.PostMessage(hwnd, 0x0400 + 21, 0, 0)
                return 0
        settings = Settings.load(args.config.resolve())
        if args.command != 'check':
            meta_path = settings.data_dir.parent.parent / 'installation.json'
            if meta_path.is_file():
                import win32api
                import win32con
                import win32security
                meta = json.loads(meta_path.read_text('utf-8-sig'))
                handle = win32security.OpenProcessToken(win32api.GetCurrentProcess(), win32con.TOKEN_QUERY)
                try:
                    sid = win32security.ConvertSidToStringSid(win32security.GetTokenInformation(handle, win32security.TokenUser)[0])
                finally:
                    handle.Close()
                if sid != meta.get('runtime_sid', meta['owner_sid']):
                    raise ValueError('설치 시 선택한 Windows 제어 계정으로 로그인하세요: ' + meta.get('runtime_account', meta.get('runtime_sid', meta['owner_sid'])))
        import os
        bundled_browsers = settings.data_dir.parent.parent / 'runtime' / 'browsers'
        if bundled_browsers.is_dir() and not os.environ.get('PLAYWRIGHT_BROWSERS_PATH'):
            os.environ['PLAYWRIGHT_BROWSERS_PATH'] = str(bundled_browsers)
        report = check(settings)
        if args.command == 'check':
            print(json.dumps(report, ensure_ascii=False))
            return 0
        from .lifecycle import SingleInstance
        from .server import create_app
        import uvicorn
        with SingleInstance():
            if settings.managed or args.command == 'manager':
                import asyncio
                from .manager import serve
                asyncio.run(serve(settings, args.config, open_browser=args.command == 'manager'))
                return 0
            # Never trust forwarded headers; the peer IP is the socket address.
            import os
            import threading
            runtime_file = settings.data_dir.parent / 'server-runtime.json'
            identity = {'pid': os.getpid(), 'parent_pid': os.getppid(), 'ready': False}
            runtime_file.write_text(json.dumps(identity), encoding='utf-8')
            stopped = threading.Event()
            server = uvicorn.Server(uvicorn.Config(create_app(settings), host=settings.bind_address, port=settings.port,
                proxy_headers=False, access_log=False, log_level='warning', timeout_graceful_shutdown=10))
            def monitor_stop():
                stop_file = settings.data_dir.parent / 'stop-request.json'
                while not stopped.wait(.5):
                    if server.started and not identity['ready']:
                        identity['ready'] = True
                        runtime_file.write_text(json.dumps(identity), encoding='utf-8')
                    try:
                        if json.loads(stop_file.read_text('utf-8-sig'))['pid'] == os.getpid():
                            stop_file.unlink(missing_ok=True)
                            server.should_exit = True
                            return
                    except (OSError, ValueError, KeyError):
                        pass
            thread = threading.Thread(target=monitor_stop, daemon=True)
            thread.start()
            try:
                server.run()
            finally:
                stopped.set()
                thread.join(2)
                runtime_file.unlink(missing_ok=True)
        return 0
    except Exception as error:
        if args.command == 'bridge':
            print('MCP bridge connection failed. Check approval and server availability in the client manager.',file=sys.stderr)
            return 1
        print(json.dumps({'ok': False, 'error': type(error).__name__, 'message': str(error)}), file=sys.stderr)
        return 1


if __name__ == '__main__':
    import multiprocessing
    multiprocessing.freeze_support()
    raise SystemExit(main())
