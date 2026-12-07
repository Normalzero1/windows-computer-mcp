"""Read active local IPv4 interfaces without changing network configuration."""
from ipaddress import ip_address
import socket

import psutil


def local_addresses():
    stats = psutil.net_if_stats()
    found = {}
    for name, addresses in psutil.net_if_addrs().items():
        if name not in stats or not stats[name].isup:
            continue
        for entry in addresses:
            if entry.family != socket.AF_INET:
                continue
            ip = ip_address(entry.address)
            if ip.is_unspecified or ip.is_loopback or ip.is_multicast or ip.is_link_local or int(ip) >= 0xe0000000:
                continue
            found.setdefault(str(ip), {'address': str(ip), 'adapter': name})
    return sorted(found.values(), key=lambda item: int(ip_address(item['address'])))
