"""Helpers for LAN Proxy Gateway address discovery, credentials, and URIs."""
import ipaddress
import logging
import secrets
import socket
from urllib.parse import quote

log = logging.getLogger(__name__)

DEFAULT_LAN_PORT = 2080
_TUN_NET = ipaddress.IPv4Network("172.19.0.0/30")
_PASSWORD_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz23456789"


def _is_usable_lan_ipv4(ip_str: str) -> bool:
    try:
        addr = ipaddress.IPv4Address(ip_str)
    except ValueError:
        return False
    if addr.is_loopback or addr.is_link_local or addr.is_unspecified or addr.is_multicast:
        return False
    if addr in _TUN_NET:
        return False
    return addr.is_private


def _lan_preference_key(ip_str: str, preferred_ip: str | None) -> tuple[int, str]:
    if preferred_ip and ip_str == preferred_ip:
        return (0, ip_str)
    if ip_str.startswith("192.168."):
        return (1, ip_str)
    if ip_str.startswith("10."):
        return (2, ip_str)
    if ip_str.startswith("172."):
        return (3, ip_str)
    return (4, ip_str)


def _probe_default_route_ip() -> str | None:
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("8.8.8.8", 80))
            ip_str = s.getsockname()[0]
            return ip_str if _is_usable_lan_ipv4(ip_str) else None
    except OSError:
        return None


def get_lan_ips() -> list[str]:
    """Return usable private IPv4 addresses on this host, most likely LAN IP first."""
    candidates: set[str] = set()
    preferred = _probe_default_route_ip()
    if preferred:
        candidates.add(preferred)

    try:
        infos = socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET)
        for info in infos:
            ip_str = info[4][0]
            if isinstance(ip_str, str) and _is_usable_lan_ipv4(ip_str):
                candidates.add(ip_str)
    except OSError as e:
        log.debug("Failed to enumerate host addresses: %s", e)

    return sorted(candidates, key=lambda ip: _lan_preference_key(ip, preferred))


def get_primary_lan_ip() -> str | None:
    """Return the primary LAN IPv4 address, or None if unavailable."""
    ips = get_lan_ips()
    return ips[0] if ips else None


def build_socks5_uri(
    host: str,
    port: int,
    username: str = "",
    password: str = "",
    remark: str = "Socksicle LAN",
) -> str:
    """Build a standard socks5:// share URI for QR import on mobile clients."""
    auth_part = ""
    if username and password:
        auth_part = f"{quote(username, safe='')}:{quote(password, safe='')}@"
    frag = f"#{quote(remark, safe='')}" if remark else ""
    return f"socks5://{auth_part}{host}:{int(port)}{frag}"


def generate_lan_password(length: int = 12) -> str:
    """Generate a random alphanumeric password for LAN proxy authentication."""
    return "".join(secrets.choice(_PASSWORD_ALPHABET) for _ in range(max(8, int(length))))
