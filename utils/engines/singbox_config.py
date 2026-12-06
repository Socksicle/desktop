"""sing-box 1.14 config generation: DNS, route rules, inbounds and outbounds.

Route rules use explicit actions (``route``/``reject``/``sniff``/``hijack-dns``);
bare ``outbound`` rules and the ``block`` outbound are deprecated or removed
in the 1.11-1.14 line.
"""
import ipaddress
import logging
import socket
import struct
import sys
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from .. import linux_tun
from ..lan_utils import DEFAULT_LAN_PORT
from ..server_model import ProxyProtocol, server_identity
from ..i18n import tr
from .base import check_local_port
from .singbox_outbounds import (
    _SINGBOX_OUTBOUND_BUILDERS,
    _build_singbox_hysteria2_outbound,
)

log = logging.getLogger("engine.singbox")

_debug_log_enabled = False


def set_debug_logs(enabled: bool) -> None:
    """Set the sing-box log level to full debug output (for --debug runs)."""
    global _debug_log_enabled
    _debug_log_enabled = bool(enabled)

# The wintun adapter the TUN inbound creates. The engine waits for and
# cleans up this adapter by name across restarts.
TUN_ADAPTER_NAME = "socksicle-tun"
TUN_ADDRESS = "172.19.0.1/30"

LAN_CIDRS = (
    "10.0.0.0/8",
    "172.16.0.0/12",
    "192.168.0.0/16",
    "127.0.0.0/8",
    "169.254.0.0/16",
    "224.0.0.0/4",
    "255.255.255.255/32",
    "fc00::/7",
    "fe80::/10",
    "::1/128",
    "ff00::/8",
)

_DEFAULT_DNS_SERVER = "1.1.1.1"
_DEFAULT_DIRECT_DNS_SERVER = "77.88.8.8"
_TUN_DNS_NET = ipaddress.IPv4Network("172.19.0.0/30")
_DNS_QUERY_PATH = "/dns-query"


def _checked_dns_port(port, target: str) -> int:
    port = int(port)
    if not 1 <= port <= 65535:
        raise ValueError(f"invalid DNS port in: {target}")
    return port


def _set_domain_resolver(entry: dict, host: str) -> None:
    """Resolve a domain-hosted DNS server via local DNS.

    Without this the server host would be resolved with the tunnel's
    default resolver, i.e. through the very DNS server being dialed.
    """
    try:
        ipaddress.ip_address(host)
    except ValueError:
        entry["domain_resolver"] = "local-dns"


def _build_singbox_dns_server(dns_target: str, tag: str = "remote-dns",
                              detour: str = "proxy") -> dict:
    """Build a sing-box 1.12+ DNS server entry from a DoH/DoT/UDP address.

    Raises ValueError for an unsupported scheme or an invalid port so a bad
    custom DNS setting fails config generation instead of engine startup.
    """
    target = (dns_target or "").strip()

    if target.startswith(("https://", "tls://")):
        parsed = urlparse(target)
        host = parsed.hostname or ""
        if not host:
            raise ValueError(f"invalid DNS address: {dns_target}")
        if parsed.port is not None:
            _checked_dns_port(parsed.port, target)
        if target.startswith("https://"):
            entry: dict = {
                "tag": tag,
                "type": "https",
                "server": host,
                "path": parsed.path or _DNS_QUERY_PATH,
                "detour": detour,
            }
            if parsed.port is not None:
                entry["server_port"] = parsed.port
        else:
            entry = {
                "tag": tag,
                "type": "tls",
                "server": host,
                "server_port": parsed.port or 853,
                "detour": detour,
            }
        _set_domain_resolver(entry, host)
        return entry

    address = target.removeprefix("udp://")
    if "://" in address:
        raise ValueError(f"unsupported DNS scheme: {dns_target}")
    if not address:
        raise ValueError(f"invalid DNS address: {dns_target}")

    port = 53
    if address.startswith("["):
        # [2001:db8::1] or [2001:db8::1]:5353
        host, bracket, rest = address[1:].partition("]")
        if bracket and rest:
            if not rest.startswith(":"):
                raise ValueError(f"invalid DNS address: {dns_target}")
            port = _checked_dns_port(rest[1:], target)
    elif address.count(":") == 1:
        host, port_text = address.split(":", 1)
        port = _checked_dns_port(port_text, target)
    else:
        # Bare IPv4/IPv6, or a domain without a port.
        host = address
    if not host:
        raise ValueError(f"invalid DNS address: {dns_target}")

    entry = {
        "tag": tag,
        "type": "udp",
        "server": host,
        "server_port": port,
        "detour": detour,
    }
    _set_domain_resolver(entry, host)
    return entry


