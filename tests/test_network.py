import configparser
from dataclasses import asdict
import json
from pathlib import Path
import socket
import subprocess
from types import SimpleNamespace

import httpx

from windows_computer_mcp.admin import LocalAdmin
from windows_computer_mcp.config import Settings
from windows_computer_mcp.network import local_addresses
from windows_computer_mcp.server import create_app


def test_active_interface_addresses(monkeypatch):
    import psutil
    monkeypatch.setattr(psutil, 'net_if_stats', lambda: {name: SimpleNamespace(isup=up) for name, up in [('LAN',True),('VPN',True),('offline',False)]})
    def ip(address, family=socket.AF_INET):
        return SimpleNamespace(address=address, family=family)
    monkeypatch.setattr(psutil, 'net_if_addrs', lambda: {
        'LAN':[ip('192.168.0.10'),ip('127.0.0.1'),ip('169.254.1.1'),ip('0.0.0.0'),ip('::1',socket.AF_INET6)],
        'VPN':[ip('100.101.0.11'),ip('192.168.0.10')], 'offline':[ip('10.0.0.1')]})
    assert local_addresses() == [{'address':'100.101.0.11','adapter':'VPN'},{'address':'192.168.0.10','adapter':'LAN'}]


async def test_console_network_discovery_validation_and_saved_settings(tmp_path, monkeypatch):
    token = tmp_path/'token'
    token.write_text('a'*43)
    settings = Settings('192.168.0.10',('192.168.0.10',),token,tmp_path/'data',managed=True)
    config = tmp_path/'server.json'
    config.write_text(json.dumps(asdict(settings), default=str))
    app = create_app(settings)
    admin = LocalAdmin(app.runtime, config, 8766)
    addresses = [{'address':'192.168.0.10','adapter':'LAN'},{'address':'100.101.0.11','adapter':'VPN'}]
    monkeypatch.setattr('windows_computer_mcp.admin.local_addresses',lambda:addresses)
    assert not app.runtime.enrollment_open
    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=admin,client=('127.0.0.1',1234)),base_url=admin.origin) as c:
            assert (await c.get('/api/network')).status_code == 401
            h = {'Origin':admin.origin}
            claim=await c.post('/api/claim',headers=h,json={'launch':admin.launch_url().split('#launch=')[1]})
            h['X-CSRF-Token']=claim.json()['csrf']
            assert (await c.get('/api/network')).json()['addresses']==addresses
            assert not (await c.post('/api/action',headers=h,json={'action':'enrollment','value':True})).json()['ok']
            changes={'bind_address':'100.101.0.11','additional_bind_addresses':['192.168.0.10'],'enrollment_networks':['192.168.0.0/24']}
            assert (await c.post('/api/action',headers=h,json={'action':'settings','settings':changes})).json()['ok']
            assert (await c.get('/api/status')).json()['config']['bind_address']=='100.101.0.11'
            assert app.runtime.settings.bind_address=='192.168.0.10'  # Pending until restart.
            before=config.read_bytes()
            changes['bind_address']='192.168.9.99'
            assert not (await c.post('/api/action',headers=h,json={'action':'settings','settings':changes})).json()['ok']
            assert config.read_bytes()==before
    finally:
        app.runtime.store.close()


def test_installer_discovers_real_addresses_in_unicode_ini(tmp_path):
    target=tmp_path/'addresses.ini'
    root=Path(__file__).parents[1]
    result=subprocess.run(['powershell.exe','-NoProfile','-NonInteractive','-ExecutionPolicy','Bypass','-File',str(root/'scripts/discover-addresses.ps1'),'-OutputPath',str(target)],capture_output=True)
    assert result.returncode==0,result.stderr
    ini=configparser.ConfigParser()
    ini.read(target,encoding='utf-16')
    count=ini.getint('Network','Count')
    actual={entry['address'] for entry in local_addresses()}
    assert {ini[f'IP{i}']['Address'] for i in range(count)}==actual
    assert all(ini[f'IP{i}']['Selected']=='0' for i in range(count))
