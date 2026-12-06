"""Data structures and config translators for Per-App & Domain Routing.

Supports rules matching:
- Applications / process names (e.g. 'telegram-desktop', 'chrome.exe')
- Domains / websites (e.g. 'youtube.com', '*.notion.so')
- IP addresses / subnets (e.g. '1.1.1.1', '10.0.0.0/8')

Actions supported:
- 'direct': bypass proxy (route directly)
- 'proxy': route through proxy
- 'block': reject / blackhole traffic
"""

import ipaddress
import json
from pathlib import Path
import re
import sys
import uuid
from dataclasses import dataclass, asdict
from typing import Any

from .i18n import tr


RULE_TYPE_APP = "app"
RULE_TYPE_DOMAIN = "domain"
RULE_TYPE_IP = "ip"

ACTION_DIRECT = "direct"
ACTION_PROXY = "proxy"
ACTION_BLOCK = "block"

VALID_TYPES = (RULE_TYPE_APP, RULE_TYPE_DOMAIN, RULE_TYPE_IP)
VALID_ACTIONS = (ACTION_DIRECT, ACTION_PROXY, ACTION_BLOCK)


@dataclass
class RoutingRule:
    id: str
    target_type: str  # "app" | "domain" | "ip"
    value: str
    name: str = ""
    action: str = ACTION_DIRECT
    enabled: bool = True

    def __post_init__(self):
        if not self.id:
            self.id = uuid.uuid4().hex[:8]

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "RoutingRule":
        rule_id = str(data.get("id") or uuid.uuid4().hex[:8])
        target_type = str(data.get("target_type") or RULE_TYPE_APP).strip().lower()
        if target_type not in VALID_TYPES:
            target_type = RULE_TYPE_APP
        value = str(data.get("value") or "").strip()
        name = str(data.get("name") or "").strip()
        action = str(data.get("action") or ACTION_DIRECT).strip().lower()
        if action not in VALID_ACTIONS:
            action = ACTION_DIRECT
        enabled = bool(data.get("enabled", True))
        return cls(
            id=rule_id, target_type=target_type, value=value,
            name=name, action=action, enabled=enabled,
        )


def validate_rule_value(target_type: str, value: str) -> tuple[bool, str]:
    """Validate *value* for given *target_type*. Return (is_valid, error_msg)."""
    val = (value or "").strip()
    if not val:
        return False, tr("routing.empty_name_error")

    if target_type == RULE_TYPE_APP:
        # Process name: reject dangerous path traversal or empty
        clean = val.replace("\\", "/").split("/")[-1].strip()
        if not clean:
            return False, tr("routing.err_empty_proc")
        return True, ""

    if target_type == RULE_TYPE_DOMAIN:
        # Strip scheme or paths if user pasted a full URL
        clean = val
        if "://" in clean:
            clean = clean.split("://", 1)[1]
        clean = clean.split("/", 1)[0].split("?", 1)[0].split("#", 1)[0].split(":", 1)[0].strip().lower()
        if clean.startswith("*."):
            clean = clean[2:]
        if not clean or "." not in clean:
            return False, tr("routing.err_invalid_domain")
        return True, ""

    if target_type == RULE_TYPE_IP:
        clean = val.split("/", 1)[0].strip()
        try:
            ipaddress.ip_address(clean)
            if "/" in val:
                ipaddress.ip_network(val, strict=False)
            return True, ""
        except ValueError as e:
            return False, tr("routing.err_invalid_ip")

    return False, tr("routing.err_unknown_type").format(type=target_type)


def clean_rule_value(target_type: str, value: str) -> str:
    """Normalize rule value based on its type."""
    val = (value or "").strip()
    if target_type == RULE_TYPE_APP:
        # Extract filename only
        return val.replace("\\", "/").split("/")[-1].strip()
    elif target_type == RULE_TYPE_DOMAIN:
        if "://" in val:
            val = val.split("://", 1)[1]
        val = val.split("/", 1)[0].split("?", 1)[0].split("#", 1)[0].split(":", 1)[0].strip().lower()
        return val
    elif target_type == RULE_TYPE_IP:
        return val.strip()
    return val


