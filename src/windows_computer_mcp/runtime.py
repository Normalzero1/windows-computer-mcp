import asyncio
import time
from dataclasses import replace
from ipaddress import ip_address, ip_network
from starlette.responses import JSONResponse

from .control import LeaseManager
from .enrollment import EnrollmentStore
from .security import audit_peer


class ManagedRuntime:
    def __init__(self, settings):
        self.settings = settings
        self.store = EnrollmentStore(settings.data_dir / 'access.sqlite3')
        from .oauth import BrowserEnrollment
        self.oauth = BrowserEnrollment(self)
        self.leases = LeaseManager(settings.idle_minutes, on_end=self.store.ended)
        self.leases.set_open(self.store.load_switch('remote_control_open'))
        self.sessions = {}
        self.session_peers = {}
        self.session_seen = {}
        self.enrollment_paused = self.store.load_switch('enrollment_paused')
        self.enrollment_open = bool(settings.enrollment_networks) and not self.enrollment_paused
        self.stop_requested = False

    def set_enrollment_open(self, value):
        if type(value) is not bool:
            raise ValueError('Expected boolean')
        self.store.save_switch('enrollment_paused', not value)
        self.enrollment_paused = not value
        self.enrollment_open = bool(self.settings.enrollment_networks) and value

    def set_control_open(self, value):
        # Save the operator's choice before applying it. Shutdown closes the
        # in-memory lease directly, so it cannot overwrite this preference.
        self.store.save_switch('remote_control_open', value)
        self.leases.set_open(value)

    def allows_peer(self, peer):
        try:
            address = ip_address(peer)
            return str(address) in self.settings.allowed_client_ips or any(
                address in ip_network(n) for n in self.settings.enrollment_networks)
        except ValueError:
            return False

    def apply_live_settings(self, validated):
        # Listener fields remain the running values until an explicit restart.
        self.settings = replace(self.settings, server_name=validated.server_name,
            allowed_client_ips=validated.allowed_client_ips,
            enrollment_networks=validated.enrollment_networks,
            idle_minutes=validated.idle_minutes)
        self.leases.idle_minutes = validated.idle_minutes
        # Empty configuration closes enrollment, but is not an operator pause.
        # Adding the first range must behave the same as starting with that range.
        self.enrollment_open = bool(validated.enrollment_networks) and not self.enrollment_paused
        for sid, peer in list(self.session_peers.items()):
            if not self.allows_peer(peer) or (self.sessions.get(sid) == 'legacy' and peer not in validated.allowed_client_ips):
                principal = self.sessions.pop(sid, None)
                self.session_seen.pop(sid, None)
                self.session_peers.pop(sid, None)
                self.leases.release((principal, sid))

    async def tick(self):
        while True:
            self.leases.expire()
            cutoff = time.monotonic() - max(3600, self.leases.idle_minutes * 60 + 120)
            for sid, seen in list(self.session_seen.items()):
                if seen < cutoff:
                    principal = self.sessions.pop(sid,None)
                    self.session_seen.pop(sid,None)
                    self.session_peers.pop(sid, None)
                    self.leases.release((principal,sid))
            await asyncio.sleep(1)

    async def enroll(self, request):
        if not self.enrollment_open:
            return JSONResponse({'error': 'Enrollment is closed'}, status_code=403)
        try:
            data = await request.json()
            if not isinstance(data, dict):
                raise ValueError('Expected JSON object')
            secret = data.get('secret', '')
            if request.url.path.endswith('/ack'):
                self.store.acknowledge(secret, audit_peer.get())
                return JSONResponse({'ok': True})
            result = self.store.request(secret, data.get('name', ''), audit_peer.get())
            return JSONResponse(result, headers={'Cache-Control': 'no-store'})
        except (ValueError, TypeError, UnicodeError):
            return JSONResponse({'error': 'Enrollment rejected: check name, existing request and request limits'}, status_code=400)

    def revoke_client(self, cid):
        self.store.deny(cid)
        if self.leases.owner and self.leases.owner[0] == cid:
            self.leases.revoke('CLIENT_REVOKED')

    def snapshot(self):
        from . import __version__
        return dict(self.store.snapshot(), control=self.leases.status(private=True),
                    version=__version__,
                    server_name=self.settings.server_name, enrollment_open=self.enrollment_open,
                    urls=[f'{self.settings.scheme}://{a}/mcp' for a in self.settings.authorities])
