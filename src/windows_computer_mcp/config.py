"""Fail-closed deployment configuration. No implicit network exceptions."""
from dataclasses import dataclass, field
from ipaddress import ip_address, ip_network
import json
from pathlib import Path
import re

TAILSCALE_V4 = ip_network('100.64.0.0/10')


def host_ipv4(value: str) -> str:
    addr = ip_address(value)
    if addr.version != 4 or addr.is_unspecified or addr.is_multicast or addr.is_loopback or str(addr) == '255.255.255.255':
        raise ValueError('Expected a specific non-loopback IPv4 address')
    return str(addr)


def tailscale_ip(value: str) -> str:
    addr = ip_address(value)
    if addr.version != 4 or addr not in TAILSCALE_V4:
        raise ValueError('Expected a Tailscale IPv4 address')
    return str(addr)


def absolute_path(value: str) -> Path:
    path = Path(value)
    if not path.is_absolute():
        raise ValueError('Configuration paths must be absolute')
    return path.resolve()


@dataclass(frozen=True)
class Settings:
    bind_address: str
    allowed_client_ips: tuple[str, ...]
    token_file: Path
    data_dir: Path
    port: int = 8765
    headless: bool = False
    allowed_apps: dict = field(default_factory=dict)
    max_body_bytes: int = 1024 * 1024
    action_timeout: float = 15.0
    desktop_timeout: float = 20.0
    managed: bool = False
    server_name: str = 'Windows Computer MCP'
    idle_minutes: int = 30
    enrollment_networks: tuple[str, ...] = ()
    additional_bind_addresses: tuple[str, ...] = ()
    tls_hostname: str = ''
    tls_pem_file: Path | None = None

    @property
    def scheme(self):
        return 'https' if self.tls_hostname else 'http'

    @property
    def authorities(self):
        if self.tls_hostname:
            return [self.tls_hostname if self.port == 443 else f'{self.tls_hostname}:{self.port}']
        return [f'{a}:{self.port}' for a in (self.bind_address, *self.additional_bind_addresses)]

    @property
    def tls_options(self):
        return {'ssl_certfile': str(self.tls_pem_file)} if self.tls_hostname else {}

    @property
    def authority(self) -> str:
        return f'{self.bind_address}:{self.port}'

    @classmethod
    def load(cls, path: Path) -> 'Settings':
        raw = json.loads(Path(path).read_text(encoding='utf-8-sig'))
        if not isinstance(raw, dict) or set(raw) - set(cls.__dataclass_fields__):
            raise ValueError('Unknown configuration fields')
        for key in ('bind_address', 'allowed_client_ips', 'token_file', 'data_dir'):
            if key not in raw:
                raise ValueError(f'Missing configuration field: {key}')
        raw['bind_address'] = host_ipv4(raw['bind_address'])
        peers = raw['allowed_client_ips']
        if not isinstance(peers, list) or not peers:
            raise ValueError('At least one client IP is required')
        normalized = []
        for peer in peers:
            if not isinstance(peer, str):
                raise ValueError('Client IP must be a string')
            network = ip_network(peer, strict=True)
            if network.prefixlen != 32 or network.version != 4:
                raise ValueError('Only single IPv4 addresses or /32 are allowed')
            normalized.append(host_ipv4(str(network.network_address)))
        raw['allowed_client_ips'] = tuple(dict.fromkeys(normalized))
        if type(raw.get('managed', False)) is not bool:
            raise ValueError('managed must be boolean')
        name = raw.get('server_name', 'Windows Computer MCP')
        if not isinstance(name, str) or not 1 <= len(name.strip()) <= 80:
            raise ValueError('Server name must contain 1 to 80 characters')
        if type(raw.get('idle_minutes', 30)) is not int or not 1 <= raw.get('idle_minutes', 30) <= 1440:
            raise ValueError('Idle timeout must be 1 to 1440 minutes')
        networks = raw.get('enrollment_networks', [])
        if not isinstance(networks, list) or len(networks) > 64:
            raise ValueError('Invalid enrollment networks')
        for value in networks:
            network = ip_network(value, strict=True)
            if network.version != 4 or 0 < network.prefixlen < 8:
                raise ValueError('Use IPv4 enrollment networks (/8 or narrower), or 0.0.0.0/0 for all IPv4')
        raw['enrollment_networks'] = tuple(str(ip_network(v, strict=True)) for v in networks)
        additional = raw.get('additional_bind_addresses', [])
        if not isinstance(additional, list) or len(additional) > 8:
            raise ValueError('Invalid additional bind addresses')
        raw['additional_bind_addresses'] = tuple(dict.fromkeys(host_ipv4(v) for v in additional if v != raw['bind_address']))
        hostname = raw.get('tls_hostname', '')
        pem = raw.get('tls_pem_file')
        if hostname or pem:
            if not isinstance(hostname, str) or not re.fullmatch(r'[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.ts\.net', hostname):
                raise ValueError('Use this device\'s full Tailscale HTTPS hostname')
            tailscale_ip(raw['bind_address'])
            if raw['additional_bind_addresses'] or not raw.get('managed'):
                raise ValueError('Tailscale HTTPS requires managed mode and one Tailscale bind address')
            raw['tls_pem_file'] = absolute_path(pem)
        for key in ('token_file', 'data_dir'):
            raw[key] = absolute_path(raw[key])
        port = raw.get('port', 8765)
        if type(port) is not int or not 1 <= port <= 65535:
            raise ValueError('Port must be an integer between 1 and 65535')
        if type(raw.get('headless', False)) is not bool:
            raise ValueError('headless must be boolean')
        limit = raw.get('max_body_bytes', 1024 * 1024)
        if type(limit) is not int or not 1024 <= limit <= 4 * 1024 * 1024:
            raise ValueError('Request limit must be between 1 KiB and 4 MiB')
        for key in ('action_timeout', 'desktop_timeout'):
            if key in raw and (type(raw[key]) not in (int, float) or not 1 <= raw[key] <= 60):
                raise ValueError(f'{key} must be between 1 and 60 seconds')
        apps = raw.get('allowed_apps', {})
        if not isinstance(apps, dict):
            raise ValueError('allowed_apps must be an object')
        for app_id, app in apps.items():
            if not re.fullmatch(r'[a-zA-Z0-9_-]{1,64}', app_id) or not isinstance(app, dict):
                raise ValueError('Invalid application registration')
            if set(app) - {'executable', 'args', 'cwd'} or 'executable' not in app:
                raise ValueError('Invalid application fields')
            absolute_path(app['executable'])
            if not isinstance(app.get('args', []), list) or any(not isinstance(x, str) for x in app.get('args', [])):
                raise ValueError('Application args must be a string array')
            if app.get('cwd'):
                absolute_path(app['cwd'])
        return cls(**raw)


def load_token(path: Path) -> str:
    value = Path(path).read_text(encoding='utf-8-sig').strip()
    if not re.fullmatch(r'[A-Za-z0-9_-]{43,256}', value):
        raise ValueError('Invalid token file; generate at least 32 random bytes as base64url')
    return value