def load_routing_rules(settings: dict[str, Any]) -> list[RoutingRule]:
    """Load and deserialize all routing rules across sections from settings dict."""
    if "routing_profiles" in settings and isinstance(settings["routing_profiles"], dict):
        from .routing_profiles import ensure_routing_profiles
        ensure_routing_profiles(settings)
    raw = settings.get("routing_rules") or []
    rules = []
    seen_ids: set[str] = set()
    if isinstance(raw, list):
        for item in raw:
            if isinstance(item, dict):
                rule = RoutingRule.from_dict(item)
                if not rule.id or rule.id in seen_ids:
                    rule.id = uuid.uuid4().hex[:8]
                seen_ids.add(rule.id)
                rules.append(rule)
    return rules


def save_routing_rules(
    settings: dict[str, Any],
    rules: list[RoutingRule | dict],
    section_name: str | None = None,
) -> None:
    """Serialize and save routing rules into settings dict."""
    serialized = []
    for r in rules:
        if isinstance(r, RoutingRule):
            serialized.append(r.to_dict())
        elif isinstance(r, dict):
            serialized.append(RoutingRule.from_dict(r).to_dict())
    if "routing_profiles" in settings and isinstance(settings["routing_profiles"], dict):
        from .routing_profiles import MAIN_SECTION_NAME, sync_all_routing_rules
        target = section_name or MAIN_SECTION_NAME
        settings["routing_profiles"][target] = serialized
        sync_all_routing_rules(settings)
    else:
        settings["routing_rules"] = serialized


def build_singbox_rules(rules: list[RoutingRule | dict], tun_mode: bool = True) -> list[dict[str, Any]]:
    """Build sing-box 1.14 route rule dicts from routing rules."""
    out_rules: list[dict[str, Any]] = []
    for r in rules:
        rule = r if isinstance(r, RoutingRule) else RoutingRule.from_dict(r)
        if not rule.enabled or not rule.value:
            continue

        val = clean_rule_value(rule.target_type, rule.value)
        if not val:
            continue

        action_dict: dict[str, Any] = {}
        if rule.action == ACTION_BLOCK:
            action_dict["action"] = "reject"
        else:
            action_dict["action"] = "route"
            action_dict["outbound"] = "direct" if rule.action == ACTION_DIRECT else "proxy"

        if rule.target_type == RULE_TYPE_APP:
            # Process matching in sing-box
            procs = [val]
            if sys.platform.startswith("win"):
                if not val.lower().endswith(".exe"):
                    procs.append(f"{val}.exe")
            rule_entry = {"process_name": procs, **action_dict}
            out_rules.append(rule_entry)

        elif rule.target_type == RULE_TYPE_DOMAIN:
            if val.startswith("*."):
                rule_entry = {"domain_suffix": [val[2:]], **action_dict}
            else:
                rule_entry = {"domain": [val], "domain_suffix": [f".{val}"], **action_dict}
            out_rules.append(rule_entry)

        elif rule.target_type == RULE_TYPE_IP:
            cidr = val if "/" in val else (f"{val}/32" if ":" not in val else f"{val}/128")
            rule_entry = {"ip_cidr": [cidr], **action_dict}
            out_rules.append(rule_entry)

    return out_rules


