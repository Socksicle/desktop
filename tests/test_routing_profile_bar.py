"""Unit tests for RoutingProfileBar and its integration with RoutingScreenView."""

import json
from pathlib import Path
from unittest.mock import MagicMock
import pytest

from PySide6.QtWidgets import QInputDialog, QFileDialog

from ui.message_box import MessageBox
from ui.routing_profile_bar import RoutingProfileBar
from ui.routing_export_dialog import RoutingExportDialog
from ui.routing_import_dialog import RoutingImportDialog
from ui.screen_routing import RoutingScreenView
from utils.routing_rules import RoutingRule, RULE_TYPE_APP, RULE_TYPE_DOMAIN, ACTION_PROXY, ACTION_DIRECT
from utils.routing_profiles import (
    ensure_routing_profiles,
    get_active_profile_name,
    list_routing_profiles,
    create_routing_profile,
)
from utils.theme import M3Theme


@pytest.fixture(autouse=True)
def _qapp_available(qapp):
    return qapp


def test_routing_profile_bar_initialization(qapp):
    settings = {
        "routing_profiles": {
            "Main": [],
            "Gaming": [{"id": "1", "target_type": "app", "value": "steam.exe"}],
            "Work": [],
        },
    }
    bar = RoutingProfileBar(settings, theme=M3Theme())
    assert bar.btn_new_section is not None
    assert bar.btn_import is not None
    assert bar.btn_export is not None
    assert list_routing_profiles(settings) == ["Main", "Gaming", "Work"]


def test_routing_profile_bar_new_profile_action(qapp, monkeypatch):
    settings = {"routing_profiles": {"Main": []}}
    bar = RoutingProfileBar(settings, theme=M3Theme())
    signals = []
    bar.profileChanged.connect(signals.append)

    monkeypatch.setattr(QInputDialog, "getText", lambda *args, **kwargs: ("AI / LLM", True))
    bar._action_new_profile()
    assert "AI / LLM" in list_routing_profiles(settings)
    assert "AI / LLM" in signals

    monkeypatch.setattr(QInputDialog, "getText", lambda *args, **kwargs: ("Ignored", False))
    bar._action_new_profile()
    assert "Ignored" not in list_routing_profiles(settings)

    warnings = []
    monkeypatch.setattr(MessageBox, "warning", lambda *args: warnings.append(args))
    monkeypatch.setattr(QInputDialog, "getText", lambda *args, **kwargs: ("   ", True))
    bar._action_new_profile()
    assert len(warnings) == 1

    monkeypatch.setattr(QInputDialog, "getText", lambda *args, **kwargs: ("Main", True))
    bar._action_new_profile()
    assert len(warnings) == 2


def test_routing_profile_bar_import_action_success(qapp, tmp_path, monkeypatch):
    rule = RoutingRule("imp1", RULE_TYPE_DOMAIN, "imported.com", action=ACTION_PROXY)
    payload = {
        "schema": "socksicle-routing-profile",
        "name": "Imported Profile",
        "routing_rules": [rule.to_dict()],
    }
    fpath = tmp_path / "valid_profile.json"
    fpath.write_text(json.dumps(payload), encoding="utf-8")

    settings = {"routing_profiles": {"Default": []}, "active_routing_profile": "Default"}
    bar = RoutingProfileBar(settings, theme=M3Theme())
    signals = []
    bar.profileChanged.connect(signals.append)

    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *args, **kwargs: (str(fpath), ""))
    monkeypatch.setattr(MessageBox, "success", lambda *args, **kwargs: None)

    bar._on_import_clicked()
    assert "Imported Profile" in list_routing_profiles(settings)
    assert get_active_profile_name(settings) == "Imported Profile"
    assert signals[-1] == "Imported Profile"


def test_routing_profile_bar_import_action_invalid_json(qapp, tmp_path, monkeypatch):
    bad_file = tmp_path / "bad.json"
    bad_file.write_text("{corrupt json", encoding="utf-8")

    settings = {"routing_profiles": {"Default": []}, "active_routing_profile": "Default"}
    bar = RoutingProfileBar(settings, theme=M3Theme())

    warnings = []
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *args, **kwargs: (str(bad_file), ""))
    monkeypatch.setattr(MessageBox, "warning", lambda *args, **kwargs: warnings.append(args))

    bar._on_import_clicked()
    assert len(warnings) == 1
    assert "Expecting property name" in str(warnings[0]) or "line" in str(warnings[0])


def test_routing_profile_bar_export_actions(qapp, tmp_path, monkeypatch):
    r1 = RoutingRule("1", RULE_TYPE_APP, "app1.exe")
    settings = {
        "routing_profiles": {"Main": [r1.to_dict()], "Work": []},
    }
    bar = RoutingProfileBar(settings, theme=M3Theme())

    out_bundle = tmp_path / "exported_bundle.json"
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *args, **kwargs: (str(out_bundle), ""))
    monkeypatch.setattr(MessageBox, "success", lambda *args, **kwargs: None)
    bar._export_all_profiles()
    assert out_bundle.is_file()
    b_data = json.loads(out_bundle.read_text(encoding="utf-8"))
    assert "Main" in b_data["profiles"]
    assert "Work" in b_data["profiles"]


