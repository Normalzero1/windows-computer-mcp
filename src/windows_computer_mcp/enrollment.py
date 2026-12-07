"""Bounded enrollment queue and individually revocable credentials."""
import hashlib
import re
import secrets
import sqlite3
import time
import unicodedata
from pathlib import Path


def fingerprint(value):
    return hashlib.sha256(value.encode('ascii')).hexdigest()


def nickname(value):
    if not isinstance(value, str):
        raise ValueError('닉네임을 입력하세요.')
    name = unicodedata.normalize('NFKC', value).strip()
    if not 1 <= len(name) <= 80 or any(unicodedata.category(c).startswith('C') for c in name):
        raise ValueError('닉네임은 보이지 않는 문자 없이 1~80자로 입력하세요.')
    return name, name.casefold()


def protect(value):
    import win32crypt
    try:
        return win32crypt.CryptProtectData(value.encode('ascii'), 'WindowsComputerMCP', None, None, None, 0)
    except Exception:
        raise ValueError('Windows user profile protection is unavailable; run the server in its owner logon session') from None


def unprotect(value):
    import win32crypt
    return win32crypt.CryptUnprotectData(value, None, None, None, 0)[1].decode('ascii')


class EnrollmentStore:
    def __init__(self, path, clock=time.time, seal=protect, unseal=unprotect):
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path)
        self.db.row_factory = sqlite3.Row
        self.clock, self.seal, self.unseal = clock, seal, unseal
        self.db.executescript('''
            CREATE TABLE IF NOT EXISTS requests (
                id TEXT PRIMARY KEY, secret TEXT UNIQUE NOT NULL, ip TEXT NOT NULL,
                name TEXT NOT NULL, created REAL NOT NULL, state TEXT NOT NULL,
                expires REAL NOT NULL, delivery BLOB);
            CREATE TABLE IF NOT EXISTS clients (
                id TEXT PRIMARY KEY, name TEXT NOT NULL, ip TEXT NOT NULL,
                digest TEXT UNIQUE NOT NULL, once_only INTEGER NOT NULL,
                expires REAL, revoked INTEGER NOT NULL DEFAULT 0);
            CREATE TABLE IF NOT EXISTS presets (ip TEXT PRIMARY KEY, name TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS names (name_key TEXT PRIMARY KEY, request_id TEXT NOT NULL, permanent INTEGER NOT NULL DEFAULT 0);
            CREATE TABLE IF NOT EXISTS admin_events (id INTEGER PRIMARY KEY, timestamp REAL NOT NULL, message TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS operator_switches (
                name TEXT PRIMARY KEY, enabled INTEGER NOT NULL CHECK(enabled IN (0,1)));
        ''')
        # Never rename or delete existing registrations during migration. Reserve
        # every previously approved name, including revoked registrations.
        with self.db:
            for row in self.db.execute('SELECT id,name FROM clients').fetchall():
                key = unicodedata.normalize('NFKC', row['name']).strip().casefold()
                self.db.execute('INSERT OR IGNORE INTO names VALUES(?,?,1)', (key, row['id']))
                self.db.execute('UPDATE names SET permanent=1 WHERE name_key=?', (key,))
            for row in self.db.execute('SELECT id,name FROM requests WHERE state="pending" ORDER BY created,id').fetchall():
                key = unicodedata.normalize('NFKC', row['name']).strip().casefold()
                self.db.execute('INSERT OR IGNORE INTO names VALUES(?,?,0)', (key, row['id']))
                reserved = self.db.execute('SELECT request_id FROM names WHERE name_key=?', (key,)).fetchone()[0]
                if reserved != row['id']:
                    self.db.execute('UPDATE requests SET state="denied",delivery=NULL WHERE id=?', (row['id'],))
        self.rates = {}

    def load_switch(self, name, default=False):
        row = self.db.execute('SELECT enabled FROM operator_switches WHERE name=?', (name,)).fetchone()
        return row['enabled'] == 1 if row else default

    def save_switch(self, name, value):
        if type(value) is not bool:
            raise ValueError('Expected boolean')
        with self.db:
            self.db.execute('INSERT OR REPLACE INTO operator_switches VALUES(?,?)', (name, int(value)))

    def cleanup(self):
        now = self.clock()
        with self.db:
            self.db.execute('UPDATE requests SET state="expired",delivery=NULL WHERE expires < ? AND state IN ("pending","approved")', (now,))
            self.db.execute('DELETE FROM requests WHERE expires < ?', (now - 86400,))
            self.db.execute('UPDATE clients SET revoked=1 WHERE expires IS NOT NULL AND expires < ?', (now,))
            self.db.execute('DELETE FROM names WHERE permanent=0 AND request_id NOT IN (SELECT id FROM requests WHERE state="pending")')

    def request(self, secret, name, ip):
        if not isinstance(secret, str) or not re.fullmatch(r'[A-Za-z0-9_-]{43,128}', secret):
            raise ValueError('Invalid enrollment secret')
        name, name_key = nickname(name)
        self.cleanup()
        digest = fingerprint(secret)
        old = self.db.execute('SELECT * FROM requests WHERE secret=?', (digest,)).fetchone()
        if old:
            if old['ip'] != ip:
                raise ValueError('Enrollment peer changed; start a new request')
            return self.poll(secret, ip)
        now = self.clock()
        self.rates = {p: [t for t in times if t > now - 60] for p, times in self.rates.items() if any(t > now - 60 for t in times)}
        attempts = self.rates.setdefault(ip, [])
        if len(attempts) >= 5 or len(self.rates) > 1000:
            raise ValueError('Too many enrollment requests')
        attempts.append(now)
        if self.db.execute('SELECT count(*) FROM requests WHERE state="pending"').fetchone()[0] >= 100:
            raise ValueError('Enrollment queue is full')
        rid = secrets.token_hex(12)
        try:
            with self.db:
                self.db.execute('INSERT INTO names VALUES(?,?,0)', (name_key,rid))
                self.db.execute('INSERT INTO requests VALUES(?,?,?,?,?,?,?,NULL)', (rid, digest, ip, name, now, 'pending', now + 600))
        except sqlite3.IntegrityError:
            raise ValueError('이미 사용 중인 이름입니다. 다른 닉네임을 입력하세요.') from None
        return self.poll(secret, ip)

    def poll(self, secret, ip):
        self.cleanup()
        row = self.db.execute('SELECT * FROM requests WHERE secret=? AND ip=?', (fingerprint(secret), ip)).fetchone()
        if not row:
            raise ValueError('Unknown enrollment request')
        result = {'request_id': row['id'], 'state': row['state'], 'code': row['id'][:8]}
        if row['state'] == 'approved' and row['delivery']:
            result['token'] = self.unseal(row['delivery'])
            result['client_id'] = row['id']
        return result

    def acknowledge(self, secret, ip):
        with self.db:
            self.db.execute('UPDATE requests SET delivery=NULL,state="delivered" WHERE secret=? AND ip=? AND state="approved"', (fingerprint(secret), ip))

    def approve(self, rid, once=False):
        self.cleanup()
        row = self.db.execute('SELECT * FROM requests WHERE id=? AND state="pending"', (rid,)).fetchone()
        if not row:
            raise ValueError('Pending request not found')
        token = secrets.token_urlsafe(32)
        has_oauth = self.db.execute("SELECT 1 FROM sqlite_master WHERE name='oauth_flows'").fetchone()
        oauth = has_oauth and self.db.execute('SELECT 1 FROM oauth_flows WHERE request_id=?', (rid,)).fetchone()
        # OAuth exchanges a one-use authorization code with PKCE. Only the
        # legacy bridge needs a DPAPI-protected bearer token delivery blob.
        delivery = None if oauth else self.seal(token)
        with self.db:
            self.db.execute('INSERT INTO clients VALUES(?,?,?,?,?,?,0)', (rid, row['name'], row['ip'], fingerprint(token), int(once), self.clock()+600 if once else None))
            self.db.execute('UPDATE requests SET state="approved",expires=?,delivery=? WHERE id=?', (self.clock()+600, delivery, rid))
            self.db.execute('UPDATE names SET permanent=1 WHERE request_id=?', (rid,))

    def deny(self, rid):
        with self.db:
            self.db.execute('UPDATE requests SET state="denied",delivery=NULL WHERE id=?', (rid,))
            self.db.execute('UPDATE clients SET revoked=1 WHERE id=?', (rid,))
            self.db.execute('DELETE FROM names WHERE request_id=? AND permanent=0', (rid,))

    def record(self, message):
        with self.db:
            self.db.execute('INSERT INTO admin_events(timestamp,message) VALUES(?,?)', (self.clock(),message))
            self.db.execute('DELETE FROM admin_events WHERE id NOT IN (SELECT id FROM admin_events ORDER BY id DESC LIMIT 500)')

    def activity(self):
        return [dict(r) for r in self.db.execute('SELECT timestamp,message FROM admin_events ORDER BY id DESC LIMIT 50')]

    def authenticate(self, token):
        self.cleanup()
        row = self.db.execute('SELECT id FROM clients WHERE digest=? AND revoked=0', (fingerprint(token),)).fetchone()
        return row['id'] if row else None

    def acquired(self, cid):
        with self.db:
            self.db.execute('UPDATE clients SET expires=NULL WHERE id=?', (cid,))

    def ended(self, cid):
        with self.db:
            self.db.execute('UPDATE clients SET revoked=1 WHERE id=? AND once_only=1', (cid,))

    def snapshot(self):
        self.cleanup()
        return {'requests': [dict(r) for r in self.db.execute('SELECT id,ip,name,created,state FROM requests ORDER BY created DESC LIMIT 100')],
                'clients': [dict(r) for r in self.db.execute('SELECT id,name,ip,once_only,revoked FROM clients ORDER BY name')],
                'presets': [dict(r) for r in self.db.execute('SELECT ip,name FROM presets')]}

    def preset(self, ip, name):
        from .config import host_ipv4
        ip = host_ipv4(ip)
        if not isinstance(name, str) or not 1 <= len(name.strip()) <= 80:
            raise ValueError('Name must contain 1 to 80 characters')
        with self.db:
            self.db.execute('INSERT OR REPLACE INTO presets VALUES(?,?)', (ip, name.strip()))

    def close(self):
        self.db.close()