def build_xray_rules(rules: list[RoutingRule | dict]) -> list[dict[str, Any]]:
    """Build Xray routing rules for domains and IPs."""
    out_rules: list[dict[str, Any]] = []
    for r in rules:
        rule = r if isinstance(r, RoutingRule) else RoutingRule.from_dict(r)
        if not rule.enabled or not rule.value:
            continue

        val = clean_rule_value(rule.target_type, rule.value)
        if not val:
            continue

        outbound_tag = "direct" if rule.action == ACTION_DIRECT else (
            "proxy" if rule.action == ACTION_PROXY else "blocked"
        )

        if rule.target_type == RULE_TYPE_DOMAIN:
            domain_val = val[2:] if val.startswith("*.") else val
            out_rules.append({"type": "field", "domain": [f"domain:{domain_val}"], "outboundTag": outbound_tag})
        elif rule.target_type == RULE_TYPE_IP:
            out_rules.append({"type": "field", "ip": [val], "outboundTag": outbound_tag})

    return out_rules


class RoutingConfigError(ValueError):
    """Raised when routing configuration validation or parsing fails."""


def _validate_rule_dict(item: Any, idx: int, seen_ids: set[str]) -> RoutingRule:
    if not isinstance(item, dict):
        raise RoutingConfigError(f"Rule at index {idx} must be a dict, got {type(item).__name__}")
    if "target_type" not in item:
        raise RoutingConfigError(f"Rule at index {idx} is missing required field 'target_type'")
    target_type = item["target_type"]
    if not isinstance(target_type, str):
        raise RoutingConfigError(f"Rule at index {idx}: 'target_type' must be a string")
    target_type = target_type.strip().lower()
    if target_type not in VALID_TYPES:
        raise RoutingConfigError(f"Rule at index {idx}: invalid target_type '{target_type}'")

    if "value" not in item:
        raise RoutingConfigError(f"Rule at index {idx} is missing required field 'value'")
    value = item["value"]
    if not isinstance(value, str):
        raise RoutingConfigError(f"Rule at index {idx}: 'value' must be a string")
    value = value.strip()
    if not value:
        raise RoutingConfigError(f"Rule at index {idx}: 'value' cannot be empty")
    is_valid, err = validate_rule_value(target_type, value)
    if not is_valid:
        raise RoutingConfigError(f"Rule at index {idx}: invalid value '{value}' for '{target_type}': {err}")
    clean_val = clean_rule_value(target_type, value)
    if not clean_val:
        raise RoutingConfigError(f"Rule at index {idx}: normalized value cannot be empty")

    if "action" in item and item["action"] is not None:
        action = item["action"]
        if not isinstance(action, str):
            raise RoutingConfigError(f"Rule at index {idx}: 'action' must be a string")
        action = action.strip().lower()
        if action not in VALID_ACTIONS:
            raise RoutingConfigError(f"Rule at index {idx}: invalid action '{action}'")
    else:
        action = ACTION_DIRECT

    if "enabled" in item and item["enabled"] is not None:
        enabled = item["enabled"]
        if not isinstance(enabled, bool):
            raise RoutingConfigError(f"Rule at index {idx}: 'enabled' must be a boolean")
    else:
        enabled = True

    if "name" in item and item["name"] is not None:
        name = item["name"]
        if not isinstance(name, str):
            raise RoutingConfigError(f"Rule at index {idx}: 'name' must be a string")
        name = name.strip()
    else:
        name = clean_val

    if "id" in item and item["id"] is not None:
        rule_id = item["id"]
        if not isinstance(rule_id, str):
            raise RoutingConfigError(f"Rule at index {idx}: 'id' must be a string")
        rule_id = rule_id.strip()
        if not rule_id or rule_id in seen_ids:
            rule_id = uuid.uuid4().hex[:8]
    else:
        rule_id = uuid.uuid4().hex[:8]

    seen_ids.add(rule_id)
    return RoutingRule(
        id=rule_id, target_type=target_type, value=clean_val,
        name=name, action=action, enabled=enabled,
    )


