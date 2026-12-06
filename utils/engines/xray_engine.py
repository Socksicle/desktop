"""Xray-core engine implementation.

Manages xray binary discovery, config generation, and process lifecycle.
"""
import logging
from pathlib import Path

from ..server_model import ProxyProtocol
from ..i18n import tr
from .base import ProxyEngine, EngineType, CheckResult
from . import common

log = logging.getLogger("engine.xray")

_TARGET_MAP = {
    ("windows", "amd64"): "windows-64",
    ("windows", "x86_64"): "windows-64",
    ("windows", "arm64"): "windows-arm64-v8a",
    ("windows", "aarch64"): "windows-arm64-v8a",
    ("linux", "amd64"): "linux-64",
    ("linux", "x86_64"): "linux-64",
    ("linux", "arm64"): "linux-arm64-v8a",
    ("linux", "aarch64"): "linux-arm64-v8a",
    ("darwin", "amd64"): "macos-64",
    ("darwin", "x86_64"): "macos-64",
    ("darwin", "arm64"): "macos-arm64-v8a",
    ("darwin", "aarch64"): "macos-arm64-v8a",
}

def _detect_target():
    return common._detect_target(_TARGET_MAP)


def _binary_name():
    return common._binary_name("xray")


def _find_binary() -> Path | None:
    return common._find_binary("xray")


def _check_usable(path) -> "CheckResult":
    return common._check_usable(path, "xray")


def _build_xray_stream_settings(server) -> dict:
    """Build streamSettings for VLESS/VMess outbounds."""
    transport = (getattr(server, 'transport', 'tcp') or 'tcp').lower()
    if transport == "splithttp":
        transport = "xhttp"
    elif transport == "mkcp":
        transport = "kcp"

    if transport in ('http', 'h2', 'h3', 'quic'):
        raise ValueError(
            f"Xray 26+ does not support '{transport}' transport (removed in Xray 26; use XHTTP instead)"
        )

    stream = {"network": transport}

    security = (getattr(server, 'security', 'none') or 'none').lower()
    fp = getattr(server, 'fingerprint', 'chrome')
    sni = getattr(server, 'server_name', '') or getattr(server, 'host', '')
    host_header = getattr(server, 'host_header', '')
    path = getattr(server, 'path', '')

    if security == 'tls':
        stream["security"] = "tls"
        tls_settings = {}
        if sni:
            tls_settings["serverName"] = sni
        if fp:
            tls_settings["fingerprint"] = fp
        alpn = getattr(server, 'alpn', None)
        if alpn:
            if isinstance(alpn, str):
                alpn = [p.strip() for p in alpn.split(',') if p.strip()]
            tls_settings["alpn"] = list(alpn)
        pcs = getattr(server, 'pinned_peer_cert_sha256', '') or getattr(server, 'pcs', '')
        if pcs:
            tls_settings["pinnedPeerCertSha256"] = pcs
        pcn = (
            getattr(server, 'verify_peer_cert_by_name', '')
            or getattr(server, 'verifyPeerCertByName', '')
            or getattr(server, 'pcn', '')
            or getattr(server, 'vcn', '')
        )
        if pcn:
            tls_settings["verifyPeerCertByName"] = pcn
        stream["tlsSettings"] = tls_settings
    elif security == 'reality':
        stream["security"] = "reality"
        reality_settings = {}
        if sni:
            reality_settings["serverName"] = sni
        if fp:
            reality_settings["fingerprint"] = fp
        pbk = getattr(server, 'public_key', '') or getattr(server, 'password', '')
        sid = getattr(server, 'short_id', '')
        spx = getattr(server, 'spider_x', '')
        if pbk:
            reality_settings["publicKey"] = pbk
        if sid:
            reality_settings["shortId"] = sid
        if spx:
            reality_settings["spiderX"] = spx
        alpn = getattr(server, 'alpn', None)
        if alpn:
            if isinstance(alpn, str):
                alpn = [p.strip() for p in alpn.split(',') if p.strip()]
            reality_settings["alpn"] = list(alpn)
        stream["realitySettings"] = reality_settings

    if transport == 'ws':
        ws_settings = {}
        if path:
            ws_settings["path"] = path
        if host_header:
            ws_settings["headers"] = {"Host": host_header}
        stream["wsSettings"] = ws_settings
    elif transport == 'grpc':
        grpc_settings = {}
        if path:
            grpc_settings["serviceName"] = path
        stream["grpcSettings"] = grpc_settings
    elif transport == 'xhttp':
        mode = getattr(server, 'xhttp_mode', 'auto') or 'auto'
        if mode not in ("auto", "packet-up", "stream-up", "stream-one"):
            raise ValueError(f"Invalid XHTTP mode: {mode}")
        xhttp_settings = {"mode": mode}
        if path:
            xhttp_settings["path"] = path
        if host_header:
            xhttp_settings["host"] = host_header
        stream["xhttpSettings"] = xhttp_settings
    elif transport == 'kcp':
        kcp_settings = {}
        header_type = getattr(server, 'header_type', '')
        seed = getattr(server, 'seed', '')
        if header_type:
            kcp_settings["header"] = {"type": header_type}
        if seed:
            kcp_settings["seed"] = seed
        if kcp_settings:
            stream["kcpSettings"] = kcp_settings
    elif transport == 'httpupgrade':
        hu_settings = {}
        if path:
            hu_settings["path"] = path
        if host_header:
            hu_settings["host"] = host_header
        stream["httpupgradeSettings"] = hu_settings
    elif transport == 'tcp':
        header_type = getattr(server, 'header_type', '')
        if header_type:
            stream["tcpSettings"] = {"header": {"type": header_type}}

    return stream


