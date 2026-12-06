"""Unit tests for routing profiles and presets management."""

from pathlib import Path
import pytest

from utils.routing_rules import (
    RoutingRule,
    RoutingConfigError,
    load_routing_rules,
    save_routing_rules,
    RULE_TYPE_APP,
    RULE_TYPE_DOMAIN,
    RULE_TYPE_IP,
    ACTION_DIRECT,
    ACTION_PROXY,
    ACTION_BLOCK,
)
from utils.routing_profiles import (
    DEFAULT_PROFILE_NAME,
    ensure_routing_profiles,
    list_routing_profiles,
    get_active_profile_name,
    get_profile_rules,
    create_routing_profile,
    switch_routing_profile,
    rename_routing_profile,
    delete_routing_profile,
    export_profile_payload,
    export_profile_to_file,
    import_profile_payload,
    import_profile_from_file,
    export_all_profiles_payload,
    export_all_profiles_to_file,
    import_all_profiles_payload,
    import_all_profiles_from_file,
)


def test_migration_legacy_flat_config_to_default_profile():
    legacy_settings = {
        "routing_rules": [
            {"id": "r1", "target_type": "app", "value": "telegram", "action": "proxy", "enabled": True},
            {"id": "r2", "target_type": "domain", "value": "example.com", "action": "direct", "enabled": True},
        ]
    }
    active = ensure_routing_profiles(legacy_settings)
    assert active == DEFAULT_PROFILE_NAME
    assert legacy_settings["active_routing_profile"] == DEFAULT_PROFILE_NAME
    assert DEFAULT_PROFILE_NAME in legacy_settings["routing_profiles"]
    assert len(legacy_settings["routing_profiles"][DEFAULT_PROFILE_NAME]) == 2
    assert legacy_settings["routing_profiles"][DEFAULT_PROFILE_NAME][0]["value"] == "telegram"
    assert legacy_settings["routing_rules"] == legacy_settings["routing_profiles"][DEFAULT_PROFILE_NAME]


def test_migration_empty_settings():
    settings = {}
    active = ensure_routing_profiles(settings)
    assert active == DEFAULT_PROFILE_NAME
    assert settings["active_routing_profile"] == DEFAULT_PROFILE_NAME
    assert settings["routing_profiles"] == {DEFAULT_PROFILE_NAME: []}
    assert settings["routing_rules"] == []


def test_list_and_get_active_profiles():
    settings = {
        "routing_profiles": {
            "Default": [],
            "Gaming": [{"id": "1", "target_type": "app", "value": "steam", "action": "direct"}],
            "Work": [],
        },
        "active_routing_profile": "Gaming",
    }
    assert list_routing_profiles(settings) == ["Main", "Gaming", "Work"]
    assert get_active_profile_name(settings) == "Gaming"
    assert [r["value"] for r in settings["routing_rules"]] == ["steam"]


def test_get_profile_rules():
    rule = RoutingRule("1", RULE_TYPE_APP, "discord.exe", action=ACTION_PROXY)
    settings = {
        "routing_profiles": {"Default": [rule.to_dict()], "Work": []},
        "active_routing_profile": "Default",
    }
    rules = get_profile_rules(settings)
    assert len(rules) == 1
    assert rules[0].value == "discord.exe"

    work_rules = get_profile_rules(settings, "Work")
    assert work_rules == []

    with pytest.raises(ValueError) as exc_info:
        get_profile_rules(settings, "NonExistent")
    assert "not found" in str(exc_info.value)


def test_create_and_clone_routing_profile():
    r1 = RoutingRule("id1", RULE_TYPE_APP, "game.exe", action=ACTION_DIRECT)
    settings = {
        "routing_profiles": {"Main": [r1.to_dict()]},
        "active_routing_profile": "Main",
    }

    # 1. Create empty section
    name1 = create_routing_profile(settings, "AI / LLM")
    assert name1 == "AI / LLM"
    assert "AI / LLM" in settings["routing_profiles"]
    assert settings["routing_profiles"]["AI / LLM"] == []

    # 2. Clone from Main
    name2 = create_routing_profile(settings, "Gaming", source_profile="Main")
    assert name2 == "Gaming"
    cloned_rules = settings["routing_profiles"]["Gaming"]
    assert len(cloned_rules) == 1
    assert cloned_rules[0]["value"] == "game.exe"
    assert cloned_rules[0]["id"] != "id1"
    # Combined routing_rules includes rules from all sections
    assert len(settings["routing_rules"]) == 2

    # Negatives: empty name, duplicates, invalid source
    with pytest.raises(ValueError):
        create_routing_profile(settings, "")
    with pytest.raises(ValueError):
        create_routing_profile(settings, "   ")
    with pytest.raises(ValueError):
        create_routing_profile(settings, "Gaming")
    with pytest.raises(ValueError):
        create_routing_profile(settings, "Work", source_profile="NonExistent")


