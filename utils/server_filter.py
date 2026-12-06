"""Smart search filtering for servers (protocol, country, ping, offline, text)."""
from __future__ import annotations

import re
from typing import Any, Iterable

from .geo_utils import COUNTRY_MAPPINGS, detect_flag


_PROTO_ALIASES = {
    "ss": "shadowsocks",
    "shadowsocks": "shadowsocks",
    "vless": "vless",
    "vmess": "vmess",
    "hy2": "hysteria2",
    "hysteria": "hysteria2",
    "hysteria2": "hysteria2",
    "trojan": "trojan",
    "trojan-go": "trojan",
    "tuic": "tuic",
}

_PING_PATTERN = re.compile(r"^([<>]=?|=)?\s*(\d+(?:\.\d+)?)\s*(?:ms)?$", re.IGNORECASE)


class ParsedSearchQuery:
    """Structured representation of a parsed smart search query."""

    def __init__(self, raw_query: str = ""):
        self.raw_query = (raw_query or "").strip()
        self.protocols: list[str] = []
        self.countries: list[tuple[str | None, str | None, set[str], str]] = []
        self.pings: list[tuple[str, float]] = []
        self.offline: bool | None = None
        self.text_terms: list[str] = []

    @property
    def is_empty(self) -> bool:
        return not self.raw_query


def parse_search_query(query: str | None) -> ParsedSearchQuery:
    """Parse search query containing smart filters and free-text terms.

    Supported filters:
    - proto:<proto> / protocol:<proto> (e.g. proto:vless, proto:ss, proto:hy2)
    - country:<code|name> / cc:<code|name> / geo:<code|name> (e.g. country:DE, country:Germany)
    - ping:<op><ms> / latency:<op><ms> (e.g. ping:<100, ping:<=150, ping:>50)
    - offline / is:offline / status:offline (and online / is:online)
    - free-text keywords matching name, host, protocol, country code, or transport
    """
    raw = (query or "").strip()
    parsed = ParsedSearchQuery(raw)
    if not raw:
        return parsed

    # Normalize spaces after known filter prefixes and around comparison operators
    q = re.sub(
        r"\b(ping|latency|proto|protocol|country|cc|geo|location|status|is):\s+",
        r"\1:",
        raw,
        flags=re.IGNORECASE,
    )
    q = re.sub(
        r"\b(ping|latency):([<>]=?|=)\s+(\d+)",
        r"\1:\2\3",
        q,
        flags=re.IGNORECASE,
    )

    tokens: list[str] = []
    for m in re.finditer(r'"([^"]*)"|\'([^\']*)\'|([^\s,]+)', q):
        val = m.group(1) or m.group(2) or m.group(3)
        if val:
            cleaned = val.strip().strip(",")
            if cleaned:
                tokens.append(cleaned)

    for token in tokens:
        lower = token.lower()
        if lower.startswith(("proto:", "protocol:")):
            val = lower.split(":", 1)[1].strip()
            if val:
                parsed.protocols.append(_PROTO_ALIASES.get(val, val))
        elif lower.startswith(("country:", "cc:", "geo:", "location:")):
            val = lower.split(":", 1)[1].strip()
            if val:
                matched_code, matched_emoji, keywords = None, None, {val}
                for kws, (emoji, code) in COUNTRY_MAPPINGS:
                    if val == code.lower() or val in kws or val == emoji:
                        matched_code, matched_emoji, keywords = code, emoji, kws
                        break
                if not matched_code and len(val) == 2:
                    matched_code = val.upper()
                parsed.countries.append((matched_code, matched_emoji, keywords, val))
        elif lower.startswith(("ping:", "latency:")):
            val = lower.split(":", 1)[1].strip()
            m = _PING_PATTERN.match(val)
            if m:
                op = m.group(1) or "<="
                target_ms = float(m.group(2))
                parsed.pings.append((op, target_ms))
        elif lower in ("offline", "is:offline", "status:offline"):
            parsed.offline = True
        elif lower in ("online", "is:online", "status:online"):
            parsed.offline = False
        else:
            parsed.text_terms.append(lower)

    return parsed


