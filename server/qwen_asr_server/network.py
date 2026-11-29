from __future__ import annotations
import ipaddress
import re
import socket
from urllib.parse import urlsplit
import psutil

def server_hosts(config=None):
    hosts={'localhost','127.0.0.1'}
    name=socket.gethostname().lower().rstrip('.')
    if re.fullmatch(r'[a-z0-9_.-]+',name):
        hosts.add(name)
        hosts.add(name.split('.')[0]+'.local')
    for addresses in psutil.net_if_addrs().values():
        for address in addresses:
            if address.family==socket.AF_INET:
                ip=ipaddress.ip_address(address.address)
                if not ip.is_unspecified:hosts.add(str(ip))
    from .config import settings
    from .broadcast import public_url
    try:
        hosts.add(urlsplit(public_url((config or settings()).get('broadcast_public_url', ''))).hostname)
    except ValueError:
        pass
    return hosts

def origin_allowed(origin,config,hosts):
    if not origin:return False
    try:
        parsed=urlsplit(origin)
        ports={'http':{config['port'],config['web_port']},'https':{config['web_tls_port']} if config['web_tls_enabled'] else set()}
        from .broadcast import public_url
        try:
            public = urlsplit(public_url(config.get('broadcast_public_url', '')))
            same_public = (parsed.scheme, parsed.hostname, parsed.port or (443 if parsed.scheme == 'https' else 80)) == (public.scheme, public.hostname, public.port or (443 if public.scheme == 'https' else 80))
        except ValueError:
            same_public = False
        return ((same_public or (parsed.scheme in ports and parsed.hostname in hosts and (parsed.port or (443 if parsed.scheme == 'https' else 80)) in ports[parsed.scheme]))
                and parsed.username is None and parsed.password is None and not parsed.path
                and not parsed.query and not parsed.fragment)
    except ValueError:return False

def lan_addresses():
    return sorted(host for host in server_hosts() if host!='127.0.0.1' and re.fullmatch(r'[0-9.]+',host)
                  and ipaddress.ip_address(host).is_private and not ipaddress.ip_address(host).is_loopback
                  and not ipaddress.ip_address(host).is_link_local and not host.startswith('198.18.'))