def _parse_resolv_conf_ipv4(path: Path) -> str | None:
    try:
        text = path.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return None
    for raw_line in text.splitlines():
        line = raw_line.split("#", 1)[0].strip()
        if not line:
            continue
        parts = line.split()
        if len(parts) >= 2 and parts[0] == "nameserver":
            try:
                addr = ipaddress.IPv4Address(parts[1])
            except ValueError:
                continue
            if addr.is_loopback or addr.is_unspecified or addr in _TUN_DNS_NET:
                continue
            return str(addr)
    return None


def _default_gateway_ipv4(route_path: Path = Path("/proc/net/route")) -> str | None:
    try:
        lines = route_path.read_text(encoding="utf-8", errors="ignore").splitlines()
    except OSError:
        return None
    for line in lines[1:]:
        cols = line.split()
        if len(cols) >= 3 and cols[1] == "00000000" and cols[2] != "00000000":
            try:
                raw = int(cols[2], 16)
                return socket.inet_ntoa(struct.pack("<I", raw))
            except (ValueError, OSError):
                continue
    return None


def _detect_linux_direct_dns() -> str:
    """Pick the host's real upstream DNS or gateway, avoiding 127.0.0.53 and TUN DNS."""
    for candidate in (Path("/run/systemd/resolve/resolv.conf"), Path("/etc/resolv.conf")):
        found = _parse_resolv_conf_ipv4(candidate)
        if found:
            return found
    return _default_gateway_ipv4() or _DEFAULT_DIRECT_DNS_SERVER


def _build_dns_servers(custom_dns=None, tun_mode: bool = False) -> list[dict]:
    servers = []
    custom = (custom_dns or "").strip()
    if custom and custom.lower() != "default":
        servers.append(_build_singbox_dns_server(custom, "remote-dns", "proxy"))
    else:
        servers.append({
            "tag": "remote-dns",
            "type": "https",
            "server": _DEFAULT_DNS_SERVER,
            "path": _DNS_QUERY_PATH,
            "detour": "proxy",
        })
    if tun_mode and sys.platform.startswith("linux"):
        # Avoid DNS loops when /etc/resolv.conf or systemd-resolved points at the TUN DNS (172.19.0.2),
        # and prefer the local/router DNS since ISPs often block external UDP/53.
        servers.append({
            "tag": "local-dns",
            "type": "udp",
            "server": _detect_linux_direct_dns(),
            "server_port": 53,
            "detour": "direct",
        })
    else:
        servers.append({
            "tag": "local-dns",
            "type": "local",
            "detour": "direct",
        })
    return servers


def _build_node_outbound(server, hy2_insecure: bool, xray_port: int | None = None) -> dict:
    """Build one node outbound; the caller assigns the node tag."""
    from .common import needs_xray_bridge
    if needs_xray_bridge(server):
        if xray_port:
            return {
                "type": "socks",
                "server": "127.0.0.1",
                "server_port": int(xray_port),
            }
        raise ValueError("sing-box does not support this server natively; xray-bridge required")
    proto = getattr(server, "protocol", ProxyProtocol.SHADOWSOCKS)
    if proto == ProxyProtocol.HYSTERIA2:
        return _build_singbox_hysteria2_outbound(server, allow_insecure=hy2_insecure)
    builder = _SINGBOX_OUTBOUND_BUILDERS.get(proto)
    if builder is None:
        raise ValueError(tr("engine.unsupported").format(engine="sing-box", proto=proto))
    return builder(server)


MUX_PROTOCOLS = ("h2mux", "smux", "yamux")
MUX_DEFAULT_PROTOCOL = "h2mux"
MUX_MAX_CONNECTIONS_DEFAULT = 4
MUX_MAX_CONNECTIONS_LIMIT = 16
_MUX_OUTBOUND_TYPES = ("shadowsocks", "vless", "vmess", "trojan")


