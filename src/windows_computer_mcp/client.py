"""Local enrollment and registration; credentials never enter Agent configs."""
import asyncio
from contextlib import asynccontextmanager
import json
import os
from pathlib import Path
import re
import secrets
import sys
import time
import tomllib
from urllib.parse import urlsplit

import httpx


@asynccontextmanager
async def remote_connection(url, token):
    from mcp import ClientSession
    from mcp.client.streamable_http import streamable_http_client
    async with httpx.AsyncClient(headers={'Authorization':'Bearer '+token}, trust_env=False,
            follow_redirects=False, timeout=httpx.Timeout(30, read=65)) as http:
        async with streamable_http_client(url, http_client=http) as (read,write,_):
            async with ClientSession(read,write) as session:
                await session.initialize()
                yield session


def save_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + '.' + secrets.token_hex(8) + '.tmp')
    try:
        temp.write_text(json.dumps(value, indent=2, ensure_ascii=False), 'utf-8')
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)


class CredentialUnavailable(ValueError):
    pass


class Credentials:
    def read(self, target):
        import win32cred
        try:
            blob = win32cred.CredRead(target, win32cred.CRED_TYPE_GENERIC)['CredentialBlob']
            return blob.decode('utf-16-le') if isinstance(blob, bytes) else blob
        except Exception as error:
            code = getattr(error, 'winerror', error.args[0] if error.args else None)
            if code == 1168:
                return None
            if code == 1312:
                raise CredentialUnavailable('Windows에 로그인한 사용자로 AI 또는 FHD 도우미를 실행하세요. 현재 세션의 자격 증명 저장소를 사용할 수 없습니다.') from None
            raise

    def write(self, target, value):
        import win32cred
        try:
            win32cred.CredWrite({'Type': win32cred.CRED_TYPE_GENERIC, 'TargetName': target,
                'UserName': 'WindowsComputerMCP', 'CredentialBlob': value,
                'Persist': win32cred.CRED_PERSIST_LOCAL_MACHINE}, 0)
        except Exception as error:
            if getattr(error, 'winerror', error.args[0] if error.args else None) == 1312:
                raise CredentialUnavailable('Windows에 로그인한 사용자로 AI 또는 FHD 도우미를 실행하세요. 현재 세션의 자격 증명 저장소를 사용할 수 없습니다.') from None
            raise

    def delete(self, target):
        import win32cred
        try:
            win32cred.CredDelete(target, win32cred.CRED_TYPE_GENERIC, 0)
        except Exception as error:
            if getattr(error, 'winerror', error.args[0] if error.args else None) != 1168:
                raise


def validate_url(value):
    parts = urlsplit(value)
    from .config import host_ipv4
    if parts.scheme != 'http' or parts.username or parts.password or parts.query or parts.fragment or parts.path.rstrip('/') != '/mcp':
        raise ValueError('Use http://IPv4:port/mcp')
    host_ipv4(parts.hostname)
    if not parts.port:
        raise ValueError('Specify the MCP port')
    return f'http://{parts.hostname}:{parts.port}/mcp'


def bridge_command(profile):
    if getattr(sys, 'frozen', False):
        exe = Path(sys.executable).with_name('WindowsComputerBridge.exe')
        if not exe.is_file():
            raise ValueError('Bridge executable is missing')
        return str(exe), ['--profile', str(profile)]
    return sys.executable, ['-m', 'windows_computer_mcp', 'bridge', '--profile', str(profile)]


def register_agent(agent, name, profile, home=None, codex_home=None):
    if not re.fullmatch(r'[A-Za-z0-9_-]{1,64}', name):
        raise ValueError('Registration name: use letters, digits, hyphens or underscores')
    home = Path(home or Path.home())
    command, args = bridge_command(profile)
    if agent == 'claude':
        path = home / '.claude.json'
        original = path.read_bytes() if path.exists() else b''
        config = json.loads(original.decode('utf-8-sig')) if original else {}
        servers = config.setdefault('mcpServers', {})
        if name in servers:
            raise ValueError('This name is already registered; choose another name')
        servers[name] = {'type': 'stdio', 'command': command, 'args': args}
        output = json.dumps(config, indent=2, ensure_ascii=False).encode('utf-8')
    elif agent == 'codex':
        root = Path(codex_home or os.environ.get('CODEX_HOME', home / '.codex'))
        path = root / 'config.toml'
        original = path.read_bytes() if path.exists() else b''
        source = original.decode('utf-8-sig')
        config = tomllib.loads(source)
        if name in config.get('mcp_servers', {}):
            raise ValueError('This name is already registered; choose another name')
        block = '\n[mcp_servers.' + name + ']\ncommand = ' + json.dumps(command) + '\nargs = ' + json.dumps(args) + '\n'
        output = (source.rstrip() + '\n' + block).encode('utf-8')
        tomllib.loads(output.decode('utf-8'))
    else:
        raise ValueError('Unknown Agent')
    path.parent.mkdir(parents=True, exist_ok=True)
    if (path.read_bytes() if path.exists() else b'') != original:
        raise ValueError('Agent settings changed; retry registration')
    backup = path.with_name(path.name + '.wcm-' + secrets.token_hex(6) + '.bak')
    if original:
        backup.write_bytes(original)
    temp = path.with_name(path.name + '.' + secrets.token_hex(8) + '.tmp')
    try:
        temp.write_bytes(output)
        if (path.read_bytes() if path.exists() else b'') != original:
            raise ValueError('Agent settings changed; retry registration')
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)
    return str(path)


