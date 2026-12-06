import base64
import binascii
import ipaddress
import json
import logging
import os
import re
import secrets
import tempfile
import urllib.error
import urllib.request
from urllib.parse import quote, urlparse

from .platform_utils import get_config_dir, get_socksicle_user_agent
from .i18n import tr
from . import twinsock

log = logging.getLogger(__name__)


USER_AGENT_PRESETS = {
    "socksicle": get_socksicle_user_agent(),
    "sing-box": "sing-box/1.14.3",
    "mihomo": "Mihomo/1.19.32",
    "clash_verge": "ClashVerge/2.5.8",
    "hiddify": "Hiddify/4.1.1",
    "v2rayn": "v2rayN/7.25.6",
    "flclash": "FlClash/0.9.1",
    "karing": "karing/1.2.26",
    "nekobox": "NekoBox/4.0.1",
    "nekoray": "NekoRay/4.0.1",
    "mihomo_party": "MihomoParty/1.5.0",
    "v2rayng": "v2rayNG/2.3.11",
    "happ": "Happ/4.6.0",
    "clash": "Clash.Meta",
    "shadowrocket": "Shadowrocket/2.2.0",
    "incy": "InCY/1.0.0",
    "curl": "curl/7.88.0",
    "shadowsocks": "ShadowsocksWindows/4.4.1.0",
    "chrome": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    "firefox": "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:133.0) Gecko/20100101 Firefox/133.0",
}


def get_installation_id(settings):
    """Return stable per-installation ID for the X-hwid header."""
    install_id = str(settings.get("installation_id") or "").strip()
    if not install_id:
        install_id = secrets.token_hex(16)
        settings["installation_id"] = install_id
    return install_id


def _subscriptions_path():
    return get_config_dir() / "subscriptions.json"


def _parse_traffic_header(info_str: str) -> dict | None:
    parts = dict(p.split('=', 1) for p in info_str.replace(' ', '').split(';') if '=' in p)
    try:
        return {
            'used': int(parts.get('upload', 0)) + int(parts.get('download', 0)),
            'total': int(parts.get('total', 0)),
            'expire': int(parts.get('expire', 0)),
        }
    except (ValueError, TypeError):
        return None


def _decode_maybe_base64(value: str) -> str:
    """Return UTF-8 text for 'base64:<...>' header values (de-facto panel convention);
    any other value passes through unchanged."""
    if not isinstance(value, str):
        return value
    val = value.strip()
    if not val.startswith("base64:"):
        return value
    body = val[len("base64:"):].strip()
    clean = re.sub(r"\s+", "", body).replace("-", "+").replace("_", "/")
    try:
        return base64.b64decode(clean + "=" * (-len(clean) % 4)).decode("utf-8")
    except (binascii.Error, ValueError, UnicodeDecodeError):
        return value


def _extract_metadata(response):
    """Extract all supported subscription headers into a metadata dict."""
    meta = {}
    info_header = response.headers.get('Subscription-Userinfo')
    if info_header:
        meta['traffic'] = _parse_traffic_header(info_header) or {'used': 0, 'total': 0, 'expire': 0}

    for header_name, key, converter in [
        ('Profile-Update-Interval', 'profile_update_interval', int),
        ('Profile-Title', 'profile_title', str),
        ('Profile-Description', 'description', str),
        ('Support-URL', 'support_url', str),
        ('Profile-Web-Page-URL', 'profile_web_page_url', str),
        ('Announce', 'announce', str),
        ('Content-Disposition', 'content_disposition', str),
    ]:
        raw = response.headers.get(header_name)
        if raw:
            try:
                meta[key] = converter(raw)
            except (ValueError, TypeError):
                meta[key] = raw

    # Panels base64-encode UTF-8 header values with a "base64:" prefix
    for key in ('profile_title', 'announce', 'content_disposition', 'description'):
        if key in meta:
            meta[key] = _decode_maybe_base64(meta[key])

    return meta


# Decoded subscription body lines are filtered to schemes Server.from_link
# can actually parse.
_SUBSCRIPTION_LINK_SCHEMES = (
    "ss://", "vless://", "vmess://", "hysteria2://", "hy2://",
    "trojan://", "trojan-go://", "tuic://",
    "socks://", "socks5://", "socks4://", "socks4a://",
    "http-proxy://", "https-proxy://", "ssh://", "anytls://",
    "tws3://",
)

