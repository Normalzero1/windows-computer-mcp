import asyncio
import json

import pytest

from windows_computer_mcp.control import LeaseManager, actor
from windows_computer_mcp.models import ToolFailure
from windows_computer_mcp.server import ToolRunner


def test_idle_does_not_extend_on_status_or_repeated_acquire():
    now = [0.0]
    lease = LeaseManager(clock=lambda: now[0])
    a, b = ('pc', 'one'), ('pc', 'two')
    with pytest.raises(ToolFailure, match='disabled'):
        lease.acquire(a)
    lease.set_open(True)
    lease.acquire(a)
    now[0] = 1799
    assert lease.status(a, private=True)['remaining_seconds'] == 1
    lease.acquire(a)
    with pytest.raises(ToolFailure):
        lease.acquire(b)
    now[0] = 1800
    assert lease.status()['state'] == 'AVAILABLE'
    lease.acquire(b)
    assert not lease.status(a)['owned_by_you']


def test_public_control_responses_hide_admin_expiry_policy():
    now = [0.0]
    lease = LeaseManager(idle_minutes=7, clock=lambda: now[0])
    a = ('pc', 'one')
    lease.set_open(True)
    responses = [lease.status(), lease.acquire(a), lease.status(a), lease.acquire(a)]
    now[0] = 420
    responses.append(lease.status(a))
    assert responses[-1]['reason'] == 'CONTROL_ENDED'
    private = lease.status(private=True)
    assert private['reason'] == 'IDLE_EXPIRED'
    assert private['idle_minutes'] == 7
    assert private['remaining_seconds'] is None
    responses.extend([lease.acquire(a), lease.release(a)])
    for result in responses:
        assert not {'idle_minutes', 'remaining_seconds', 'owner', 'active_operations'} & result.keys()
        assert 'IDLE_EXPIRED' not in json.dumps(result)


async def test_revoke_fences_queued_actions_and_late_results(tmp_path):
    lease = LeaseManager()
    lease.set_open(True)
    a, b = ('pc', 'a'), ('pc', 'b')
    lease.acquire(a)
    runner = ToolRunner(tmp_path/'audit.jsonl', lease)
    started, finish = asyncio.Event(), asyncio.Event()
    calls = []
    async def slow():
        calls.append('slow')
        started.set()
        await finish.wait()
        return {'private': 'screen'}
    async def queued():
        calls.append('queued')
        return {}
    context = actor.set(a)
    try:
        first = asyncio.create_task(runner.run('desktop_screenshot', slow))
        await started.wait()
        second = asyncio.create_task(runner.run('desktop_click', queued))
        await asyncio.sleep(0)
        lease.revoke('ADMIN_KICK')
        assert lease.status()['state'] == 'DRAINING'
        with pytest.raises(ToolFailure):
            lease.acquire(b)
        finish.set()
        results = await asyncio.gather(first, second)
        assert all(r.isError and 'private' not in r.model_dump_json() for r in results)
        assert calls == ['slow']
        assert lease.acquire(b)['owned_by_you']
    finally:
        actor.reset(context)
        runner.close()