def test_switch_routing_profile():
    settings = {
        "routing_profiles": {
            "Main": [{"id": "1", "target_type": "app", "value": "chrome.exe", "action": "direct"}],
            "Gaming": [{"id": "2", "target_type": "app", "value": "steam.exe", "action": "direct"}],
        },
        "active_routing_profile": "Main",
    }
    switch_routing_profile(settings, "Gaming")
    assert get_active_profile_name(settings) == "Gaming"
    assert [r["value"] for r in settings["routing_rules"]] == ["chrome.exe", "steam.exe"]

    # Negatives: non-existent profile, empty name
    with pytest.raises(ValueError):
        switch_routing_profile(settings, "NonExistent")
    with pytest.raises(ValueError):
        switch_routing_profile(settings, "")


def test_rename_routing_profile():
    settings = {
        "routing_profiles": {"Main": [], "Gaming": []},
        "active_routing_profile": "Gaming",
    }
    res = rename_routing_profile(settings, "Gaming", "Games")
    assert res == "Games"
    assert list_routing_profiles(settings) == ["Main", "Games"]
    assert get_active_profile_name(settings) == "Games"

    # Rename to same name is no-op
    assert rename_routing_profile(settings, "Games", "Games") == "Games"

    # Negatives: Main cannot be renamed, not found, duplicate, empty name
    with pytest.raises(ValueError):
        rename_routing_profile(settings, "Main", "Other")
    with pytest.raises(ValueError):
        rename_routing_profile(settings, "OldGhost", "NewName")
    with pytest.raises(ValueError):
        rename_routing_profile(settings, "Games", "Main")
    with pytest.raises(ValueError):
        rename_routing_profile(settings, "Games", "  ")


def test_delete_routing_profile():
    settings = {
        "routing_profiles": {
            "Main": [{"id": "1", "target_type": "app", "value": "browser.exe"}],
            "Gaming": [{"id": "2", "target_type": "app", "value": "game.exe"}],
            "Work": [],
        },
        "active_routing_profile": "Gaming",
    }
    new_active = delete_routing_profile(settings, "Gaming")
    assert "Gaming" not in settings["routing_profiles"]
    assert new_active == "Main"
    assert [r["value"] for r in settings["routing_rules"]] == ["browser.exe"]

    delete_routing_profile(settings, "Work")
    assert list_routing_profiles(settings) == ["Main"]

    # Negative: cannot delete Main
    with pytest.raises(ValueError):
        delete_routing_profile(settings, "Main")

    # Negative: delete non-existent
    with pytest.raises(ValueError):
        delete_routing_profile(settings, "NonExistent")


def test_export_and_import_single_profile(tmp_path):
    rule = RoutingRule("r1", RULE_TYPE_DOMAIN, "notion.so", "Notion", ACTION_PROXY)
    settings = {
        "routing_profiles": {"Work": [rule.to_dict()]},
        "active_routing_profile": "Work",
    }

    # 1. Export single profile
    payload = export_profile_payload(settings, "Work")
    assert payload["schema"] == "socksicle-routing-profile"
    assert payload["name"] == "Work"
    assert len(payload["routing_rules"]) == 1

    file_path = tmp_path / "work_profile.json"
    ret_path = export_profile_to_file(settings, file_path, "Work")
    assert ret_path == file_path
    assert file_path.is_file()

    # 2. Import into new settings
    new_settings = {"routing_profiles": {"Default": []}, "active_routing_profile": "Default"}
    p_name, imported_rules = import_profile_from_file(file_path, new_settings, make_active=True)
    assert p_name == "Work"
    assert len(imported_rules) == 1
    assert imported_rules[0].value == "notion.so"
    assert get_active_profile_name(new_settings) == "Work"

    # 3. Import same file again: creates unique name "Work (1)"
    p_name2, _ = import_profile_from_file(file_path, new_settings)
    assert p_name2 == "Work (1)"
    assert "Work (1)" in new_settings["routing_profiles"]

    # Negatives: non-existent profile export, malformed JSON
    with pytest.raises(ValueError):
        export_profile_payload(settings, "NonExistent")

    corrupt_file = tmp_path / "corrupt_profile.json"
    corrupt_file.write_text("not_a_json", encoding="utf-8")
    with pytest.raises(RoutingConfigError):
        import_profile_from_file(corrupt_file)

    with pytest.raises(FileNotFoundError):
        import_profile_from_file(tmp_path / "missing.json")