def matches_server(server: Any, query: ParsedSearchQuery | str) -> bool:
    """Return True if *server* matches all conditions in *query*."""
    if isinstance(query, str):
        query = parse_search_query(query)
    if query.is_empty:
        return True

    # 1. Protocols
    if query.protocols:
        srv_proto = getattr(getattr(server, "protocol", None), "value", str(getattr(server, "protocol", "") or "")).lower()
        srv_transport = (getattr(server, "transport", "") or "").lower()
        srv_sec = (getattr(server, "security", "") or "").lower()
        for p in query.protocols:
            if p != srv_proto and p not in srv_proto and p not in srv_transport and p not in srv_sec:
                return False

    # 2. Countries
    if query.countries:
        srv_code = (getattr(server, "country_code", "") or "").upper()
        srv_name = (getattr(server, "name", "") or "").lower()
        srv_host = (getattr(server, "host", "") or "").lower()
        srv_flag = getattr(server, "flag_emoji", "") or ""
        if srv_code in ("", "UN"):
            _, detected_code = detect_flag(getattr(server, "name", ""), getattr(server, "host", ""))
            srv_code = detected_code.upper()

        srv_tokens = set(re.findall(r"\w+", f"{srv_name} {srv_host}"))

        for code, emoji, keywords, raw_val in query.countries:
            match = False
            if code and srv_code == code:
                match = True
            elif emoji and srv_flag == emoji:
                match = True
            elif raw_val and len(raw_val) == 2 and raw_val.upper() == srv_code:
                match = True
            else:
                for kw in keywords:
                    if len(kw) <= 2:
                        if kw in srv_tokens:
                            match = True
                            break
                    else:
                        if kw in srv_name or kw in srv_host:
                            match = True
                            break
                if not match:
                    if len(raw_val) <= 2:
                        if raw_val in srv_tokens:
                            match = True
                    else:
                        if raw_val in srv_name or raw_val in srv_host:
                            match = True
            if not match:
                return False

    # 3. Pings
    if query.pings:
        srv_ping = getattr(server, "_last_ping", None)
        if srv_ping is None or srv_ping < 0 or bool(getattr(server, "is_expired", False)):
            return False
        for op, target_ms in query.pings:
            if op == "<" and not (srv_ping < target_ms):
                return False
            elif op == "<=" and not (srv_ping <= target_ms):
                return False
            elif op == ">" and not (srv_ping > target_ms):
                return False
            elif op == ">=" and not (srv_ping >= target_ms):
                return False
            elif op in ("=", "==") and not (abs(srv_ping - target_ms) <= 5.0):
                return False

    # 4. Offline / Online
    if query.offline is True:
        srv_ping = getattr(server, "_last_ping", None)
        is_off = (srv_ping is not None and srv_ping < 0) or bool(getattr(server, "is_expired", False))
        if not is_off and "offline" not in (getattr(server, "name", "") or "").lower():
            return False
    elif query.offline is False:
        srv_ping = getattr(server, "_last_ping", None)
        is_on = srv_ping is not None and srv_ping >= 0 and not bool(getattr(server, "is_expired", False))
        if not is_on:
            return False

    # 5. Free-text search terms
    if query.text_terms:
        srv_name = (getattr(server, "name", "") or "").lower()
        srv_host = (getattr(server, "host", "") or "").lower()
        srv_proto = getattr(getattr(server, "protocol", None), "value", str(getattr(server, "protocol", "") or "")).lower()
        srv_code = (getattr(server, "country_code", "") or "").lower()
        srv_flag = (getattr(server, "flag_emoji", "") or "").lower()
        srv_transport = (getattr(server, "transport", "") or "").lower()

        # If the full raw query is a contiguous substring of name or host, treat as matched
        full_raw = query.raw_query.lower()
        if full_raw in srv_name or full_raw in srv_host:
            return True

        for term in query.text_terms:
            if not (
                term in srv_name
                or term in srv_host
                or term in srv_proto
                or term in srv_code
                or term in srv_flag
                or term in srv_transport
            ):
                return False

    return True


def filter_servers(servers: Iterable[Any], query: ParsedSearchQuery | str) -> list[Any]:
    """Filter *servers* returning only those matching *query*."""
    if isinstance(query, str):
        query = parse_search_query(query)
    if query.is_empty:
        return list(servers)
    return [s for s in servers if matches_server(s, query)]


def sort_servers(servers: Iterable[Any], sort_mode: str | None) -> list[Any]:
    """Sort *servers* according to *sort_mode*.

    Supported modes:
    - 'ping': Lowest ping first; un-pinged and unreachable sent to the bottom.
    - 'name' / 'alphabet': Alphabetical ascending by server name (case-insensitive).
    - 'protocol': Grouped by protocol name, secondary sort by name.
    - 'country': Grouped by country code, secondary sort by name.
    - 'default' / None / 'none': Keep original order.
    """
    mode = (sort_mode or "default").strip().lower()
    items = list(servers)
    if mode in ("default", "none", "", "original"):
        return items

    if mode == "ping":
        def ping_key(s):
            is_exp = bool(getattr(s, "is_expired", False))
            p = getattr(s, "_last_ping", None)
            name_val = (getattr(s, "name", "") or "").lower()
            if not is_exp and p is not None and p >= 0:
                # Active reachable nodes with measured latency
                return (0, float(p), name_val)
            elif not is_exp and p is not None and p < 0:
                # Unreachable / timeout (-1)
                return (1, 0.0, name_val)
            elif not is_exp and p is None:
                # No result yet (un-pinged)
                return (2, 0.0, name_val)
            else:
                # Expired nodes
                return (3, 0.0, name_val)

        return sorted(items, key=ping_key)

    if mode in ("name", "alphabet"):
        return sorted(items, key=lambda s: (getattr(s, "name", "") or "").lower())

    if mode == "protocol":
        def proto_key(s):
            proto_val = getattr(getattr(s, "protocol", None), "value", str(getattr(s, "protocol", "") or "")).lower()
            name_val = (getattr(s, "name", "") or "").lower()
            return (proto_val, name_val)

        return sorted(items, key=proto_key)

    if mode == "country":
        def country_key(s):
            code = (getattr(s, "country_code", "") or "").upper()
            if code in ("", "UN"):
                _, detected_code = detect_flag(getattr(s, "name", ""), getattr(s, "host", ""))
                code = detected_code.upper()
            name_val = (getattr(s, "name", "") or "").lower()
            tier = 1 if code in ("", "UN") else 0
            return (tier, code, name_val)

        return sorted(items, key=country_key)

    return items