def _build_mux_block(enabled: bool, protocol: str, max_connections) -> dict | None:
    """Validate and build the shared ``multiplex`` block, or None when off."""
    if not enabled:
        return None
    name = (protocol or MUX_DEFAULT_PROTOCOL).strip().lower()
    if name not in MUX_PROTOCOLS:
        raise ValueError(f"unsupported mux protocol: {protocol}")
    if isinstance(max_connections, bool):
        raise ValueError(f"invalid mux max connections: {max_connections}")
    try:
        limit = int(max_connections)
    except (TypeError, ValueError):
        raise ValueError(
            f"invalid mux max connections: {max_connections}") from None
    if not 1 <= limit <= MUX_MAX_CONNECTIONS_LIMIT:
        raise ValueError(f"invalid mux max connections: {max_connections}")
    return {
        "enabled": True,
        "protocol": name,
        "max_connections": limit,
        "padding": False,
    }


def _apply_tunnel_options(outbound: dict, tls_fragment: bool,
                          mux: dict | None) -> None:
    """Attach TLS fragmentation and multiplexing to one node outbound."""
    if tls_fragment:
        tls = outbound.get("tls")
        if isinstance(tls, dict):
            # sing-box 1.12+ TLS options: upstream keys only. The size/sleep
            # object used by the Android fork is not part of the stock schema.
            tls["fragment"] = True
            tls["record_fragment"] = True
            tls["fragment_fallback_delay"] = "500ms"
    if mux is None or outbound.get("type") not in _MUX_OUTBOUND_TYPES:
        return
    # XTLS Vision owns the stream layout, so mux cannot be combined with flow.
    if outbound.get("type") == "vless" and outbound.get("flow"):
        return
    outbound["multiplex"] = dict(mux)