_KNOWN_DIRECTIVES = frozenset({
    "profile-title", "subscription-userinfo", "profile-update-interval",
    "support-url", "profile-web-page-url", "announce", "fallback-url",
    "profile-description", "description", "upload", "download", "total", "expire",
})


def _is_directive_line(line: str) -> bool:
    """Return True if line matches a subscription comment directive."""
    if not (line.startswith("#") or line.startswith("//")) or ":" not in line:
        return False
    key = line.lstrip("#/").split(":", 1)[0].strip().lower().replace("_", "-")
    return key in _KNOWN_DIRECTIVES or key.startswith(("profile-", "subscription-", "support-"))


def _extract_inbody_metadata(decoded_lines: list[str], meta: dict) -> None:
    """Extract in-body directives (#key: value) into subscription metadata."""
    for line in decoded_lines:
        line = line.strip()
        if not line:
            continue
        if line.startswith(_SUBSCRIPTION_LINK_SCHEMES):
            break
        if not _is_directive_line(line):
            continue
        key, val = line.lstrip("#/").split(":", 1)
        k, v = key.strip().lower().replace("_", "-"), val.strip()
        if k == "subscription-userinfo" and ("traffic" not in meta or not meta["traffic"].get("total")):
            tr_info = _parse_traffic_header(v)
            if tr_info:
                meta["traffic"] = tr_info
        elif k == "profile-title" and not meta.get("profile_title"):
            meta["profile_title"] = _decode_maybe_base64(v)
        elif k == "profile-update-interval" and "profile_update_interval" not in meta:
            try:
                meta["profile_update_interval"] = int(v)
            except (ValueError, TypeError):
                pass
        elif k == "support-url" and not meta.get("support_url"):
            meta["support_url"] = v
        elif k == "profile-web-page-url" and not meta.get("profile_web_page_url"):
            meta["profile_web_page_url"] = v
        elif k == "announce" and not meta.get("announce"):
            meta["announce"] = _decode_maybe_base64(v)
        elif k in ("profile-description", "description") and not meta.get("description"):
            meta["description"] = _decode_maybe_base64(v)
        elif k == "fallback-url" and not meta.get("fallback_url"):
            meta["fallback_url"] = v


def _extract_description(headers, decoded_lines, announce, meta):
    """Derive a subscription description from headers or body preamble."""
    desc = meta.get('description')
    if desc and not desc.startswith("base64:"):
        return desc
    if announce and not announce.startswith("base64:"):
        if announce.strip() and not re.fullmatch(r'https?://\S*', announce):
            return announce
    preamble = []
    for line in decoded_lines:
        line = line.strip()
        if line.startswith(_SUBSCRIPTION_LINK_SCHEMES):
            break
        if not line or line.startswith("base64:") or _is_directive_line(line):
            continue
        preamble.append(line.lstrip("#/").strip())
        if len(preamble) >= 10:
            break
    preamble = [p for p in preamble if p]
    return " ".join(preamble)


def _try_parse_sip008_json(content):
    """Try to parse content as SIP008 JSON. Returns (ss_links, meta) or None."""
    try:
        data = json.loads(content)
    except (json.JSONDecodeError, ValueError):
        return None

    if not isinstance(data, dict) or data.get('version') != 1:
        return None

    servers = data.get('servers', [])
    if not isinstance(servers, list):
        return None

    ss_links = []
    for srv in servers:
        if not isinstance(srv, dict):
            continue
        raw_host = srv.get('server')
        if not isinstance(raw_host, str):
            continue
        host = raw_host.strip()
        if not host or any(c in host for c in ' \t\r\n/#?@'):
            continue
        try:
            ip = ipaddress.ip_address(host.strip('[]'))
            if ip.version == 6:
                host = f"[{ip}]"
            else:
                host = str(ip)
        except ValueError:
            if ':' in host:
                continue

        raw_port = srv.get('server_port', 443)
        if isinstance(raw_port, bool):
            continue
        try:
            port = int(raw_port)
        except (TypeError, ValueError):
            continue
        if not 1 <= port <= 65535:
            continue

        method = srv.get('method', '')
        if not isinstance(method, str) or not method.strip():
            continue
        method = method.strip()

        password = srv.get('password', '')
        if not isinstance(password, str):
            password = str(password) if password is not None else ''

        userinfo_b64 = base64.urlsafe_b64encode(
            f"{method}:{password}".encode('utf-8')
        ).decode('ascii').rstrip('=')

        link = f"ss://{userinfo_b64}@{host}:{port}"

        plugin = srv.get('plugin', '')
        plugin_opts = srv.get('plugin_opts', '')
        if isinstance(plugin, str) and plugin.strip():
            raw_plugin = plugin.strip()
            if isinstance(plugin_opts, str) and plugin_opts.strip():
                raw_plugin += ";" + plugin_opts.strip()
            escaped = raw_plugin.replace('\\', '\\\\').replace(';', '\\;').replace('=', '\\=')
            link += "/?plugin=" + quote(escaped, safe='')

        remarks = srv.get('remarks', '')
        if isinstance(remarks, str) and remarks.strip():
            link += "#" + quote(remarks.strip(), safe='')
        elif remarks and not isinstance(remarks, (list, dict, set, tuple)):
            try:
                rem_str = str(remarks).strip()
                if rem_str:
                    link += "#" + quote(rem_str, safe='')
            except (ValueError, TypeError, UnicodeError) as e:
                log.debug("Skipping invalid server remarks %r: %s", remarks, e)

        ss_links.append(link)

    meta = {}
    if 'bytes_used' in data or 'bytes_remaining' in data:
        try:
            used = int(data.get('bytes_used', 0))
            remaining = int(data.get('bytes_remaining', 0))
            meta['traffic'] = {
                'used': used,
                'total': used + remaining,
                'expire': 0,
            }
        except (ValueError, TypeError):
            meta['traffic'] = {'used': 0, 'total': 0, 'expire': 0}

    return ss_links, meta


