"""Browser enrollment for public local MCP clients (authorization code + S256).

HTTP is an explicit LAN deployment choice, tested separately from normative
OAuth HTTPS requirements. Never claims TLS protection for these endpoints.
"""
import base64
import hashlib
import html
import json
import re
import secrets
import time
from urllib.parse import parse_qs, urlencode, urlsplit

from starlette.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from .enrollment import fingerprint

PUBLIC_PATHS = {'/.well-known/oauth-protected-resource', '/.well-known/oauth-protected-resource/mcp',
                '/.well-known/oauth-authorization-server', '/oauth/register', '/oauth/authorize',
                '/oauth/token', '/connect', '/connect/status', '/connect.js', '/connect.css'}


def redirect_ok(uri):
    if not isinstance(uri, str) or len(uri)>2048:
        return False
    try:
        p=urlsplit(uri)
        return p.scheme=='http' and p.hostname in ('localhost','127.0.0.1','::1') and not p.username and not p.password and not p.fragment and p.port != 0
    except ValueError:
        return False


def same_redirect(registered, actual):
    # RFC 8252: loopback callback ports are chosen for each client login.
    if not redirect_ok(actual): return False
    a,b=urlsplit(registered),urlsplit(actual)
    return (a.scheme,a.hostname,a.path,a.query)==(b.scheme,b.hostname,b.path,b.query)