class ClientProfiles:
    def __init__(self, root, credentials=None):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self.credentials = credentials or Credentials()
        self.stop_requested = False

    def path(self, pid):
        if not isinstance(pid, str) or not re.fullmatch('[a-f0-9]{32}', pid):
            raise ValueError('Invalid profile')
        return self.root / (pid + '.json')

    def snapshot(self):
        profiles = []
        for path in sorted(self.root.glob('*.json')):
            try:
                value = json.loads(path.read_text('utf-8'))
                profiles.append({k: value.get(k) for k in ('id', 'name', 'url', 'state', 'request_id', 'registrations')})
            except (OSError, ValueError):
                continue
        return {'profiles': profiles}

    def create(self, name, url):
        if not isinstance(name, str) or not 1 <= len(name.strip()) <= 80:
            raise ValueError('Name is required')
        url = validate_url(url)
        pid = secrets.token_hex(16)
        target = 'WindowsComputerMCP/' + pid
        self.credentials.write(target + '/enrollment', secrets.token_urlsafe(32))
        profile = {'id': pid, 'name': name.strip(), 'url': url, 'state': 'new', 'target': target, 'registrations': []}
        save_json(self.path(pid), profile)
        return pid

    async def poll(self, pid):
        path = self.path(pid)
        profile = json.loads(path.read_text('utf-8'))
        if profile['state'] == 'approved':
            return {'ok': True, 'state': 'approved'}
        secret = self.credentials.read(profile['target'] + '/enrollment')
        if not secret:
            raise ValueError('Enrollment credential missing; create a new profile')
        async with httpx.AsyncClient(timeout=10, trust_env=False, follow_redirects=False) as http:
            response = await http.post(profile['url'].removesuffix('/mcp') + '/enrollment',
                                       json={'secret':secret, 'name':profile['name']})
            if response.status_code != 200:
                raise ValueError(f'Enrollment HTTP {response.status_code}; check server address, allowed network and pending request')
            result = response.json()
            profile.update(state=result['state'], request_id=result['request_id'])
            if result['state'] == 'approved':
                self.credentials.write(profile['target'], result['token'])
                save_json(path, profile)
                await http.post(profile['url'].removesuffix('/mcp') + '/enrollment/ack', json={'secret':secret})
                self.credentials.delete(profile['target'] + '/enrollment')
            else:
                save_json(path, profile)
        return {'ok': True, 'state': profile['state']}

    async def verify(self, pid):
        profile = json.loads(self.path(pid).read_text('utf-8'))
        token = self.credentials.read(profile['target'])
        if not token:
            raise ValueError('Server approval is required first')
        async with asyncio.timeout(25):
            async with remote_connection(profile['url'],token) as client:
                names = {t.name for t in (await client.list_tools()).tools}
                if 'control_acquire' not in names:
                    raise ValueError('Server does not support managed control')
                result = await client.call_tool('control_status')
                if result.isError:
                    raise ValueError('Server status check failed')
        return {'ok': True, 'message': '인증·MCP 초기화·도구 목록·상태 확인 성공. 화면 사용권은 획득하지 않았습니다.'}

    async def register(self, pid, agent, name):
        await self.verify(pid)
        path = self.path(pid)
        destination = register_agent(agent, name, path)
        profile = json.loads(path.read_text('utf-8'))
        profile['registrations'].append({'agent':agent,'name':name})
        save_json(path,profile)
        return {'ok':True,'message':f'{agent}에 {name} 등록 완료. 실행 중인 Agent에서 MCP를 다시 연결하세요.', 'path':destination}
