import json

import httpx
import pytest

from windows_computer_mcp.admin import LocalAdmin
from windows_computer_mcp.config import Settings
from windows_computer_mcp.server import create_app


@pytest.mark.parametrize('networks', [['192.168.0.0/24'], ['0.0.0.0/0']])
async def test_first_range_opens_enrollment_without_restart(tmp_path, networks):
    token = tmp_path / 'token'
    token.write_text('a' * 43)
    config = tmp_path / 'server.json'
    config.write_text(json.dumps(dict(bind_address='100.101.0.10', allowed_client_ips=['100.101.0.10'],
        token_file=str(token), data_dir=str(tmp_path/'data'), managed=True, enrollment_networks=[])))
    app = create_app(Settings.load(config))
    app.runtime.store.seal = lambda value: value.encode()
    admin = LocalAdmin(app.runtime, config, 8766)
    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app, client=('192.168.0.25', 1234)),
                                     base_url='http://100.101.0.10:8765') as c:
            assert (await c.post('/enrollment', json={'name':'new-client','secret':'b'*43})).status_code == 403
            result = admin.action({'action':'settings','settings':{'enrollment_networks':networks}})
            assert not result['restart_required']
            assert app.runtime.enrollment_open
            registration = await c.post('/oauth/register',json={'redirect_uris':['http://127.0.0.1:4567/callback']})
            assert registration.status_code == 201
            authorization = await c.get('/oauth/authorize',params={'client_id':registration.json()['client_id'],
                'redirect_uri':'http://127.0.0.1:4567/callback','response_type':'code','code_challenge_method':'S256',
                'code_challenge':'a'*43,'state':'test'})
            assert authorization.status_code == 303
            assert (await c.post('/enrollment', json={'name':'new-client','secret':'b'*43})).status_code == 200
            assert (await c.get('/mcp')).status_code == 401  # Network access still requires authentication.
            admin.action({'action':'enrollment','value':False})
            admin.action({'action':'settings','settings':{'enrollment_networks':[]}})
            admin.action({'action':'settings','settings':{'enrollment_networks':networks}})
            assert not app.runtime.enrollment_open  # Respect deliberate operator closure.
            assert (await c.post('/enrollment', json={'name':'other','secret':'c'*43})).status_code == 403
    finally:
        app.runtime.store.close()


@pytest.mark.parametrize('peer', ['10.10.1.3','172.21.64.3','192.168.0.7','100.101.0.21','203.0.113.25'])
async def test_all_ipv4_range_can_be_added_and_removed_live(tmp_path, peer):
    token = tmp_path/'token'; token.write_text('a'*43)
    config = tmp_path/'server.json'
    config.write_text(json.dumps(dict(bind_address='100.101.0.10', allowed_client_ips=['100.101.0.10'],
        token_file=str(token),data_dir=str(tmp_path/'data'),managed=True,enrollment_networks=[])))
    app = create_app(Settings.load(config)); admin = LocalAdmin(app.runtime,config,8766)
    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app,client=(peer,1234)),base_url='http://100.101.0.10:8765') as c:
            path='/.well-known/oauth-authorization-server'
            assert (await c.get(path)).status_code==403
            admin.action({'action':'settings','settings':{'enrollment_networks':['0.0.0.0/0']}})
            assert (await c.get(path)).status_code==200
            admin.action({'action':'settings','settings':{'enrollment_networks':[]}})
            assert (await c.get(path)).status_code==403
    finally:
        app.runtime.store.close()


async def test_saved_allowlist_applies_to_existing_app_without_restart(tmp_path):
    token = tmp_path / 'token'
    token.write_text('a' * 43)
    raw = dict(bind_address='100.101.0.10', allowed_client_ips=['100.101.0.10'],
               token_file=str(token), data_dir=str(tmp_path/'data'), managed=True,
               enrollment_networks=['192.168.0.0/24'])
    config = tmp_path / 'server.json'
    config.write_text(json.dumps(raw))
    app = create_app(Settings.load(config))
    admin = LocalAdmin(app.runtime, config, 8766)
    try:
        transport = httpx.ASGITransport(app=app, client=('100.101.0.21', 1234))
        async with httpx.AsyncClient(transport=transport, base_url='http://100.101.0.10:8765') as c:
            path = '/.well-known/oauth-authorization-server'
            assert (await c.get(path)).status_code == 403
            result = admin.action({'action':'settings','settings':{'enrollment_networks':['100.64.0.0/10']}})
            assert result['ok']
            assert (await c.get(path)).status_code == 200
            assert app.runtime.settings.enrollment_networks == ('100.64.0.0/10',)
            rt = app.runtime
            rt.sessions['existing'] = 'client'
            rt.session_peers['existing'] = '100.101.0.21'
            rt.session_seen['existing'] = 1
            rt.leases.set_open(True)
            rt.leases.acquire(('client', 'existing'))
            admin.action({'action':'settings','settings':{'enrollment_networks':[]}})
            assert (await c.get(path)).status_code == 403
            assert not app.runtime.enrollment_open
            assert not rt.sessions
            assert rt.leases.owner is None
            before = config.read_bytes()
            import pytest
            with pytest.raises(ValueError):
                admin.action({'action':'settings','settings':{'enrollment_networks':['not-a-cidr']}})
            assert config.read_bytes() == before
            assert rt.settings.enrollment_networks == ()
    finally:
        app.runtime.store.close()
