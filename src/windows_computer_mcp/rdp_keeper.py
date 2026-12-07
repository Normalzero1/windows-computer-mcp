"""Local-only configuration for the Windows RDP session keeper."""
import json
import os
from pathlib import Path
import re
import secrets
import socket
import subprocess
import sys
import time

from .client import Credentials, save_json
from .config import host_ipv4


class KeeperError(ValueError):
    pass


def executable():
    if getattr(sys, 'frozen', False):
        path = Path(sys.executable).with_name('WindowsComputerSession.exe')
    else:
        path = Path(__file__).resolve().parents[2]/'native'/'bin'/'WindowsComputerSession.exe'
    if not path.is_file():
        raise KeeperError('세션 도우미 EXE가 없습니다. 새 설치 패키지로 FHD 세션 도우미를 업데이트하세요.')
    return path


class SessionKeepers:
    def __init__(self, root, credentials=None, launch=None, clock=time.time):
        self.root = Path(root)/'sessions'
        self.root.mkdir(parents=True, exist_ok=True)
        self.credentials = credentials or Credentials()
        self.launch = launch or self._launch
        self.clock = clock

    def path(self, sid):
        if not isinstance(sid, str) or not re.fullmatch('[a-f0-9]{32}', sid):
            raise KeeperError('올바른 세션을 선택하세요.')
        return self.root/(sid+'.json')

    def configure(self, name, host, username, domain, password, port=3389):
        if any(not isinstance(v, str) for v in (name,host,username,domain,password)):
            raise KeeperError('연결 정보를 확인하세요.')
        if not 1 <= len(name.strip()) <= 80 or not 1 <= len(username.strip()) <= 256 or len(domain) > 255:
            raise KeeperError('이름과 Windows 계정을 확인하세요.')
        if not password or len(password) > 1000 or '\x00' in password:
            raise KeeperError('Windows 계정 암호를 입력하세요. PIN은 사용할 수 없습니다.')
        host = host_ipv4(host)
        if type(port) is not int or not 1 <= port <= 65535:
            raise KeeperError('RDP 포트를 확인하세요.')
        if any(s['host']==host and s['port']==port for s in self.snapshot()):
            raise KeeperError('같은 서버의 세션이 이미 등록되어 있습니다. 기존 세션을 사용하거나 삭제 후 다시 등록하세요.')
        import psutil
        local = {a.address for values in psutil.net_if_addrs().values() for a in values if a.family == socket.AF_INET}
        if host in local:
            raise KeeperError('이 PC 자신이 아닌 MCP 서버 주소를 입력하세요. 세션 도우미는 별도 PC에서 실행합니다.')
        sid = secrets.token_hex(16)
        target = 'WindowsComputerMCP/RDP/'+sid
        secret = json.dumps({'username':username.strip(),'domain':domain.strip(),'password':password},ensure_ascii=False)
        # Windows generic credentials have a 2560-byte blob limit.
        if len(secret.encode('utf-16-le')) > 2560:
            raise KeeperError('계정 정보의 길이가 Windows 저장소 제한을 초과합니다.')
        self.credentials.write(target,secret)
        try:
            save_json(self.path(sid),{'id':sid,'name':name.strip(),'host':host,'port':port,'credential_target':target})
        except BaseException:
            self.credentials.delete(target)
            raise
        return {'ok':True,'id':sid,'message':'계정을 저장했습니다. FHD 세션 시작을 누르세요.'}

    def snapshot(self):
        values=[]
        for path in self.root.glob('*.json'):
            if not re.fullmatch('[a-f0-9]{32}',path.stem):
                continue
            try:
                item=json.loads(path.read_text('utf-8'))
                state=json.loads(path.with_suffix('.status').read_text('utf-8-sig')) if path.with_suffix('.status').exists() else {}
                fresh=self.clock()-state.get('updated',0) < 15
                values.append({k:item[k] for k in ('id','name','host','port')} | {
                    'state':state.get('state','STOPPED') if fresh else 'STOPPED',
                    'message':state.get('message','') if fresh else '',
                    'width':state.get('width'), 'height':state.get('height'),
                    'autostart':self.startup_path(item['id']).is_file(),
                })
            except (OSError,ValueError,KeyError,TypeError):
                continue
        return values

    def _launch(self, path):
        subprocess.Popen([str(executable()),'--profile',str(path)],
                         creationflags=subprocess.CREATE_NO_WINDOW,close_fds=True)

    def start(self, sid):
        path=self.path(sid)
        if not path.is_file():
            raise KeeperError('저장된 세션이 없습니다.')
        current=next((s for s in self.snapshot() if s['id']==sid),None)
        if current and current['state'] not in ('STOPPED','ERROR'):
            return self.signal(sid,'resume' if current['state']=='NEEDS_ATTENTION' else 'show')
        self.launch(path)
        return {'ok':True,'message':'1920×1080 RDP 연결을 요청했습니다. 첫 연결의 인증 안내는 세션 창에서 확인하세요.'}

    def signal(self, sid, command):
        if command not in ('stop','show','resume'):
            raise KeeperError('지원하지 않는 동작입니다.')
        path=self.path(sid)
        try:
            state=json.loads(path.with_suffix('.status').read_text('utf-8-sig'))
            if self.clock()-state['updated'] >= 15:
                raise ValueError()
            save_json(path.with_suffix('.'+command),{'run_id':state['run_id']})
        except (OSError,ValueError,KeyError,TypeError):
            raise KeeperError('실행 중인 세션 도우미가 없습니다.') from None
        return {'ok':True,'message':'세션 도우미에 요청을 전달했습니다.'}

    def startup_path(self,sid):
        self.path(sid)
        return Path(os.environ['APPDATA'])/'Microsoft/Windows/Start Menu/Programs/Startup'/('WindowsComputerSession-'+sid+'.lnk')

    def autostart(self,sid,enabled):
        if type(enabled) is not bool:
            raise KeeperError('자동 시작 설정을 확인하세요.')
        profile=self.path(sid)
        if not profile.is_file():
            raise KeeperError('저장된 세션이 없습니다.')
        shortcut=self.startup_path(sid)
        if enabled:
            from win32com.client import Dispatch
            shortcut.parent.mkdir(parents=True,exist_ok=True)
            item=Dispatch('WScript.Shell').CreateShortCut(str(shortcut))
            item.Targetpath=str(executable())
            item.Arguments=subprocess.list2cmdline(['--profile',str(profile)])
            item.WorkingDirectory=str(executable().parent)
            item.Description='Windows Computer MCP FHD session keeper'
            item.Save()
        else:
            shortcut.unlink(missing_ok=True)
        return {'ok':True,'message':'이 PC에 로그인할 때 자동 시작합니다.' if enabled else '로그인 자동 시작을 해제했습니다.'}

    def delete(self,sid):
        path=self.path(sid)
        current=next((s for s in self.snapshot() if s['id']==sid),None)
        if current and current['state'] not in ('STOPPED','ERROR'):
            raise KeeperError('세션 도우미를 먼저 중지한 뒤 삭제하세요.')
        self.startup_path(sid).unlink(missing_ok=True)
        self.credentials.delete('WindowsComputerMCP/RDP/'+sid)
        for suffix in ('.json','.status','.stop','.show','.resume'):
            path.with_suffix(suffix).unlink(missing_ok=True)
        return {'ok':True,'message':'저장된 세션과 Windows 계정 암호를 삭제했습니다.'}