def _build_xray_vless_outbound(server) -> dict:
    """Generate outbound dict for a VLESS server."""
    transport = (getattr(server, 'transport', 'tcp') or 'tcp').lower()
    if transport == "splithttp":
        transport = "xhttp"
    elif transport == "mkcp":
        transport = "kcp"
    security = (getattr(server, 'security', 'none') or 'none').lower()
    flow = getattr(server, 'flow', '') or ''
    user = {
        "id": getattr(server, 'uuid', ''),
        "encryption": getattr(server, 'encryption', 'none') or 'none',
    }
    if flow and transport in ('tcp', 'raw') and security in ('tls', 'reality'):
        user["flow"] = flow

    settings = {
        "vnext": [{
            "address": server.host,
            "port": int(server.port),
            "users": [user]
        }]
    }
    return {
        "tag": "proxy",
        "protocol": "vless",
        "settings": settings,
        "streamSettings": _build_xray_stream_settings(server),
    }


def _build_xray_vmess_outbound(server) -> dict:
    """Generate outbound dict for a VMess server."""
    settings = {
        "vnext": [{
            "address": server.host,
            "port": int(server.port),
            "users": [{
                "id": getattr(server, 'uuid', ''),
                "alterId": int(getattr(server, 'alter_id', 0) or 0),
                "security": getattr(server, 'vmess_security', 'auto') or 'auto',
            }]
        }]
    }
    return {
        "tag": "proxy",
        "protocol": "vmess",
        "settings": settings,
        "streamSettings": _build_xray_stream_settings(server),
    }


def _build_xray_ss_outbound(server) -> dict:
    """Generate outbound dict for a Shadowsocks server."""
    return {
        "tag": "proxy",
        "protocol": "shadowsocks",
        "settings": {
            "servers": [{
                "address": server.host,
                "port": int(server.port),
                "method": server.method,
                "password": server.password,
            }]
        },
        "streamSettings": {"network": "tcp"},
    }


def _build_xray_trojan_outbound(server) -> dict:
    """Generate outbound dict for a Trojan server."""
    return {
        "tag": "proxy",
        "protocol": "trojan",
        "settings": {
            "servers": [{
                "address": server.host,
                "port": int(server.port),
                "password": getattr(server, "password", "") or "",
            }]
        },
        "streamSettings": _build_xray_stream_settings(server),
    }


def _build_xray_proxy_server_entry(server) -> dict:
    entry: dict = {
        "address": server.host,
        "port": int(server.port),
    }
    user = getattr(server, "username", "") or ""
    pwd = getattr(server, "password", "") or ""
    if user or pwd:
        entry["users"] = [{"user": user, "pass": pwd}]
    return entry


def _build_xray_socks_outbound(server) -> dict:
    """Generate outbound dict for a SOCKS proxy server."""
    return {
        "tag": "proxy",
        "protocol": "socks",
        "settings": {"servers": [_build_xray_proxy_server_entry(server)]},
        "streamSettings": {"network": "tcp"},
    }


def _build_xray_http_outbound(server) -> dict:
    """Generate outbound dict for an HTTP/HTTPS proxy server."""
    outbound: dict = {
        "tag": "proxy",
        "protocol": "http",
        "settings": {"servers": [_build_xray_proxy_server_entry(server)]},
    }
    if (getattr(server, "security", "none") or "none").lower() == "tls":
        tls_settings: dict = {}
        sni = getattr(server, "server_name", "") or server.host
        if sni:
            tls_settings["serverName"] = sni
        if getattr(server, "insecure", False):
            tls_settings["allowInsecure"] = True
        outbound["streamSettings"] = {
            "network": "tcp",
            "security": "tls",
            "tlsSettings": tls_settings,
        }
    else:
        outbound["streamSettings"] = {"network": "tcp"}
    return outbound


_XRAY_OUTBOUND_BUILDERS = {
    ProxyProtocol.SHADOWSOCKS: _build_xray_ss_outbound,
    ProxyProtocol.VLESS: _build_xray_vless_outbound,
    ProxyProtocol.VMESS: _build_xray_vmess_outbound,
    ProxyProtocol.TROJAN: _build_xray_trojan_outbound,
    ProxyProtocol.SOCKS: _build_xray_socks_outbound,
    ProxyProtocol.HTTP: _build_xray_http_outbound,
}


