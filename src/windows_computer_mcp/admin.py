"""Loopback-only browser management, separate from remote MCP routes."""
from dataclasses import asdict
import json
import secrets
import time
from pathlib import Path

from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Route

from .config import Settings
from .session import desktop_status
from .network import local_addresses


class LocalAdmin:
    def __init__(self, runtime, config_path, port, clock=time.monotonic):
        self.runtime, self.config_path, self.port, self.clock = runtime, Path(config_path), port, clock
        self.launches, self.sessions = {}, {}
        self.authority = f'127.0.0.1:{port}'
        self.origin = 'http://' + self.authority
        self.cookie = 'wcm_' + str(port)
        self.assets = Path(__file__).parent / 'web'
        self.app = Starlette(routes=[Route('/{path:path}', self.handle, methods=['GET', 'POST'])])

    def launch_url(self):
        now = self.clock()
        self.launches = {k: t for k, t in self.launches.items() if t > now}
        if len(self.launches) >= 20:
            self.launches.pop(next(iter(self.launches)))
        token = secrets.token_urlsafe(32)
        self.launches[token] = now + 60
        return self.origin + '/#launch=' + token

    async def __call__(self, scope, receive, send):
        if scope['type'] != 'http':
            return await self.app(scope, receive, send)
        headers = {}
        for k, v in scope['headers']:
            headers.setdefault(k.lower(), []).append(v)
        if not scope.get('client') or scope['client'][0] != '127.0.0.1' or headers.get(b'host') != [self.authority.encode()]:
            return await Response(status_code=403)(scope, receive, send)
        if scope['method'] == 'POST' and headers.get(b'origin') != [self.origin.encode()]:
            return await Response(status_code=403)(scope, receive, send)
        if b'origin' in headers and headers[b'origin'] != [self.origin.encode()]:
            return await Response(status_code=403)(scope, receive, send)
        chunks, size = [], 0
        import asyncio
        try:
            async with asyncio.timeout(5):
                while True:
                    event = await receive()
                    if event['type'] == 'http.disconnect':
                        return
                    size += len(event.get('body', b''))
                    if size > 16384:
                        return await Response(status_code=413)(scope, receive, send)
                    chunks.append(event.get('body', b''))
                    if not event.get('more_body'):
                        break
        except TimeoutError:
            return await Response(status_code=408)(scope, receive, send)
        async def replay():
            return {'type': 'http.request', 'body': b''.join(chunks), 'more_body': False}
        async def secured_send(event):
            if event['type'] == 'http.response.start':
                event.setdefault('headers', []).extend([
                    (b'cache-control', b'no-store'), (b'x-content-type-options', b'nosniff'),
                    (b'referrer-policy', b'no-referrer'), (b'x-frame-options', b'DENY'),
                    (b'content-security-policy', b"default-src 'self'; script-src 'self'; style-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'")])
            await send(event)
        await self.app(scope, replay, secured_send)

    async def handle(self, request: Request):
        path = request.url.path
        if request.method == 'GET' and path in ('/', '/app.js', '/style.css'):
            name = {'/': 'index.html', '/app.js': 'app.js', '/style.css': 'style.css'}[path]
            mime = {'/': 'text/html', '/app.js': 'text/javascript', '/style.css': 'text/css'}[path]
            return Response((self.assets / name).read_bytes(), media_type=mime)
        now = self.clock()
        self.sessions = {k: v for k, v in self.sessions.items() if v['expires'] > now}
        try:
            data = await request.json() if request.method == 'POST' else {}
            if not isinstance(data, dict):
                raise ValueError('Expected JSON object')
            if path == '/api/claim' and request.method == 'POST':
                token = data.get('launch', '')
                if not isinstance(token, str) or self.launches.pop(token, 0) <= now:
                    return JSONResponse({'error': '트레이에서 설정 화면을 다시 열어주세요.'}, status_code=401)
                if len(self.sessions) >= 20:
                    self.sessions.pop(next(iter(self.sessions)))
                sid, csrf = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
                self.sessions[sid] = {'csrf': csrf, 'expires': now + 1800}
                response = JSONResponse({'csrf': csrf})
                response.set_cookie(self.cookie, sid, httponly=True, samesite='strict', path='/')
                return response
            session = self.sessions.get(request.cookies.get(self.cookie, ''))
            if not session:
                return JSONResponse({'error': '트레이에서 설정 화면을 열어주세요.'}, status_code=401)
            if request.method == 'POST':
                if not secrets.compare_digest(request.headers.get('x-csrf-token', ''), session['csrf']):
                    return Response(status_code=403)
                session['expires'] = now + 1800
            if path == '/api/session' and request.method == 'GET':
                return JSONResponse({'csrf': session['csrf']})
            if path == '/api/status' and request.method == 'GET':
                return JSONResponse(dict(self.runtime.snapshot(), desktop=desktop_status(),
                    config=self.public_config(), tls=self.tls_status(), restart_required=self.restart_required()))
            if path == '/api/network' and request.method == 'GET':
                return JSONResponse({'addresses': local_addresses()})
            if path == '/api/activity' and request.method == 'GET':
                events = self.runtime.store.activity()
                log = self.runtime.settings.data_dir.parent / 'logs' / 'audit.jsonl'
                if log.is_file():
                    # Read a bounded tail. Never return arguments, tokens or pixels.
                    with log.open('rb') as stream:
                        stream.seek(max(0, log.stat().st_size - 65536))
                        for line in stream.read().splitlines()[-50:]:
                            try:
                                item = json.loads(line)
                                events.append({'timestamp': item['timestamp'], 'peer': item.get('peer', ''),
                                    'message': f"{item['tool']} · {item['status']} ({item.get('duration_ms', 0)} ms)"})
                            except (ValueError, KeyError, TypeError):
                                continue
                return JSONResponse({'events': sorted(events, key=lambda e: e['timestamp'], reverse=True)[:50]})
            if path == '/api/action' and request.method == 'POST':
                import inspect
                result = self.action(data)
                return JSONResponse(await result if inspect.isawaitable(result) else result)
            return Response(status_code=404)
        except (ValueError, TypeError, KeyError, UnicodeError) as error:
            from .client import CredentialUnavailable
            from .rdp_keeper import KeeperError
            if isinstance(error, (CredentialUnavailable,KeeperError)):
                return JSONResponse({'error': str(error)}, status_code=400)
            return JSONResponse({'error': '입력값을 확인하세요. 만료된 신청은 다시 신청해야 합니다.'}, status_code=400)
        except OSError:
            return JSONResponse({'error': '설정을 저장할 수 없습니다. 파일 권한과 설치 경로를 확인하세요.'}, status_code=500)

    def tls_status(self):
        from .tls import certificate_status
        status = certificate_status(self.runtime.settings)
        try:
            report = self.runtime.settings.data_dir.parent/'tls-renewal-result.json'
            result = json.loads(report.read_text('utf-8-sig'))
            status['last_renewal'] = {k: result[k] for k in ('state', 'time', 'message') if k in result}
        except (OSError, ValueError, TypeError):
            pass
        return status

    def public_config(self):
        cfg = Settings.load(self.config_path) if self.config_path.is_file() else self.runtime.settings
        return {key: getattr(cfg, key) for key in ('server_name', 'bind_address', 'additional_bind_addresses', 'port', 'enrollment_networks', 'allowed_client_ips', 'idle_minutes', 'tls_hostname')}

    def restart_required(self, saved=None):
        cfg = saved or (Settings.load(self.config_path) if self.config_path.is_file() else self.runtime.settings)
        live = self.runtime.settings
        return (cfg.port != live.port or
                {cfg.bind_address, *cfg.additional_bind_addresses} != {live.bind_address, *live.additional_bind_addresses})

    def action(self, data):
        kind = data['action']
        rt = self.runtime
        if kind == 'open':
            if type(data['value']) is not bool:
                raise ValueError('Expected boolean')
            rt.set_control_open(data['value'])
        elif kind == 'kick':
            rt.leases.revoke('ADMIN_KICK')
        elif kind == 'enrollment':
            if type(data['value']) is not bool:
                raise ValueError('Expected boolean')
            if data['value'] and not rt.settings.enrollment_networks:
                return {'ok': False, 'message': '신청 허용 범위를 지정하고 저장한 뒤 신청 접수를 열어주세요.'}
            rt.set_enrollment_open(data['value'])
        elif kind == 'approve':
            if type(data.get('once', False)) is not bool:
                raise ValueError('Expected boolean')
            rt.store.approve(data['id'], data.get('once', False))
        elif kind in ('deny', 'revoke'):
            rt.revoke_client(data['id'])
        elif kind == 'settings':
            allowed = {'server_name', 'bind_address', 'additional_bind_addresses', 'port', 'enrollment_networks', 'allowed_client_ips', 'idle_minutes'}
            changes = data['settings']
            if not isinstance(changes, dict) or set(changes) - allowed:
                raise ValueError('Invalid settings')
            saved = json.loads(self.config_path.read_text('utf-8-sig'))
            saved.update(changes)
            if 'bind_address' in changes or 'additional_bind_addresses' in changes:
                available = {entry['address'] for entry in local_addresses()}
                selected = [saved['bind_address'], *saved.get('additional_bind_addresses', [])]
                if not selected or any(ip not in available for ip in selected):
                    return {'ok': False, 'message': '현재 PC에서 사용할 수 없는 수신 주소입니다. 주소 목록을 새로고침하고 다시 선택하세요.'}
            temp = self.config_path.with_name(self.config_path.name + '.pending')
            try:
                temp.write_text(json.dumps(saved, indent=2, ensure_ascii=False), 'utf-8')
                validated = Settings.load(temp)
                backup = self.config_path.with_suffix('.json.bak')
                backup.write_bytes(self.config_path.read_bytes())
                temp.replace(self.config_path)
            finally:
                temp.unlink(missing_ok=True)
            rt.apply_live_settings(validated)
            rt.store.record('서버 설정 저장')
            pending = self.restart_required(validated)
            return {'ok': True, 'restart_required': pending, 'enrollment_open': rt.enrollment_open, 'config': self.public_config(),
                    'message': ('저장했습니다. 허용 범위는 적용되었으며, 변경한 수신 주소·포트는 재시작 후 적용됩니다.' if pending else
                                '저장했습니다. 재시작 없이 적용되었습니다.')}
        elif kind == 'renew_certificate':
            if not rt.settings.tls_hostname:
                raise ValueError('HTTPS is not configured')
            from .maintenance import restart_installed
            restart_installed(self.config_path, renew_certificate=True)
            return {'ok':True, 'message':'관리자 권한 승인 후 인증서를 갱신합니다. 성공하면 만료일이 바뀝니다. 서버 재시작은 필요 없습니다.'}
        elif kind == 'restart':
            from .maintenance import restart_installed
            restart_installed(self.config_path)
            return {'ok':True,'message':'관리자 권한을 승인하면 방화벽을 반영하고 서버를 재시작합니다. 새 트레이 아이콘에서 설정을 다시 열어주세요.'}
        elif kind == 'stop':
            rt.leases.set_open(False)
            rt.stop_requested = True
        else:
            raise ValueError('Unknown action')
        label = {'open': '원격 사용 허용' if data.get('value') else '원격 사용 차단',
                 'kick': '현재 사용자 제어권 회수', 'enrollment': '신청 접수 열기' if data.get('value') else '신청 접수 닫기',
                 'approve': '등록 승인', 'deny': '신청 거절', 'revoke': '등록 폐기', 'stop': '서버 중지'}[kind]
        rt.store.record(label + (' · ' + str(data['id'])[:24] if 'id' in data else ''))
        return {'ok': True}