_last_fetch_errors: dict[str, str] = {}


def get_last_fetch_error(url: str) -> str | None:
    """Return the last recorded fetch error for a URL."""
    return _last_fetch_errors.get(url)


from .subscription_fetch import (
    MAX_SUBSCRIPTION_NODES,
    _BlockedSubscription,
    _open_subscription_request,
    _read_limited_body,
    _require_public_url,
    _safe_url_host,
    format_subscription_error,
)


def _refuse(url, message):
    log.warning("Blocked subscription fetch for host %s: %s", _safe_url_host(url), message)
    if len(_last_fetch_errors) >= 50:
        _last_fetch_errors.pop(next(iter(_last_fetch_errors)), None)
    _last_fetch_errors[url] = message
    return [], {"error": message}


def parse_subscription(url, settings=None):
    """Fetch and parse a shadowsocks subscription.

    Args:
        url: Subscription URL.
        settings: Optional dict with keys:
            - user_agent_key: str key from USER_AGENT_PRESETS
            - fake_hwid: bool whether to send X-hwid header
            - hwid_value: str custom HWID value (if empty, stable installation_id)

    Returns (ss_links, metadata_dict).

    Supports:
    - Base64-encoded link lists (standard)
    - SIP008 JSON format
    - Extended HTTP headers for metadata
    """
    settings = settings or {}
    parsed = urlparse(url)
    if parsed.scheme.lower() == "http":
        return _refuse(url, tr("sub.http_only"))
    if parsed.scheme.lower() != "https":
        log.warning("Blocked subscription URL with scheme: %s", parsed.scheme)
        return [], {}
    try:
        _require_public_url(url)
        ua_key = settings.get("user_agent_key", "socksicle")
        user_agent = USER_AGENT_PRESETS.get(ua_key, get_socksicle_user_agent())

        headers = {'User-Agent': user_agent}

        if settings.get("fake_hwid", False):
            hwid_val = settings.get("hwid_value", "").strip()
            if not hwid_val:
                hwid_val = get_installation_id(settings)
            headers['X-hwid'] = hwid_val

        raw_timeout = settings.get("sub_request_timeout", 10)
        if isinstance(raw_timeout, bool):
            req_timeout = 10.0
        else:
            try:
                req_timeout = max(3.0, min(60.0, float(raw_timeout)))
            except (TypeError, ValueError):
                req_timeout = 10.0

        req = urllib.request.Request(url, headers=headers)
        with _open_subscription_request(req, timeout=req_timeout) as response:
            raw_content = _read_limited_body(response, timeout=req_timeout).decode('utf-8').strip()
            content_type = response.headers.get('Content-Type', '')

            meta = _extract_metadata(response)

            is_json = (
                'application/json' in content_type
                or (raw_content.startswith('{') and raw_content.endswith('}'))
            )
            if is_json:
                result = _try_parse_sip008_json(raw_content)
                if result is not None:
                    ss_links, json_meta = result
                    if len(ss_links) > MAX_SUBSCRIPTION_NODES:
                        raise _BlockedSubscription(
                            tr("sub.too_many_nodes").format(
                                count=len(ss_links), max=MAX_SUBSCRIPTION_NODES))
                    meta.update(json_meta)
                    return ss_links, meta

            try:
                clean_b64 = re.sub(r'\s+', '', raw_content).replace('-', '+').replace('_', '/')
                padded_b64 = clean_b64 + '=' * (-len(clean_b64) % 4)
                decoded_content = base64.b64decode(padded_b64).decode('utf-8', errors='replace')
            except Exception as e:
                log.warning("Base64 decode failed, using raw content: %s", e)
                decoded_content = raw_content

            decoded_lines = decoded_content.splitlines()
            _extract_inbody_metadata(decoded_lines, meta)
            if 'description' not in meta or not meta['description']:
                meta['description'] = _extract_description(
                    headers, decoded_lines, meta.get('announce', ''), meta)

            links = [
                line.strip() for line in decoded_lines
                if line.strip().startswith(_SUBSCRIPTION_LINK_SCHEMES)
            ]
            if len(links) > MAX_SUBSCRIPTION_NODES:
                raise _BlockedSubscription(
                    tr("sub.too_many_nodes").format(
                        count=len(links), max=MAX_SUBSCRIPTION_NODES))

            _last_fetch_errors.pop(url, None)
            return links, meta
    except _BlockedSubscription as e:
        return _refuse(url, str(e))
    except (urllib.error.URLError, OSError, TimeoutError, json.JSONDecodeError, ValueError) as e:
        err_msg = format_subscription_error(e)
        log.error("Subscription fetch/parse error for host %s: %s", _safe_url_host(url), e)
        if len(_last_fetch_errors) >= 50:
            _last_fetch_errors.pop(next(iter(_last_fetch_errors)), None)
        _last_fetch_errors[url] = err_msg
        return [], {"error": err_msg}
    except Exception as e:
        err_msg = format_subscription_error(e)
        log.error("Unexpected subscription error for host %s: %s", _safe_url_host(url), e)
        if len(_last_fetch_errors) >= 50:
            _last_fetch_errors.pop(next(iter(_last_fetch_errors)), None)
        _last_fetch_errors[url] = err_msg
        return [], {"error": err_msg}