class BrowserEnrollment:
    def __init__(self, runtime):
        self.rt=runtime; self.store=runtime.store; self.db=self.store.db; self.rates={}
        self.db.executescript('''
          CREATE TABLE IF NOT EXISTS oauth_clients(id TEXT PRIMARY KEY, metadata TEXT NOT NULL, created REAL NOT NULL);
          CREATE TABLE IF NOT EXISTS oauth_flows(id TEXT PRIMARY KEY, cookie TEXT NOT NULL, csrf TEXT NOT NULL,
            client TEXT NOT NULL, redirect TEXT NOT NULL, state TEXT NOT NULL, challenge TEXT NOT NULL,
            resource TEXT NOT NULL, expires REAL NOT NULL, request_id TEXT, code TEXT, consumed INTEGER NOT NULL DEFAULT 0);
          CREATE TABLE IF NOT EXISTS oauth_tokens(digest TEXT PRIMARY KEY, kind TEXT NOT NULL, principal TEXT NOT NULL,
            client TEXT NOT NULL, resource TEXT NOT NULL, expires REAL NOT NULL);
        ''')

    def cleanup(self):
        now=self.store.clock()
        with self.db:
            self.db.execute('DELETE FROM oauth_flows WHERE expires<?',(now,))
            self.db.execute('DELETE FROM oauth_tokens WHERE expires<?',(now,))
            self.db.execute('DELETE FROM oauth_clients WHERE created<? AND id NOT IN (SELECT client FROM oauth_tokens) AND id NOT IN (SELECT client FROM oauth_flows)',(now-86400,))
        self.store.cleanup()

    def limit(self, peer):
        now=self.store.clock()
        self.rates={k:[t for t in v if t>now-60] for k,v in self.rates.items() if any(t>now-60 for t in v)}
        values=self.rates.setdefault(peer,[])
        if len(values)>=20 or len(self.rates)>1000: raise ValueError('요청이 많습니다. 잠시 후 다시 신청하세요.')
        values.append(now)

    def authenticate(self, token, resource):
        row=self.db.execute('SELECT t.principal FROM oauth_tokens t JOIN clients c ON c.id=t.principal WHERE t.digest=? AND t.kind="access" AND t.expires>? AND t.resource=? AND c.revoked=0', (fingerprint(token),self.store.clock(),resource)).fetchone()
        return row['principal'] if row else None

    def issue(self, principal, client, resource):
        access,refresh=secrets.token_urlsafe(32),secrets.token_urlsafe(32)
        now=self.store.clock()
        self.db.executemany('INSERT INTO oauth_tokens VALUES(?,?,?,?,?,?)',[(fingerprint(access),'access',principal,client,resource,now+900),(fingerprint(refresh),'refresh',principal,client,resource,now+30*86400)])
        return {'access_token':access,'refresh_token':refresh,'token_type':'Bearer','expires_in':900,'scope':'computer'}

    async def handle(self, request):
        self.cleanup()
        base=str(request.base_url).rstrip('/'); resource=base+'/mcp'; path=request.url.path
        headers={'Cache-Control':'no-store','Pragma':'no-cache','Referrer-Policy':'no-referrer',
                 'X-Content-Type-Options':'nosniff','X-Frame-Options':'DENY',
                 'Content-Security-Policy':"default-src 'self'; script-src 'self'; style-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"}
        def result(data,status=200): return JSONResponse(data,status_code=status,headers=headers)
        if path.startswith('/.well-known/oauth-protected-resource'):
            return result({'resource':resource,'authorization_servers':[base],'scopes_supported':['computer']})
        if path=='/.well-known/oauth-authorization-server':
            return result({'issuer':base,'authorization_endpoint':base+'/oauth/authorize','token_endpoint':base+'/oauth/token',
                'registration_endpoint':base+'/oauth/register','response_types_supported':['code'],
                'grant_types_supported':['authorization_code','refresh_token'],'token_endpoint_auth_methods_supported':['none'],
                'code_challenge_methods_supported':['S256'],'scopes_supported':['computer']})
        from .security import audit_peer
        peer=audit_peer.get()
        try:
            if path in ('/connect.css','/connect.js'):
                from pathlib import Path
                return Response((Path(__file__).parent/'web'/path[1:]).read_bytes(),media_type='text/css' if path.endswith('css') else 'text/javascript',headers=headers)
            if path=='/oauth/register':
                self.limit(peer)
                data=await request.json()
                if not isinstance(data,dict): raise ValueError('JSON 객체가 필요합니다.')
                redirects=data.get('redirect_uris',[])
                if not isinstance(redirects,list) or not 1<=len(redirects)<=5 or not all(redirect_ok(x) for x in redirects):
                    return result({'error':'invalid_redirect_uri'},400)
                if data.get('token_endpoint_auth_method','none')!='none': return result({'error':'invalid_client_metadata'},400)
                if self.db.execute('SELECT count(*) FROM oauth_clients').fetchone()[0]>=1000: return result({'error':'temporarily_unavailable'},503)
                cid=secrets.token_urlsafe(24); metadata={'redirect_uris':redirects,'token_endpoint_auth_method':'none','grant_types':['authorization_code','refresh_token'],'response_types':['code']}
                with self.db:self.db.execute('INSERT INTO oauth_clients VALUES(?,?,?)',(cid,json.dumps(metadata),self.store.clock()))
                return result(dict(metadata,client_id=cid,client_id_issued_at=int(self.store.clock())),201)
            if path=='/oauth/authorize':
                self.limit(peer)
                q=request.query_params; client=self.db.execute('SELECT metadata FROM oauth_clients WHERE id=?',(q.get('client_id'),)).fetchone()
                if not self.rt.enrollment_open: raise ValueError('지금은 새 접속 신청을 받지 않습니다. 관리자에게 문의하세요.')
                if not client or not any(same_redirect(x,q.get('redirect_uri','')) for x in json.loads(client['metadata'])['redirect_uris']): raise ValueError('등록되지 않은 인증 요청입니다. AI에서 MCP 인증을 다시 시작하세요.')
                if q.get('response_type')!='code' or q.get('code_challenge_method')!='S256' or not re.fullmatch('[A-Za-z0-9_-]{43}',q.get('code_challenge','')): raise ValueError('S256 인증 요청이 필요합니다.')
                if q.get('resource',resource)!=resource or q.get('scope','computer')!='computer' or len(q.get('state',''))>2048: raise ValueError('인증 대상 또는 권한이 올바르지 않습니다.')
                if self.db.execute('SELECT count(*) FROM oauth_flows').fetchone()[0]>=1000: raise ValueError('신청이 많습니다. 잠시 후 다시 시도하세요.')
                fid=secrets.token_hex(16); cookie=secrets.token_urlsafe(32); csrf=secrets.token_urlsafe(32)
                with self.db:self.db.execute('INSERT INTO oauth_flows VALUES(?,?,?,?,?,?,?,?,?,NULL,NULL,0)',(fid,fingerprint(cookie),csrf,q['client_id'],q['redirect_uri'],q.get('state',''),q['code_challenge'],resource,self.store.clock()+600))
                response=RedirectResponse('/connect?flow='+fid,status_code=303,headers=headers)
                response.set_cookie('wcm_enroll_'+fid,cookie,httponly=True,secure=request.url.scheme=='https',samesite='lax',max_age=600,path='/connect')
                return response
            if path=='/oauth/token':
                self.limit(peer)
                raw=await request.body()
                data={k:v[0] for k,v in parse_qs(raw.decode()).items() if len(v)==1}
                cid=data.get('client_id','')
                if data.get('grant_type')=='authorization_code':
                    code=data.get('code',''); verifier=data.get('code_verifier','')
                    if not re.fullmatch(r'[A-Za-z0-9._~-]{43,128}',verifier):return result({'error':'invalid_grant'},400)
                    row=self.db.execute('SELECT * FROM oauth_flows WHERE code=? AND consumed=0',(fingerprint(code),)).fetchone()
                    challenge=base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b'=').decode()
                    if not row or row['client']!=cid or row['redirect']!=data.get('redirect_uri') or row['resource']!=data.get('resource',resource) or row['resource']!=resource or not secrets.compare_digest(row['challenge'],challenge): return result({'error':'invalid_grant'},400)
                    client=self.db.execute('SELECT revoked FROM clients WHERE id=?',(row['request_id'],)).fetchone()
                    if not client or client['revoked']:return result({'error':'invalid_grant'},400)
                    with self.db:
                        self.db.execute('UPDATE oauth_flows SET consumed=1 WHERE id=?',(row['id'],))
                        self.db.execute('UPDATE requests SET delivery=NULL,state="delivered" WHERE id=?',(row['request_id'],))
                        token=self.issue(row['request_id'],cid,resource)
                    return result(token)
                if data.get('grant_type')=='refresh_token':
                    digest=fingerprint(data.get('refresh_token',''))
                    row=self.db.execute('SELECT t.* FROM oauth_tokens t JOIN clients c ON c.id=t.principal WHERE t.digest=? AND t.kind="refresh" AND t.client=? AND t.resource=? AND c.revoked=0',(digest,cid,resource)).fetchone()
                    if not row or data.get('resource',resource)!=resource:return result({'error':'invalid_grant'},400)
                    with self.db:
                        self.db.execute('DELETE FROM oauth_tokens WHERE digest=?',(digest,))
                        token=self.issue(row['principal'],cid,resource)
                    return result(token)
                return result({'error':'unsupported_grant_type'},400)
            if path in ('/connect','/connect/status'):
                fid=request.query_params.get('flow',''); row=self.db.execute('SELECT * FROM oauth_flows WHERE id=?',(fid,)).fetchone()
                cookie=request.cookies.get('wcm_enroll_'+fid,'')
                if not row or row['consumed'] or not cookie or not secrets.compare_digest(row['cookie'],fingerprint(cookie)) or row['resource']!=resource:raise ValueError('신청이 만료되었거나 다른 브라우저입니다. AI에서 MCP 인증을 다시 시작하세요.')
                if request.method=='POST':
                    if request.headers.get('origin')!=base or not secrets.compare_digest(request.headers.get('x-csrf-token',''),row['csrf']):return result({'error':'요청 출처를 확인할 수 없습니다.'},403)
                    if not self.rt.enrollment_open:raise ValueError('새 신청 접수가 닫혔습니다. 관리자에게 문의하세요.')
                    if row['request_id']:raise ValueError('이미 신청했습니다. 승인 결과를 기다려주세요.')
                    data=await request.json()
                    if not isinstance(data,dict): raise ValueError('JSON 객체가 필요합니다.')
                    secret=secrets.token_urlsafe(32)
                    item=self.store.request(secret,data.get('name',''),peer)
                    with self.db:self.db.execute('UPDATE oauth_flows SET request_id=? WHERE id=?',(item['request_id'],fid))
                    self.store.record('새 접속 신청: '+data.get('name','')[:80])
                    return result({'state':'pending'})
                if path=='/connect/status':
                    req=self.db.execute('SELECT state,name FROM requests WHERE id=?',(row['request_id'],)).fetchone()
                    if not req:return result({'state':'new'})
                    if req['state']=='approved':
                        # The approval is bound to the original browser + client
                        # PKCE verifier. No bearer token enters browser storage.
                        code=secrets.token_urlsafe(32)
                        with self.db:self.db.execute('UPDATE oauth_flows SET code=? WHERE id=?',(fingerprint(code),fid))
                        callback=row['redirect']+('&' if '?' in row['redirect'] else '?')+urlencode({'code':code,'state':row['state']})
                        return result({'state':'approved','redirect':callback})
                    return result({'state':req['state'],'name':req['name']})
                body='''<!doctype html><html lang="ko"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Windows Computer MCP 연결 신청</title><link rel="stylesheet" href="/connect.css"></head><body><main><div class="brand">Windows Computer MCP</div><h1>이 컴퓨터에 연결 신청</h1><p id="server">SERVER</p><form id="enroll"><label for="nickname">사용할 닉네임</label><input id="nickname" name="nickname" maxlength="80" required placeholder="예: 바나나" autocomplete="off"><p class="hint">관리자에게 알려줄 고유 이름을 정하세요. 이미 사용한 이름은 다시 등록할 수 없습니다.</p><button>연결 신청</button></form><div id="status" role="status" aria-live="polite"></div><p id="error" role="alert"></p><p class="foot">승인 후 AI 프로그램으로 돌아갑니다. Windows 계정 암호는 입력하지 않습니다.</p><input type="hidden" id="csrf" value="CSRF"></main><script src="/connect.js"></script></body></html>'''
                return HTMLResponse(body.replace('SERVER',html.escape(self.rt.settings.server_name)).replace('CSRF',html.escape(row['csrf'])),headers=headers)
            return result({'error':'not_found'},404)
        except (ValueError,TypeError,KeyError,UnicodeError) as e:
            return result({'error':str(e) if isinstance(e,ValueError) else '입력값을 확인하세요.'},400)