def test_routing_screen_view_with_profile_bar_integration(qapp):
    from ui.screen_routing import RoutingSectionHeader

    r_main = RoutingRule("d1", RULE_TYPE_APP, "chrome.exe", name="Chrome", action=ACTION_DIRECT)
    r_gaming = RoutingRule("g1", RULE_TYPE_APP, "steam.exe", name="Steam", action=ACTION_PROXY)

    settings = {
        "routing_profiles": {
            "Main": [r_main.to_dict()],
            "Gaming": [r_gaming.to_dict()],
        },
    }
    view = RoutingScreenView(settings, theme=M3Theme())
    assert hasattr(view, "profile_bar")
    assert view.profile_bar is not None
    # Both Main and Gaming rules are active simultaneously
    assert [r.value for r in view._rules] == ["chrome.exe", "steam.exe"]
    headers = [w for w in view._section_widgets if isinstance(w, RoutingSectionHeader)]
    assert [h.section_name for h in headers] == ["Main", "Gaming"]

    # Collapsing Gaming hides its row widgets without removing its rules from routing_rules
    view._on_section_collapse_toggled("Gaming")
    assert [r.value for r in view._rules] == ["chrome.exe", "steam.exe"]
    assert all(not r.isVisible() for r in view._section_rows["Gaming"])


def test_profile_input_dialog_exec_and_get_text(qapp, monkeypatch):
    from ui.profile_input_dialog import ProfileInputDialog

    # 1. Direct dialog accept
    dlg = ProfileInputDialog(title="Test", prompt="Prompt", initial_text="Init", theme=M3Theme())
    assert dlg.input_field.text() == "Init"
    dlg.input_field.setText("Accepted Text")
    dlg.accept()
    assert dlg.result() == ProfileInputDialog.Accepted or dlg._result == ProfileInputDialog.Accepted
    assert dlg.get_value() == "Accepted Text"

    # 2. Direct dialog reject
    dlg2 = ProfileInputDialog(title="Test", prompt="Prompt", initial_text="Init", theme=M3Theme())
    dlg2.reject()
    assert dlg2._result == ProfileInputDialog.Rejected

    # 3. get_text helper when dialog accepted
    monkeypatch.setattr(ProfileInputDialog, "exec", lambda self: ProfileInputDialog.Accepted)
    monkeypatch.setattr(ProfileInputDialog, "get_value", lambda self: "Helper Value")
    val, ok = ProfileInputDialog.get_text(title="T", prompt="P")
    assert ok is True
    assert val == "Helper Value"

    # 4. get_text helper when dialog rejected
    monkeypatch.setattr(ProfileInputDialog, "exec", lambda self: ProfileInputDialog.Rejected)
    val, ok = ProfileInputDialog.get_text(title="T", prompt="P")
    assert ok is False
    assert val == ""


def test_routing_export_dialog_save_and_copy(qapp, tmp_path, monkeypatch):
    from PySide6.QtWidgets import QApplication

    target_file = tmp_path / "saved_export.json"
    payload = {"schema": "socksicle-routing-profile", "name": "Saved", "routing_rules": []}
    monkeypatch.setattr(MessageBox, "success", lambda *args, **kwargs: None)

    # 1. Save to file
    dlg = RoutingExportDialog(title="Export", default_filename="test.json", payload_dict=payload, theme=M3Theme())
    dlg.path_edit.setText(str(target_file))
    dlg._on_save()
    assert dlg._result == RoutingExportDialog.Accepted
    assert target_file.is_file()
    assert json.loads(target_file.read_text(encoding="utf-8"))["name"] == "Saved"

    # 2. Copy to clipboard
    dlg_copy = RoutingExportDialog(title="Export", default_filename="test.json", payload_dict=payload, theme=M3Theme())
    dlg_copy._on_copy_clipboard()
    assert dlg_copy._result == RoutingExportDialog.Accepted
    cb = QApplication.clipboard()
    if cb:
        assert '"name": "Saved"' in cb.text()


def test_routing_import_dialog_text_and_file(qapp, tmp_path, monkeypatch):
    settings = {"routing_profiles": {"Default": []}, "active_routing_profile": "Default"}
    monkeypatch.setattr(MessageBox, "success", lambda *args, **kwargs: None)
    monkeypatch.setattr(MessageBox, "warning", lambda *args, **kwargs: None)

    # 1. Import from text
    payload = {"schema": "socksicle-routing-profile", "name": "Pasted Profile", "routing_rules": []}
    dlg = RoutingImportDialog(settings=settings, theme=M3Theme())
    dlg.text_edit.setPlainText(json.dumps(payload))
    dlg._on_import()
    assert dlg._result == RoutingImportDialog.Accepted
    assert "Pasted Profile" in settings["routing_profiles"]

    # 2. Import from file path
    fpath = tmp_path / "file_profile.json"
    fpayload = {"schema": "socksicle-routing-profile", "name": "File Profile", "routing_rules": []}
    fpath.write_text(json.dumps(fpayload), encoding="utf-8")

    dlg_file = RoutingImportDialog(settings=settings, theme=M3Theme())
    dlg_file.path_edit.setText(str(fpath))
    dlg_file._on_import()
    assert dlg_file._result == RoutingImportDialog.Accepted
    assert "File Profile" in settings["routing_profiles"]