def test_export_and_import_all_profiles_bundle(tmp_path):
    r1 = RoutingRule("r1", RULE_TYPE_APP, "discord.exe", action=ACTION_PROXY)
    r2 = RoutingRule("r2", RULE_TYPE_IP, "10.0.0.0/8", action=ACTION_DIRECT)
    settings = {
        "routing_profiles": {
            "Default": [r1.to_dict()],
            "Office": [r2.to_dict()],
        },
        "active_routing_profile": "Office",
    }

    # 1. Export all profiles bundle
    bundle_path = tmp_path / "all_profiles.json"
    export_all_profiles_to_file(settings, bundle_path)
    assert bundle_path.is_file()

    bundle_payload = export_all_profiles_payload(settings)
    assert bundle_payload["schema"] == "socksicle-routing-bundle"
    assert bundle_payload["active_profile"] == "Office"
    assert "Main" in bundle_payload["profiles"]
    assert "Office" in bundle_payload["profiles"]

    # 2. Import bundle (overwrite mode)
    target_settings = {}
    validated = import_all_profiles_from_file(bundle_path, target_settings, merge=False)
    assert len(validated) == 2
    assert get_active_profile_name(target_settings) == "Office"
    assert list_routing_profiles(target_settings) == ["Main", "Office"]

    # 3. Import bundle (merge mode)
    create_routing_profile(target_settings, "LocalCustom")
    import_all_profiles_from_file(bundle_path, target_settings, merge=True)
    assert "LocalCustom" in target_settings["routing_profiles"]
    assert "Office" in target_settings["routing_profiles"]

    # Negatives: missing 'profiles' key, non-dict root
    with pytest.raises(RoutingConfigError):
        import_all_profiles_payload({"schema": "invalid"})
    with pytest.raises(RoutingConfigError):
        import_all_profiles_payload("invalid_root")
    with pytest.raises(RoutingConfigError):
        import_all_profiles_payload({"profiles": {}})


def test_save_and_load_routing_rules_active_profile_sync():
    settings = {
        "routing_profiles": {
            "Main": [{"id": "m1", "target_type": "app", "value": "browser.exe", "action": "direct"}],
            "Gaming": [],
        },
        "active_routing_profile": "Gaming",
    }
    r = RoutingRule("g1", RULE_TYPE_APP, "csgo.exe", action=ACTION_DIRECT)
    save_routing_rules(settings, [r], section_name="Gaming")
    assert len(settings["routing_profiles"]["Gaming"]) == 1
    assert settings["routing_profiles"]["Gaming"][0]["value"] == "csgo.exe"
    # Combined routing_rules includes rules from BOTH Main and Gaming
    assert [x["value"] for x in settings["routing_rules"]] == ["browser.exe", "csgo.exe"]

    loaded = load_routing_rules(settings)
    assert [x.value for x in loaded] == ["browser.exe", "csgo.exe"]


def test_format_routing_error():
    from utils.routing_rules import format_routing_error
    from utils.i18n import set_language

    set_language("ru")
    assert format_routing_error(ValueError("Profile 'Work' already exists")) == "Профиль «Work» уже существует."
    assert format_routing_error(ValueError("Profile 'Office' not found")) == "Профиль «Office» не найден."
    assert format_routing_error(ValueError("Cannot delete the last remaining routing profile")) == "Нельзя удалить единственный профиль маршрутизации."
    assert format_routing_error(ValueError("Profile name cannot be empty")) == "Имя профиля не может быть пустым."
    assert format_routing_error(ValueError("Unsupported configuration payload format")) == "Неподдерживаемый формат данных конфигурации."

    set_language("en")
    assert format_routing_error(ValueError("Profile 'Work' already exists")) == 'Profile "Work" already exists.'
    assert format_routing_error(ValueError("Profile 'Office' not found")) == 'Profile "Office" not found.'
    set_language("ru")
