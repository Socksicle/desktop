"""Management and persistence of named routing presets and profiles.

Enables multiple independent rule sets (e.g. 'Default', 'Gaming', 'AI / LLM')
with seamless migration from legacy flat configurations.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any
import uuid

MAIN_SECTION_NAME = "Main"
DEFAULT_PROFILE_NAME = MAIN_SECTION_NAME

from .routing_rules import (
    RoutingRule,
    RoutingConfigError,
    import_routing_payload,
    export_routing_payload,
)


def sync_all_routing_rules(settings: dict[str, Any]) -> list[dict[str, Any]]:
    """Flatten rules from all sections into settings['routing_rules'] so all apply together."""
    profiles = settings.get("routing_profiles")
    if not isinstance(profiles, dict):
        return []
    combined: list[dict[str, Any]] = []
    for raw_list in profiles.values():
        if isinstance(raw_list, list):
            for item in raw_list:
                if isinstance(item, RoutingRule):
                    combined.append(item.to_dict())
                elif isinstance(item, dict):
                    combined.append(item)
    settings["routing_rules"] = combined
    return combined


def ensure_routing_profiles(settings: dict[str, Any]) -> str:
    """Ensure settings contain valid routing sections, migrating legacy/Default if needed."""
    profiles = settings.get("routing_profiles")
    if not isinstance(profiles, dict) or not profiles:
        legacy_rules = settings.get("routing_rules")
        rule_list = list(legacy_rules) if isinstance(legacy_rules, list) else []
        settings["routing_profiles"] = {MAIN_SECTION_NAME: rule_list}
        settings["active_routing_profile"] = MAIN_SECTION_NAME
        sync_all_routing_rules(settings)
        return MAIN_SECTION_NAME

    if "Default" in profiles and MAIN_SECTION_NAME not in profiles:
        migrated: dict[str, Any] = {}
        for k, v in profiles.items():
            migrated[MAIN_SECTION_NAME if k == "Default" else k] = v
        profiles = migrated
        settings["routing_profiles"] = profiles

    if MAIN_SECTION_NAME not in profiles:
        settings["routing_profiles"] = {MAIN_SECTION_NAME: [], **profiles}

    active = settings.get("active_routing_profile")
    if not isinstance(active, str) or active not in settings["routing_profiles"]:
        settings["active_routing_profile"] = MAIN_SECTION_NAME

    sync_all_routing_rules(settings)
    return settings["active_routing_profile"]


def list_routing_profiles(settings: dict[str, Any]) -> list[str]:
    """Return ordered list of profile names."""
    ensure_routing_profiles(settings)
    return list(settings["routing_profiles"].keys())


def get_active_profile_name(settings: dict[str, Any]) -> str:
    """Return the name of the active routing profile."""
    return ensure_routing_profiles(settings)


def get_profile_rules(settings: dict[str, Any], profile_name: str | None = None) -> list[RoutingRule]:
    """Return rules for the specified (or active) profile."""
    ensure_routing_profiles(settings)
    target = profile_name or settings["active_routing_profile"]
    if target not in settings["routing_profiles"]:
        raise ValueError(f"Routing profile '{target}' not found")
    raw = settings["routing_profiles"][target]
    rules: list[RoutingRule] = []
    if isinstance(raw, list):
        for item in raw:
            if isinstance(item, RoutingRule):
                rules.append(item)
            elif isinstance(item, dict):
                rules.append(RoutingRule.from_dict(item))
    return rules


def save_section_rules(
    settings: dict[str, Any],
    section_name: str,
    rules: list[RoutingRule | dict[str, Any]],
) -> None:
    """Persist rules for a single section and sync the combined routing_rules list."""
    ensure_routing_profiles(settings)
    serialized: list[dict[str, Any]] = []
    for r in rules:
        if isinstance(r, RoutingRule):
            serialized.append(r.to_dict())
        elif isinstance(r, dict):
            serialized.append(RoutingRule.from_dict(r).to_dict())
    settings["routing_profiles"][section_name] = serialized
    sync_all_routing_rules(settings)


def create_routing_profile(
    settings: dict[str, Any],
    name: str,
    source_profile: str | None = None,
) -> str:
    """Create a new profile, either empty or cloned from source_profile."""
    if not isinstance(name, str) or not name.strip():
        raise ValueError("Profile name cannot be empty")
    clean_name = name.strip()
    ensure_routing_profiles(settings)

    if clean_name in settings["routing_profiles"]:
        raise ValueError(f"Profile '{clean_name}' already exists")

    if source_profile is not None:
        if source_profile not in settings["routing_profiles"]:
            raise ValueError(f"Source profile '{source_profile}' not found")
        source_rules = settings["routing_profiles"][source_profile]
        cloned_rules: list[dict[str, Any]] = []
        for r in source_rules:
            d = dict(r) if isinstance(r, dict) else r.to_dict()
            d["id"] = uuid.uuid4().hex[:8]
            cloned_rules.append(d)
        settings["routing_profiles"][clean_name] = cloned_rules
    else:
        settings["routing_profiles"][clean_name] = []

    sync_all_routing_rules(settings)
    return clean_name


def clone_routing_profile(settings: dict[str, Any], source: str, target: str) -> str:
    """Clone an existing profile under a new name with fresh rule IDs."""
    return create_routing_profile(settings, target, source_profile=source)


def switch_routing_profile(settings: dict[str, Any], name: str) -> str:
    """Switch active profile to name and sync settings['routing_rules']."""
    if not isinstance(name, str) or not name.strip():
        raise ValueError("Profile name cannot be empty")
    clean_name = name.strip()
    ensure_routing_profiles(settings)

    if clean_name not in settings["routing_profiles"]:
        raise ValueError(f"Profile '{clean_name}' does not exist")

    settings["active_routing_profile"] = clean_name
    sync_all_routing_rules(settings)
    return clean_name


def rename_routing_profile(settings: dict[str, Any], old_name: str, new_name: str) -> str:
    """Rename an existing section while preserving order."""
    ensure_routing_profiles(settings)
    if old_name == MAIN_SECTION_NAME:
        raise ValueError("Cannot rename the Main section")
    if old_name not in settings["routing_profiles"]:
        raise ValueError(f"Profile '{old_name}' not found")

    if not isinstance(new_name, str) or not new_name.strip():
        raise ValueError("New profile name cannot be empty")
    clean_new = new_name.strip()
    if clean_new == old_name:
        return clean_new
    if clean_new in settings["routing_profiles"]:
        raise ValueError(f"Profile '{clean_new}' already exists")

    reordered: dict[str, Any] = {}
    for k, v in settings["routing_profiles"].items():
        if k == old_name:
            reordered[clean_new] = v
        else:
            reordered[k] = v
    settings["routing_profiles"] = reordered

    if settings.get("active_routing_profile") == old_name:
        settings["active_routing_profile"] = clean_new
    return clean_new


def delete_routing_profile(settings: dict[str, Any], name: str) -> str:
    """Delete a custom section. Forbids deleting Main or the last remaining section."""
    ensure_routing_profiles(settings)
    if name == MAIN_SECTION_NAME:
        raise ValueError("Cannot delete the Main section")
    if name not in settings["routing_profiles"]:
        raise ValueError(f"Profile '{name}' not found")

    if len(settings["routing_profiles"]) <= 1:
        raise ValueError("Cannot delete the last remaining routing profile")

    del settings["routing_profiles"][name]

    if settings.get("active_routing_profile") == name:
        settings["active_routing_profile"] = MAIN_SECTION_NAME
    sync_all_routing_rules(settings)
    return settings["active_routing_profile"]


def export_profile_payload(
    settings: dict[str, Any],
    profile_name: str | None = None,
) -> dict[str, Any]:
    """Export single profile to a canonical dict payload."""
    ensure_routing_profiles(settings)
    target = profile_name or settings["active_routing_profile"]
    if target not in settings["routing_profiles"]:
        raise ValueError(f"Routing profile '{target}' not found")

    rules = settings["routing_profiles"][target]
    base_payload = export_routing_payload(rules)
    return {
        "schema": "socksicle-routing-profile",
        "version": 1,
        "name": target,
        "routing_rules": base_payload["routing_rules"],
    }


def export_profile_to_file(
    settings: dict[str, Any],
    path: Path | str,
    profile_name: str | None = None,
) -> Path:
    """Export a single profile to a JSON file."""
    dest = Path(path)
    dest.parent.mkdir(parents=True, exist_ok=True)
    payload = export_profile_payload(settings, profile_name)
    dest.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    return dest


def import_profile_payload(
    data: Any,
    settings: dict[str, Any] | None = None,
    name_override: str | None = None,
    make_active: bool = False,
) -> tuple[str, list[RoutingRule]]:
    """Parse, validate and optionally store an imported single profile."""
    if not isinstance(data, dict):
        raise RoutingConfigError(f"Profile configuration root must be a dict, got {type(data).__name__}")

    rules = import_routing_payload(data)

    target_name = name_override or data.get("name") or "Imported Profile"
    if not isinstance(target_name, str) or not target_name.strip():
        target_name = "Imported Profile"
    clean_name = target_name.strip()

    if settings is not None:
        ensure_routing_profiles(settings)
        final_name = clean_name
        counter = 1
        while final_name in settings["routing_profiles"]:
            final_name = f"{clean_name} ({counter})"
            counter += 1

        settings["routing_profiles"][final_name] = [r.to_dict() for r in rules]
        if make_active:
            switch_routing_profile(settings, final_name)
        else:
            sync_all_routing_rules(settings)
        return final_name, rules

    return clean_name, rules


def import_profile_from_file(
    path: Path | str,
    settings: dict[str, Any] | None = None,
    name_override: str | None = None,
    make_active: bool = False,
) -> tuple[str, list[RoutingRule]]:
    """Import and validate single profile from a JSON file."""
    p = Path(path)
    if not p.is_file():
        raise FileNotFoundError(f"Routing profile file not found: {p}")
    try:
        content = p.read_text(encoding="utf-8")
    except UnicodeDecodeError as e:
        raise RoutingConfigError(f"Invalid UTF-8 encoding in profile file: {e}") from e
    except OSError as e:
        raise RoutingConfigError(f"Failed to read routing profile file: {e}") from e

    try:
        data = json.loads(content)
    except json.JSONDecodeError as e:
        raise RoutingConfigError(f"Malformed JSON in routing profile: {e}") from e

    return import_profile_payload(data, settings, name_override, make_active)


def export_all_profiles_payload(settings: dict[str, Any]) -> dict[str, Any]:
    """Export all profiles bundle to a canonical dict payload."""
    ensure_routing_profiles(settings)
    profiles_dict: dict[str, list[dict[str, Any]]] = {}
    for name, raw_rules in settings["routing_profiles"].items():
        base = export_routing_payload(raw_rules)
        profiles_dict[name] = base["routing_rules"]

    return {
        "schema": "socksicle-routing-bundle",
        "version": 1,
        "active_profile": settings["active_routing_profile"],
        "profiles": profiles_dict,
    }


def export_all_profiles_to_file(settings: dict[str, Any], path: Path | str) -> Path:
    """Export all profiles bundle to a JSON file."""
    dest = Path(path)
    dest.parent.mkdir(parents=True, exist_ok=True)
    payload = export_all_profiles_payload(settings)
    dest.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    return dest


def import_all_profiles_payload(
    data: Any,
    settings: dict[str, Any] | None = None,
    merge: bool = False,
) -> dict[str, list[RoutingRule]]:
    """Parse, validate and optionally store an imported profiles bundle."""
    if not isinstance(data, dict):
        raise RoutingConfigError(f"Bundle configuration root must be a dict, got {type(data).__name__}")

    raw_profiles = data.get("profiles")
    if not isinstance(raw_profiles, dict):
        raise RoutingConfigError("Bundle configuration is missing required 'profiles' dictionary")
    if not raw_profiles:
        raise RoutingConfigError("Bundle 'profiles' dictionary cannot be empty")

    validated: dict[str, list[RoutingRule]] = {}
    for name, rules_raw in raw_profiles.items():
        if not isinstance(name, str) or not name.strip():
            raise RoutingConfigError("Profile name in bundle must be a non-empty string")
        clean_name = name.strip()
        validated[clean_name] = import_routing_payload(rules_raw)

    if settings is not None:
        if not merge or "routing_profiles" not in settings or not isinstance(settings["routing_profiles"], dict):
            settings["routing_profiles"] = {}

        for name, rules in validated.items():
            settings["routing_profiles"][name] = [r.to_dict() for r in rules]

        active_target = data.get("active_profile")
        if isinstance(active_target, str) and active_target in settings["routing_profiles"]:
            switch_routing_profile(settings, active_target)
        else:
            ensure_routing_profiles(settings)

    return validated


def import_all_profiles_from_file(
    path: Path | str,
    settings: dict[str, Any] | None = None,
    merge: bool = False,
) -> dict[str, list[RoutingRule]]:
    """Import and validate all profiles bundle from a JSON file."""
    p = Path(path)
    if not p.is_file():
        raise FileNotFoundError(f"Routing bundle file not found: {p}")
    try:
        content = p.read_text(encoding="utf-8")
    except UnicodeDecodeError as e:
        raise RoutingConfigError(f"Invalid UTF-8 encoding in bundle file: {e}") from e
    except OSError as e:
        raise RoutingConfigError(f"Failed to read bundle file: {e}") from e

    try:
        data = json.loads(content)
    except json.JSONDecodeError as e:
        raise RoutingConfigError(f"Malformed JSON in routing bundle: {e}") from e

    return import_all_profiles_payload(data, settings, merge)
