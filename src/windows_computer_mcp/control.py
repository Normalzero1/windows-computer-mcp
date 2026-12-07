"""Exclusive control leases, independent of TCP connections and IP addresses.

All methods run on the server's event loop. An epoch fences queued operations
and late results. Revocation drains an existing operation before reassignment.
"""
from contextvars import ContextVar
import time

from .models import ToolFailure

actor = ContextVar('control_actor', default=None)

AGENT_GUIDE = """This computer is shared and requires exclusive control.
Call control_acquire before any desktop/browser observation or input; proceed only
when owned_by_you is true. If IN_USE or OFF, stop and report that the computer is
unavailable; do not repeatedly poll or acquire. Use it only for the user's task.
Call control_release when finished, cancelled, or blocked waiting for user input.
Do not keep ownership by making unnecessary calls. If control is lost, stop input;
reacquire only to continue an active user task, then observe before acting.
Never blindly replay an action whose outcome is unknown.
"""


class LeaseManager:
    def __init__(self, idle_minutes=30, clock=time.monotonic, on_end=None):
        self.clock, self.idle_minutes, self.on_end = clock, idle_minutes, on_end
        self.open = False
        self.owner = None
        self.epoch = 0
        self.last_activity = 0.0
        self.active = 0
        self.fault = False
        self.reason = 'SERVER_OFF'

    def expire(self):
        if self.owner and self.clock() - self.last_activity >= self.idle_minutes * 60:
            self.revoke('IDLE_EXPIRED')

    def status(self, identity=None, private=False):
        self.expire()
        state = 'DRAINING' if self.active and not self.owner or self.fault else (
            'OFF' if not self.open else 'IN_USE' if self.owner else 'AVAILABLE')
        result = {'state': state, 'open': self.open, 'owned_by_you': bool(identity and self.owner == identity),
                  'reason': 'CONTROL_ENDED' if self.reason == 'IDLE_EXPIRED' else self.reason}
        if private:
            result['reason'] = self.reason
            result['idle_minutes'] = self.idle_minutes
            result['remaining_seconds'] = max(0, round(self.idle_minutes * 60 - (self.clock() - self.last_activity))) if self.owner else None
            result['owner'] = self.owner
            result['active_operations'] = self.active
        return result

    def acquire(self, identity):
        self.expire()
        if not identity or not identity[1]:
            raise ToolFailure('SESSION_REQUIRED', 'Initialize a new MCP session first')
        if not self.open:
            raise ToolFailure('SERVER_OFF', 'The server owner has disabled remote control')
        if self.fault or self.active and not self.owner:
            raise ToolFailure('DRAINING', 'Previous operation is still stopping; try status later')
        if self.owner and self.owner != identity:
            raise ToolFailure('IN_USE', 'Another Agent session is using this computer')
        if not self.owner:
            self.owner, self.last_activity = identity, self.clock()
            self.epoch += 1
            self.reason = None
        return self.status(identity)

    def ticket(self, identity):
        self.expire()
        if not identity or self.owner != identity or not self.open:
            raise ToolFailure('CONTROL_REQUIRED', 'Call control_acquire before observing or controlling this computer')
        return self.epoch

    def validate(self, identity, epoch):
        if self.ticket(identity) != epoch:
            raise ToolFailure('CONTROL_REVOKED', 'Control was revoked; queued action was not executed')

    def revoke(self, reason='RELEASED'):
        previous = self.owner
        self.owner = None
        self.epoch += 1
        self.reason = reason
        if previous and self.on_end:
            self.on_end(previous[0])

    def set_open(self, value):
        self.open = value
        if not value:
            self.revoke('SERVER_OFF')

    def release(self, identity):
        if self.owner == identity:
            self.revoke()
        return self.status(identity)