def _generate_config(
    server,
    local_port,
    tun_mode=False,
    custom_dns=None,
    hy2_insecure: bool = False,
    available_servers: list | None = None,
    api_port: int | None = None,
    api_secret: str | None = None,
    server_tag_map_out: dict | None = None,
    tls_fragment: bool = False,
    mux_enabled: bool = False,
    mux_protocol: str = MUX_DEFAULT_PROTOCOL,
    mux_max_connections: int = MUX_MAX_CONNECTIONS_DEFAULT,
    xray_port: int | None = None,
    bypass_lan: bool = True,
    bypass_torrents: bool = False,
    routing_rules: list | None = None,
    lan_enabled: bool = False,
    lan_port: int = DEFAULT_LAN_PORT,
    lan_auth_enabled: bool = False,
    lan_username: str = "",
    lan_password: str = "",
) -> dict:
    """Generate a sing-box 1.14 JSON config.

    With ``available_servers`` a selector group plus Clash API controller is
    built so the active node can be hot-switched without restarting the
    tunnel or tearing down the TUN adapter.
    """
    mux_block = _build_mux_block(mux_enabled, mux_protocol, mux_max_connections)
    from .common import needs_xray_bridge
    active_needs_bridge = needs_xray_bridge(server)

    if available_servers and not active_needs_bridge:
        # Exclude nodes requiring xray-bridge so they do not clutter the Clash API selector
        candidates = [
            s for s in available_servers
            if not needs_xray_bridge(s)
        ]
        active_id = server_identity(server)
        if not any(server_identity(s) == active_id for s in candidates):
            candidates.insert(0, server)
    else:
        candidates = [server]
        active_id = server_identity(server)

    server_outbounds: list[dict] = []
    node_tags: list[str] = []
    server_ip_cidrs: dict[str, None] = {}
    server_domains: dict[str, None] = {}
    blocked_ip_cidrs: dict[str, None] = {}
    blocked_domains: dict[str, None] = {}
    tag_map: dict[str, str] = {}

    for candidate in candidates:
        identity = server_identity(candidate)
        if identity in tag_map:
            continue
        is_active = identity == active_id
        try:
            outbound = _build_node_outbound(candidate, hy2_insecure, xray_port=xray_port if is_active else None)
        except Exception as e:
            if is_active:
                # The selected server must never silently fall back to
                # another node: surface the failure so start() reports it.
                # ValueError keeps base.start()'s error path (a bare
                # non-ValueError would escape it and stall the UI).
                if isinstance(e, ValueError):
                    raise
                raise ValueError(str(e) or type(e).__name__) from e
            log.debug("Skipping server %s in selector outbounds: %s",
                      getattr(candidate, "name", ""), e)
            continue

        _apply_tunnel_options(outbound, tls_fragment, mux_block)
        node_tag = f"node_{len(server_outbounds)}"
        outbound["tag"] = node_tag
        outbound["domain_resolver"] = "local-dns"
        server_outbounds.append(outbound)
        node_tags.append(node_tag)
        tag_map[identity] = node_tag

        host = getattr(candidate, "host", "") or ""
        if not host:
            continue
        is_bridge = needs_xray_bridge(candidate)
        try:
            ip = ipaddress.ip_address(host)
        except ValueError:
            server_domains.setdefault(host, None)
            if tun_mode and is_bridge:
                blocked_domains.setdefault(host, None)
        else:
            cidr = f"{host}/32" if ip.version == 4 else f"{host}/128"
            server_ip_cidrs.setdefault(cidr, None)
            if tun_mode and is_bridge:
                blocked_ip_cidrs.setdefault(cidr, None)

    if server_tag_map_out is not None:
        server_tag_map_out.clear()
        server_tag_map_out.update(tag_map)

    if not server_outbounds:
        raise ValueError(tr("engine.unsupported").format(
            engine="sing-box",
            proto=getattr(server, "protocol", ProxyProtocol.SHADOWSOCKS),
        ))

    # Any active build failure raised above, so the active tag is present.
    active_tag = tag_map[active_id]

    direct_outbound = {"type": "direct", "tag": "direct", "domain_resolver": "local-dns"}
    use_selector = len(node_tags) > 1 or (api_port is not None and api_secret is not None)
    if use_selector:
        outbounds = [
            {
                "type": "selector",
                "tag": "proxy",
                "outbounds": node_tags,
                "default": active_tag,
                "interrupt_exist_connections": True,
            },
            *server_outbounds,
            direct_outbound,
        ]
    else:
        server_outbounds[0]["tag"] = "proxy"
        outbounds = [*server_outbounds, direct_outbound]

    rules: list[dict] = []
    if tun_mode:
        if sys.platform.startswith("linux"):
            # sdelay.txt architecture: nftables fast path and kernel-level
            # bypass pre-matching keep local/game traffic out of sing-box.
            bypass_procs = ["xray", "xray.exe"] if xray_port else ()
            rules.extend(linux_tun.build_pre_match_rules(
                bypass_processes=bypass_procs,
                dns_hijack_inbound="tun-in", bypass_lan=bypass_lan))
        else:
            rules.append({"action": "sniff"})
            rules.append({"inbound": ["tun-in"], "protocol": "dns",
                          "action": "hijack-dns"})
    else:
        if bypass_torrents:
            rules.append({"action": "sniff"})
        else:
            # Sniff only DNS ports so DNS traffic through the mixed inbound is
            # routed to the proxy.
            rules.append({"port": 53, "action": "sniff"})
        rules.append({"protocol": "dns", "action": "route", "outbound": "proxy"})
    rules.append({"port": 123, "action": "route", "outbound": "direct"})
    if tun_mode and xray_port:
        rules.append({"process_name": ["xray", "xray.exe"], "action": "route", "outbound": "direct"})
    if blocked_ip_cidrs:
        rules.append({"ip_cidr": list(blocked_ip_cidrs), "action": "reject"})
    if blocked_domains:
        rules.append({"domain": list(blocked_domains), "action": "reject"})
    unblocked_ips = [c for c in server_ip_cidrs if c not in blocked_ip_cidrs]
    unblocked_domains = [d for d in server_domains if d not in blocked_domains]
    if unblocked_ips:
        rules.append({"ip_cidr": unblocked_ips, "action": "route", "outbound": "direct"})
    if unblocked_domains:
        rules.append({"domain": unblocked_domains, "action": "route", "outbound": "direct"})
    if bypass_lan:
        rules.append({"ip_is_private": True, "action": "route", "outbound": "direct"})
    if bypass_torrents:
        rules.append({"protocol": "bittorrent", "action": "route", "outbound": "direct"})
    if routing_rules:
        from utils.routing_rules import build_singbox_rules
        rules.extend(build_singbox_rules(routing_rules, tun_mode=tun_mode))

    inbounds: list[dict] = []
    if tun_mode:
        exclude_cidrs = list(server_ip_cidrs)
        if bypass_lan:
            for cidr in LAN_CIDRS:
                if cidr not in exclude_cidrs:
                    exclude_cidrs.append(cidr)

        if sys.platform.startswith("linux"):
            # sing-box 1.14 TUN inbound: dns_mode hijack + auto_redirect.
            tun_inbound = linux_tun.build_tun_inbound(
                exclude_cidrs=exclude_cidrs if exclude_cidrs else None)
        else:
            tun_inbound = {
                "type": "tun",
                "tag": "tun-in",
                "interface_name": TUN_ADAPTER_NAME,
                "address": [TUN_ADDRESS],
                "dns_mode": "hijack",
                "auto_route": True,
                "strict_route": True,
                "stack": "mixed",
            }
            if exclude_cidrs:
                # Keep direct connections to the proxy endpoints outside the tunnel.
                tun_inbound["route_exclude_address"] = list(exclude_cidrs)
        inbounds.append(tun_inbound)
    inbounds.append({
        "type": "mixed",
        "tag": "mixed-in",
        "listen": "127.0.0.1",
        "listen_port": int(local_port),
    })
    if lan_enabled:
        checked_lan_port = check_local_port(lan_port)
        if checked_lan_port == int(local_port):
            raise ValueError("LAN port must differ from local port")
        lan_inbound: dict[str, Any] = {
            "type": "mixed",
            "tag": "lan-in",
            "listen": "0.0.0.0",
            "listen_port": checked_lan_port,
        }
        if lan_auth_enabled:
            if not lan_username or not lan_password:
                raise ValueError("LAN authentication requires both username and password")
            lan_inbound["users"] = [{"username": lan_username, "password": lan_password}]
        inbounds.append(lan_inbound)

    dns_rules: list[dict] = []
    if routing_rules:
        from utils.routing_rules import RoutingRule, clean_rule_value, RULE_TYPE_DOMAIN, ACTION_DIRECT
        direct_doms: list[str] = []
        direct_sufs: list[str] = []
        for r in routing_rules:
            rule = r if isinstance(r, RoutingRule) else RoutingRule.from_dict(r)
            if rule.enabled and rule.value and rule.target_type == RULE_TYPE_DOMAIN and rule.action == ACTION_DIRECT:
                v = clean_rule_value(RULE_TYPE_DOMAIN, rule.value)
                if v:
                    if v.startswith("*."):
                        direct_sufs.append(v[2:])
                    else:
                        direct_doms.append(v)
                        direct_sufs.append(f".{v}")
        if direct_doms or direct_sufs:
            d_entry: dict[str, Any] = {"server": "local-dns"}
            if direct_doms:
                d_entry["domain"] = list(dict.fromkeys(direct_doms))
            if direct_sufs:
                d_entry["domain_suffix"] = list(dict.fromkeys(direct_sufs))
            dns_rules.append(d_entry)

    dns: dict = {
        "servers": _build_dns_servers(custom_dns, tun_mode=tun_mode),
        "strategy": "prefer_ipv4",
    }
    if dns_rules:
        dns["rules"] = dns_rules
    if tun_mode:
        dns["reverse_mapping"] = True

    route: dict = {
        "rules": rules,
        "final": "proxy",
        "default_domain_resolver": "remote-dns",
    }
    if tun_mode:
        route["auto_detect_interface"] = True

    config: dict = {
        "log": {"level": "debug" if _debug_log_enabled else "warn",
                "timestamp": True},
        "dns": dns,
        "inbounds": inbounds,
        "outbounds": outbounds,
        "route": route,
    }

    if api_port is not None and api_secret is not None:
        config["experimental"] = {
            "clash_api": {
                "external_controller": f"127.0.0.1:{api_port}",
                "secret": api_secret,
                "default_mode": "rule",
            }
        }

    return config
