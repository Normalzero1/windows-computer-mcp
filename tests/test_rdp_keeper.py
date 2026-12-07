import json
from pathlib import Path
import pytest

from windows_computer_mcp.rdp_keeper import SessionKeepers, KeeperError


class MemoryCredentials:
    def __init__(self): self.values={}
    def write(self,key,value): self.values[key]=value
    def read(self,key): return self.values.get(key)
    def delete(self,key): self.values.pop(key,None)


@pytest.fixture
def keeper(tmp_path,monkeypatch):
    monkeypatch.setenv('APPDATA',str(tmp_path/'appdata'))
    return SessionKeepers(tmp_path,credentials=MemoryCredentials(),launch=lambda path:None,clock=lambda:1000)


def configure(keeper):
    return keeper.configure('테스트 서버','192.0.2.20','testuser','SERVER','test-only-password')['id']


def test_credentials_never_enter_profile_or_status(keeper):
    sid=configure(keeper)
    text=keeper.path(sid).read_text('utf-8')
    assert 'test-only-password' not in text and 'testuser' not in text
    secret=keeper.credentials.read('WindowsComputerMCP/RDP/'+sid)
    assert json.loads(secret)['password']=='test-only-password'
    assert 'test-only-password' not in json.dumps(keeper.snapshot())
    keeper.delete(sid)
    assert not keeper.path(sid).exists() and not keeper.credentials.values


@pytest.mark.parametrize('changes',[{'host':'127.0.0.1'},{'port':True},{'port':65536},{'password':''},{'password':'x'*1001}])
def test_invalid_connection_does_not_store_secret(keeper,changes):
    values=dict(name='host',host='192.0.2.20',username='user',domain='',password='test',port=3389)
    values.update(changes)
    with pytest.raises(ValueError):keeper.configure(**values)
    assert not keeper.credentials.values


def test_profile_path_traversal_rejected(keeper):
    with pytest.raises(KeeperError):keeper.path('../arbitrary')


def test_run_scoped_stop_and_stale_state(keeper):
    sid=configure(keeper); path=keeper.path(sid)
    path.with_suffix('.status').write_text(json.dumps({'state':'CONNECTED_FHD','run_id':'current','updated':995,'width':1920,'height':1080}))
    assert keeper.snapshot()[0]['state']=='CONNECTED_FHD'
    with pytest.raises(KeeperError):keeper.delete(sid)
    keeper.signal(sid,'stop')
    assert json.loads(path.with_suffix('.stop').read_text())=={'run_id':'current'}
    path.with_suffix('.status').write_text(json.dumps({'state':'CONNECTED_FHD','run_id':'old','updated':1}))
    with pytest.raises(KeeperError):keeper.signal(sid,'stop')
    assert keeper.snapshot()[0]['state']=='STOPPED'


def test_start_uses_nonsecret_profile_only_and_resume_is_explicit(keeper):
    sid=configure(keeper); launched=[]; keeper.launch=launched.append
    keeper.start(sid)
    assert launched==[keeper.path(sid)]
    keeper.path(sid).with_suffix('.status').write_text(json.dumps({'state':'NEEDS_ATTENTION','run_id':'current','updated':999}))
    keeper.start(sid)
    assert len(launched)==1
    assert json.loads(keeper.path(sid).with_suffix('.resume').read_text())=={'run_id':'current'}


async def test_session_endpoint_requires_local_admin_auth(keeper,tmp_path):
    import httpx
    from windows_computer_mcp.client import ClientProfiles
    from windows_computer_mcp.client_manager import ClientAdmin
    profiles=ClientProfiles(tmp_path/'client',credentials=keeper.credentials)
    app=ClientAdmin(profiles,18766)
    app.keepers=keeper
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app,client=('127.0.0.1',1)),base_url=app.origin) as client:
        body={'action':'session_create','name':'test','host':'192.0.2.20','username':'user','domain':'','password':'local-test-password'}
        assert (await client.post('/api/action',json=body,headers={'Origin':app.origin})).status_code==401
        from urllib.parse import urlsplit,parse_qs
        launch=parse_qs(urlsplit(app.launch_url()).fragment)['launch'][0]
        claimed=await client.post('/api/claim',json={'launch':launch},headers={'Origin':app.origin})
        csrf=claimed.json()['csrf']
        assert (await client.post('/api/action',json=body,headers={'Origin':app.origin})).status_code==403
        result=await client.post('/api/action',json=body,headers={'Origin':app.origin,'x-csrf-token':csrf})
        assert result.status_code==200
        status=await client.get('/api/status')
        assert len(status.json()['config']['sessions'])==1
        assert 'local-test-password' not in status.text