def _generate_config(server, local_port, custom_dns=None,
                     routing_rules: list | None = None,
                     bypass_torrents: bool = False,
                     lan_enabled: bool = False,
                     lan_port: int = 2080,
                     lan_auth_enabled: bool = False,
                     lan_username: str = "",
                     lan_password: str = "") -> dict:
    """Generate xray JSON config for a single proxy server."""
    protocol = getattr(server, 'protocol', ProxyProtocol.SHADOWSOCKS)
    builder = _XRAY_OUTBOUND_BUILDERS.get(protocol)
    if builder is None:
        raise ValueError(tr("engine.unsupported").format(engine="Xray", proto=protocol))
    outbound = builder(server)

    cfg = {
        "log": {"loglevel": "warning"},
        "inbounds": [
            {
                "tag": "socks-in",
                "listen": "127.0.0.1",
                "port": int(local_port),
                "protocol": "socks",
                "settings": {"udp": True, "auth": "noauth"},
                "sniffing": {
                    "enabled": True,
                    "destOverride": ["http", "tls", "bittorrent"] if bypass_torrents else ["http", "tls"],
                }
            }
        ],
        "outbounds": [
            outbound,
            {
                "tag": "direct",
                "protocol": "freedom"
            },
        ],
        "routing": {
            "domainStrategy": "IPIfNonMatch",
            "rules": [],
        }
    }
    if lan_enabled:
        from .base import check_local_port
        checked_lan_port = check_local_port(lan_port)
        if checked_lan_port == int(local_port):
            raise ValueError("LAN port must differ from local port")
        lan_socks_settings: dict = {"udp": True}
        if lan_auth_enabled:
            if not lan_username or not lan_password:
                raise ValueError("LAN authentication requires both username and password")
            lan_socks_settings["auth"] = "password"
            lan_socks_settings["accounts"] = [{"user": lan_username, "pass": lan_password}]
        else:
            lan_socks_settings["auth"] = "noauth"
        cfg["inbounds"].append({
            "tag": "socks-lan-in",
            "listen": "0.0.0.0",
            "port": checked_lan_port,
            "protocol": "socks",
            "settings": lan_socks_settings,
            "sniffing": {
                "enabled": True,
                "destOverride": ["http", "tls", "bittorrent"] if bypass_torrents else ["http", "tls"],
            },
        })

    if custom_dns and custom_dns.strip() and custom_dns.strip().lower() != "default":
        target = custom_dns.strip()
        if target.startswith("https://"):
            dns_server = target
        elif target.startswith("tls://"):
            # Xray has no DoT nameserver; passing tls:// through yields a broken
            # UDP lookup, and rewriting it to tcp:// silently drops the
            # encryption the user selected.
            raise ValueError(f"Xray does not support DNS-over-TLS: {target}")
        elif target.startswith("udp://"):
            dns_server = target.replace("udp://", "")
        else:
            dns_server = target
        cfg["dns"] = {
            "servers": [dns_server, "localhost"]
        }

    if bypass_torrents:
        cfg["routing"]["rules"].append({
            "type": "field",
            "protocol": ["bittorrent"],
            "outboundTag": "direct",
        })

    if routing_rules:
        from utils.routing_rules import build_xray_rules
        extra_rules = build_xray_rules(routing_rules)
        cfg["routing"]["rules"].extend(extra_rules)
        if any(r.get("outboundTag") == "blocked" for r in extra_rules):
            if not any(o.get("tag") == "blocked" for o in cfg["outbounds"]):
                cfg["outbounds"].append({"tag": "blocked", "protocol": "blackhole"})

    return cfg


class XrayEngine(ProxyEngine):
    engine_type = EngineType.XRAY

    def __init__(self):
        super().__init__()
        self.custom_dns = None
        self.bypass_torrents = False

    def find_binary(self):
        return _find_binary()

    def check_usable(self, path):
        return _check_usable(path)

    def build_config(self, server):
        return _generate_config(server, self.local_port, custom_dns=self.custom_dns,
                                routing_rules=getattr(self, "routing_rules", None),
                                bypass_torrents=self.bypass_torrents,
                                lan_enabled=bool(getattr(self, "lan_enabled", False)),
                                lan_port=getattr(self, "lan_port", 2080),
                                lan_auth_enabled=bool(getattr(self, "lan_auth_enabled", False)),
                                lan_username=getattr(self, "lan_username", ""),
                                lan_password=getattr(self, "lan_password", ""))

    def build_args(self, server):
        return super().build_args(server, ["run", "-c"], "xray-")

    def version_args(self):
        return ["version"]

    def process_name(self):
        return "xray"