def export_routing_payload(rules: list[RoutingRule | dict] | dict[str, Any]) -> dict[str, Any]:
    """Export routing rules to a canonical dict payload."""
    if isinstance(rules, dict):
        raw_list = rules.get("routing_rules", [])
        if not isinstance(raw_list, list):
            raise RoutingConfigError(f"Field 'routing_rules' must be a list, got {type(raw_list).__name__}")
    elif isinstance(rules, list):
        raw_list = rules
    else:
        raise RoutingConfigError(f"Expected rules list or settings dict, got {type(rules).__name__}")

    exported = []
    for idx, r in enumerate(raw_list):
        if isinstance(r, RoutingRule):
            exported.append(r.to_dict())
        elif isinstance(r, dict):
            exported.append(RoutingRule.from_dict(r).to_dict())
        else:
            raise RoutingConfigError(f"Rule at index {idx} must be RoutingRule or dict")
    return {"schema": "socksicle-routing", "version": 1, "routing_rules": exported}


def export_routing_rules(
    rules: list[RoutingRule | dict] | dict[str, Any] | Path | str,
    path: Path | str | list[RoutingRule | dict] | dict[str, Any],
) -> Path:
    """Export routing rules to a JSON file at destination path."""
    if isinstance(rules, (str, Path)) and not isinstance(path, (str, Path)):
        rules, path = path, rules
    if not isinstance(path, (str, Path)):
        raise ValueError("A valid destination path must be provided for export")
    dest = Path(path)
    dest.parent.mkdir(parents=True, exist_ok=True)
    payload = export_routing_payload(rules)
    dest.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    return dest


def import_routing_payload(data: Any) -> list[RoutingRule]:
    """Parse and validate untrusted routing configuration into RoutingRule list."""
    if not isinstance(data, (dict, list)):
        raise RoutingConfigError(f"Root configuration must be a dict or list, got {type(data).__name__}")
    if isinstance(data, dict):
        if "routing_rules" in data:
            raw_rules = data["routing_rules"]
        elif "rules" in data:
            raw_rules = data["rules"]
        else:
            raise RoutingConfigError("Configuration object is missing required field 'routing_rules'")
    else:
        raw_rules = data
    if not isinstance(raw_rules, list):
        raise RoutingConfigError(f"Field 'routing_rules' must be a list, got {type(raw_rules).__name__}")
    seen_ids: set[str] = set()
    return [_validate_rule_dict(item, idx, seen_ids) for idx, item in enumerate(raw_rules)]


def import_routing_rules(
    path: Path | str,
    settings: dict[str, Any] | None = None,
) -> list[RoutingRule]:
    """Import and validate routing rules from a JSON file."""
    p = Path(path)
    if not p.is_file():
        raise FileNotFoundError(f"Routing configuration file not found: {p}")
    try:
        content = p.read_text(encoding="utf-8")
    except UnicodeDecodeError as e:
        raise RoutingConfigError(f"Invalid UTF-8 encoding in routing file: {e}") from e
    except OSError as e:
        raise RoutingConfigError(f"Failed to read routing configuration file: {e}") from e
    try:
        data = json.loads(content)
    except json.JSONDecodeError as e:
        raise RoutingConfigError(f"Malformed JSON in routing configuration: {e}") from e

    rules = import_routing_payload(data)
    if settings is not None:
        save_routing_rules(settings, rules)
    return rules


def format_routing_error(e: Exception) -> str:
    """Format exceptions from routing operations into localized user-friendly messages."""
    msg = str(e)
    m_exists = re.search(r"Profile ['\"](.+?)['\"] already exists", msg)
    if m_exists:
        return tr("routing.profile_exists_error").format(name=m_exists.group(1))
    m_not_found = re.search(r"Profile ['\"](.+?)['\"] not found", msg, re.IGNORECASE)
    if m_not_found:
        return tr("routing.profile_not_found_error").format(name=m_not_found.group(1))
    if "last remaining" in msg:
        return tr("routing.delete_last_error")
    if "empty" in msg.lower() and "name" in msg.lower():
        return tr("routing.empty_name_error")
    if "unsupported" in msg.lower():
        return tr("routing.err_unsupported_format")
    return msg


def __getattr__(name: str):
    from . import routing_profiles
    if hasattr(routing_profiles, name):
        return getattr(routing_profiles, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


