import base64
import hashlib
import secrets
import time
from urllib.parse import parse_qs, urlsplit
import httpx
import pytest
from windows_computer_mcp.config import Settings
from windows_computer_mcp.server import create_app
from windows_computer_mcp.enrollment import EnrollmentStore


def test_unique_names_pending_and_permanent(tmp_path):
    now=[1000]
    s=EnrollmentStore(tmp_path/'db',clock=lambda:now[0],seal=lambda x:x.encode(),unseal=lambda x:x.decode())
    first=s.request('a'*43,' Banana ','192.168.0.20')
    with pytest.raises(ValueError,match='이미 사용'):
        s.request('b'*43,'banana','192.168.0.21')
    s.approve(first['request_id']);s.deny(first['request_id'])
    now[0]+=90000;s.cleanup()
    with pytest.raises(ValueError,match='이미 사용'):
        s.request('c'*43,'BANANA','192.168.0.20')
    p=s.request('d'*43,'temporary','192.168.0.20')
    s.request('e'*43,'second','192.168.0.20')
    now[0]+=601
    assert s.request('f'*43,'temporary','192.168.0.20')['request_id']!=p['request_id']
    s.close()


@pytest.mark.parametrize('https', [False, True])
async def test_browser_approval_pkce_refresh_revocation(tmp_path, https):
    token=tmp_path/'token';token.write_text('z'*43)
    settings=Settings('192.168.0.10',('192.168.0.20',),token,tmp_path/'data',managed=True,enrollment_networks=('192.168.0.0/24',))
    if https:
        from dataclasses import replace
        settings = replace(settings, bind_address='100.101.0.10', tls_hostname='test.tailnet.ts.net', tls_pem_file=tmp_path/'tls.pem')
    app=create_app(settings);rt=app.runtime
    rt.store.seal=lambda x:x.encode();rt.store.unseal=lambda x:x.decode()
    base='http://192.168.0.10:8765'
    if https:
        base = 'https://test.tailnet.ts.net:8765'
    transport=httpx.ASGITransport(app=app,client=('192.168.0.20',1234))
    async with httpx.AsyncClient(transport=transport,base_url=base) as c:
        assert 'resource_metadata' in (await c.get('/mcp')).headers['www-authenticate']
        reg=await c.post('/oauth/register',json={'redirect_uris':['http://localhost:4321/callback'],'token_endpoint_auth_method':'none'})
        assert reg.status_code==201
        cid=reg.json()['client_id']; verifier=secrets.token_urlsafe(32)
        challenge=base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b'=').decode()
        response=await c.get('/oauth/authorize',params={'client_id':cid,'redirect_uri':'http://localhost:9876/callback','response_type':'code','state':'test-state','code_challenge':challenge,'code_challenge_method':'S256','resource':base+'/mcp'})
        assert response.status_code==303
        assert ('; Secure' in response.headers['set-cookie']) == https
        connect=response.headers['location']
        page=await c.get(connect)
        assert page.status_code==200
        assert '30' not in page.text
        fid=parse_qs(urlsplit(connect).query)['flow'][0]
        csrf=rt.store.db.execute('SELECT csrf FROM oauth_flows WHERE id=?',(fid,)).fetchone()[0]
        assert (await c.post(connect,json={'name':'바나나'})).status_code==403
        response=await c.post(connect,headers={'Origin':base,'X-CSRF-Token':csrf},json={'name':'바나나'})
        assert response.json()['state']=='pending'
        status='/connect/status?flow='+fid
        assert (await c.get(status)).json()['state']=='pending'
        async with httpx.AsyncClient(transport=transport,base_url=base) as stranger:
            assert (await stranger.get(status)).status_code==400
        req=rt.store.snapshot()['requests'][0]
        rt.store.approve(req['id'])
        callback=(await c.get(status)).json()['redirect']
        q=parse_qs(urlsplit(callback).query)
        assert q['state']==['test-state']
        data={'grant_type':'authorization_code','code':q['code'][0],'code_verifier':'wrong'*10,'client_id':cid,'redirect_uri':'http://localhost:9876/callback','resource':base+'/mcp'}
        assert (await c.post('/oauth/token',data=data)).status_code==400
        data['code_verifier']=verifier
        issued=(await c.post('/oauth/token',data=data)).json()
        access=issued['access_token']
        assert (await c.post('/oauth/token',data=data)).status_code==400
        assert (await c.get('/health',headers={'Authorization':'Bearer '+access})).status_code==200
        assert rt.oauth.authenticate(access,'http://another/mcp') is None
        future=time.time()+901
        rt.store.clock=lambda:future
        assert (await c.get('/health',headers={'Authorization':'Bearer '+access})).status_code==401
        refresh={'grant_type':'refresh_token','refresh_token':issued['refresh_token'],'client_id':cid,'resource':base+'/mcp'}
        renewed=(await c.post('/oauth/token',data=refresh)).json()
        assert 'access_token' in renewed
        assert (await c.post('/oauth/token',data=refresh)).status_code==400
        rt.revoke_client(req['id'])
        assert (await c.get('/health',headers={'Authorization':'Bearer '+renewed['access_token']})).status_code==401
    rt.store.close()


def test_migration_reserves_old_names_and_rejects_conflicting_pending(tmp_path):
    path=tmp_path/'db'
    store=EnrollmentStore(path,seal=lambda x:x.encode(),unseal=lambda x:x.decode())
    a=store.request('a'*43,'Banana','192.168.0.20')
    store.approve(a['request_id']);store.deny(a['request_id'])
    store.db.execute('DROP TABLE names')
    store.db.execute('INSERT INTO requests VALUES(?,?,?,?,?,?,?,NULL)',
        ('legacy-pending','hash','192.168.0.21','banana',time.time(),'pending',time.time()+600))
    store.db.commit();store.close()
    migrated=EnrollmentStore(path)
    assert migrated.db.execute('SELECT state FROM requests WHERE id="legacy-pending"').fetchone()[0]=='denied'
    with pytest.raises(ValueError,match='이미 사용'):
        migrated.request('b'*43,'ＢＡＮＡＮＡ','192.168.0.21')
    migrated.close()
