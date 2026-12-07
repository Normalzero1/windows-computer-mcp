"""Validate the socket peer before reading or dispatching any HTTP request."""
import asyncio
from contextvars import ContextVar
import hmac

audit_peer = ContextVar('audit_peer', default='unknown')
from ipaddress import ip_address, ip_network
import json
import time

from .config import Settings


class AccessMiddleware:
    def __init__(self, app, settings: Settings, token: str, runtime=None):
        self.app, self.settings, self.token = app, settings, token
        self.runtime = runtime

    async def __call__(self, scope, receive, send):
        settings = self.runtime.settings if self.runtime else self.settings
        if scope['type'] == 'lifespan':
            return await self.app(scope, receive, send)
        if scope['type'] != 'http':
            if scope['type'] == 'websocket':
                await send({'type': 'websocket.close', 'code': 1008})
            return

        async def deny(status):
            body = json.dumps({'error': {401: 'Unauthorized', 403: 'Forbidden',
                408: 'Request timeout', 413: 'Request too large', 400: 'Bad request', 404: 'Session not found', 503: 'Session capacity reached'}[status]}).encode()
            response_headers=[(b'content-type', b'application/json'), (b'cache-control', b'no-store')]
            if status==401 and self.runtime:
                host=next((v.decode('ascii',errors='replace') for k,v in scope.get('headers',[]) if k.lower()==b'host'),settings.authority)
                authorities=settings.authorities
                if host not in authorities: host=authorities[0]
                response_headers.append((b'www-authenticate',f'Bearer resource_metadata="{settings.scheme}://{host}/.well-known/oauth-protected-resource"'.encode('ascii')))
            await send({'type': 'http.response.start', 'status': status,'headers':response_headers})
            await send({'type': 'http.response.body', 'body': body})

        try:
            peer = ip_address(scope['client'][0])
            peer = getattr(peer, 'ipv4_mapped', None) or peer
        except (ValueError, TypeError, KeyError):
            return await deny(403)
        allowed = str(peer) in settings.allowed_client_ips
        if self.runtime:
            allowed = allowed or any(peer in ip_network(n) for n in settings.enrollment_networks)
        if not allowed:
            return await deny(403)
        headers = {}
        for key, value in scope.get('headers', []):
            headers.setdefault(key.lower(), []).append(value)
        auth = headers.get(b'authorization', [])
        from .oauth import PUBLIC_PATHS
        public_oauth=bool(self.runtime and scope.get('path','') in PUBLIC_PATHS)
        enrollment = bool(self.runtime and scope.get('path', '').startswith('/enrollment'))
        principal = None
        if not enrollment and not public_oauth:
            if len(auth) != 1:
                return await deny(401)
            if hmac.compare_digest(auth[0], ('Bearer ' + self.token).encode('ascii')):
                # Legacy credentials retain their exact IP restrictions.
                if str(peer) not in settings.allowed_client_ips:
                    return await deny(403)
                principal = 'legacy'
            elif self.runtime:
                try:
                    scheme, value = auth[0].decode('ascii').split(' ', 1)
                    host=headers.get(b'host',[b''])[0].decode('ascii')
                    principal = (self.runtime.oauth.authenticate(value,settings.scheme+'://'+host+'/mcp') or self.runtime.store.authenticate(value)) if scheme == 'Bearer' else None
                except (UnicodeError, ValueError):
                    principal = None
            if not principal:
                return await deny(401)
        hosts = headers.get(b'host', [])
        authorities = settings.authorities
        if len(hosts) != 1 or hosts[0].decode('ascii', errors='replace') not in authorities:
            return await deny(403)
        origins = headers.get(b'origin', [])
        permitted_origin=(settings.scheme+'://'+hosts[0].decode('ascii')).encode('ascii')
        if origins and ((self.runtime and not public_oauth) or origins != [permitted_origin]):
            return await deny(403)
        lengths = headers.get(b'content-length', [])
        if lengths:
            try:
                if len(lengths) != 1 or not lengths[0].isdigit():
                    return await deny(400)
                if int(lengths[0]) > settings.max_body_bytes:
                    return await deny(413)
            except ValueError:
                return await deny(400)
        chunks, size = [], 0
        try:
            async with asyncio.timeout(15):
                while True:
                    event = await receive()
                    if event['type'] == 'http.disconnect':
                        return
                    chunk = event.get('body', b'')
                    size += len(chunk)
                    if size > settings.max_body_bytes:
                        return await deny(413)
                    chunks.append(chunk)
                    if not event.get('more_body', False):
                        break
        except TimeoutError:
            return await deny(408)
        delivered = False
        async def replay():
            nonlocal delivered
            if not delivered:
                delivered = True
                return {'type': 'http.request', 'body': b''.join(chunks), 'more_body': False}
            return await receive()
        clean_scope = dict(scope)
        clean_scope['audit_peer'] = str(peer)
        context_token = audit_peer.set(str(peer))
        from .control import actor
        identity_token = None
        session_id = ''
        initializing = False
        if self.runtime and not enrollment and scope.get('path', '').rstrip('/') == '/mcp':
            ids = headers.get(b'mcp-session-id', [])
            if len(ids) > 1:
                audit_peer.reset(context_token)
                return await deny(400)
            try:
                session_id = ids[0].decode('ascii') if ids else ''
                message = json.loads(b''.join(chunks)) if scope.get('method') == 'POST' else {}
                initializing = isinstance(message, dict) and message.get('method') == 'initialize' and not session_id
            except (UnicodeError, ValueError):
                audit_peer.reset(context_token)
                return await deny(400)
            if session_id and session_id not in self.runtime.sessions:
                audit_peer.reset(context_token)
                return await deny(404)
            if session_id and self.runtime.sessions.get(session_id) != principal:
                audit_peer.reset(context_token)
                return await deny(403)
            if session_id:
                self.runtime.session_seen[session_id] = time.monotonic()
            if not session_id and not initializing:
                audit_peer.reset(context_token)
                return await deny(400)
            if initializing and len(self.runtime.sessions) >= 1000:
                audit_peer.reset(context_token)
                return await deny(503)
            identity_token = actor.set((principal, session_id))
            clean_scope['control_actor'] = (principal, session_id)

        async def tracked_send(event):
            if self.runtime and event['type'] == 'http.response.start':
                if initializing and event['status'] == 200:
                    for key, value in event.get('headers', []):
                        if key.lower() == b'mcp-session-id':
                            self.runtime.sessions[value.decode('ascii')] = principal
                            self.runtime.session_seen[value.decode('ascii')] = time.monotonic()
                            self.runtime.session_peers[value.decode('ascii')] = str(peer)
                if session_id and scope.get('method') == 'DELETE' and event['status'] < 300:
                    self.runtime.leases.release((principal, session_id))
                    self.runtime.sessions.pop(session_id, None)
                    self.runtime.session_seen.pop(session_id,None)
                    self.runtime.session_peers.pop(session_id,None)
                if session_id and event['status'] == 404:
                    self.runtime.leases.release((principal,session_id))
                    self.runtime.sessions.pop(session_id,None)
                    self.runtime.session_seen.pop(session_id,None)
                    self.runtime.session_peers.pop(session_id,None)
            await send(event)
        try:
            return await self.app(clean_scope, replay, tracked_send)
        finally:
            if identity_token is not None:
                actor.reset(identity_token)
            audit_peer.reset(context_token)