def _seal_subscription(sub):
    d = dict(sub)
    servers = []
    for s in d.get("servers", []):
        s_dict = s.to_dict() if hasattr(s, "to_dict") else dict(s)
        try:
            sealed_s = twinsock.seal_dict("subscriptions", s_dict, twinsock.SECRET_FIELDS)
        except Exception as e:
            log.warning("Failed to seal subscription server secrets: %s", e)
            sealed_s = s_dict
        servers.append(sealed_s)
    d["servers"] = servers
    try:
        d["url"] = twinsock.encrypt_field("subscriptions", d.get("url", ""))
    except Exception as e:
        log.warning("Failed to encrypt subscription URL: %s", e)
    return d


def save_subscriptions(subs):
    path = _subscriptions_path()
    sealed = [_seal_subscription(sub) for sub in subs]
    with tempfile.NamedTemporaryFile(
            mode='w', dir=str(path.parent), delete=False,
            encoding="utf-8", suffix='.tmp') as f:
        json.dump(sealed, f)
        tmp_name = f.name
    try:
        os.replace(tmp_name, str(path))
    except BaseException:
        try:
            os.remove(tmp_name)
        except OSError:
            pass
        raise


def load_subscriptions():
    path = _subscriptions_path()
    if not path.exists():
        return []
    try:
        with open(path, 'r', encoding="utf-8", errors="replace") as f:
            raw = json.load(f)
    except (json.JSONDecodeError, OSError, ValueError) as e:
        log.error("Failed to load subscriptions: %s", e)
        return []
    if not isinstance(raw, list):
        return []
    subs = []
    for d in raw:
        if not isinstance(d, dict):
            continue
        try:
            d = twinsock.unseal_dict("subscriptions", d, ("url",))
        except Exception as e:
            log.warning("Failed to unseal subscription metadata: %s", e)
        servers = []
        for s in d.get("servers", []):
            if isinstance(s, dict):
                try:
                    s = twinsock.unseal_dict("subscriptions", s, twinsock.SECRET_FIELDS)
                except Exception as e:
                    log.warning("Failed to unseal subscription node secrets: %s", e)
            servers.append(s)
        d["servers"] = servers
        subs.append(d)
    return subs
