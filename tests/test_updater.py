"""Unit tests for OTA update checking, delta verification, and UpdateDialog."""

from __future__ import annotations

import hashlib
import io
import json
import zipfile
from unittest import mock

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest

from ui.screen_about import ScreenAbout
from ui.screen_settings import SettingsScreen
from ui.update_dialog import UpdateDialog
from utils.theme import M3Theme
from utils.updater import (
    ReleaseInfo,
    apply_git_update,
    can_apply_git_update,
    download_and_stage_delta,
    fetch_latest_release,
    get_releases_api_url,
    get_releases_base_url,
    is_newer_version,
    normalize_update_channel,
    validate_delta_relpath,
    validate_github_url,
)


def _make_fake_resp(payload: bytes, headers: dict[str, str] | None = None):
    resp = mock.MagicMock()
    buf = io.BytesIO(payload)
    resp.read.side_effect = buf.read
    resp.headers = headers or {"Content-Length": str(len(payload))}
    resp.__enter__.return_value = resp
    resp.__exit__.return_value = False
    return resp


def test_semver_comparison():
    assert is_newer_version("0.1.3", "v0.1.4") is True
    assert is_newer_version("0.1.3-dev.2", "v0.1.3") is True
    assert is_newer_version("0.1.3", "v0.1.3-dev.2") is False
    assert is_newer_version("0.1.3", "v0.1.3") is False


def test_validate_github_url_allowlist():
    assert validate_github_url("https://api.github.com/repos/Socksicle/desktop/releases").startswith("https://")
    assert validate_github_url("https://objects.githubusercontent.com/github-production-release-asset-123/foo")

    for bad in (
        "http://api.github.com/repos/Socksicle/desktop/releases",
        "https://evil.example.com/delta.zip",
        "https://user:pass@github.com/Socksicle/desktop",
        "file:///C:/Windows/System32/calc.exe",
    ):
        with pytest.raises(ValueError):
            validate_github_url(bad)


def test_validate_delta_relpath():
    assert validate_delta_relpath("utils.cp311-win_amd64.pyd").as_posix() == "utils.cp311-win_amd64.pyd"
    assert validate_delta_relpath("ui.cp311-win_amd64.pyd").as_posix() == "ui.cp311-win_amd64.pyd"
    assert validate_delta_relpath("socksicle_core.cp311-win_amd64.pyd").as_posix() == "socksicle_core.cp311-win_amd64.pyd"
    assert validate_delta_relpath("assets/icons/add.svg").as_posix() == "assets/icons/add.svg"
    assert validate_delta_relpath("pyproject.toml").as_posix() == "pyproject.toml"

    for bad in (
        "",
        "../evil.pyd",
        "assets/../../evil.txt",
        "/etc/passwd",
        "C:/Windows/win.ini",
        "Socksicle.exe",
        "unknown/file.txt",
    ):
        with pytest.raises(ValueError):
            validate_delta_relpath(bad)


def test_fetch_latest_release_parses_markdown_and_assets():
    api_payload = json.dumps([
        {
            "tag_name": "v0.1.4",
            "html_url": "https://github.com/Socksicle/desktop/releases/tag/v0.1.4",
            "body": "## What's New\n- Faster **delta** updates\n- Fixed bug",
            "assets": [
                {
                    "name": "delta-manifest.json",
                    "browser_download_url": "https://github.com/Socksicle/desktop/releases/download/v0.1.4/delta-manifest.json",
                },
                {
                    "name": "Socksicle-0.1.4-Windows-Delta-x64.zip",
                    "browser_download_url": "https://github.com/Socksicle/desktop/releases/download/v0.1.4/Socksicle-0.1.4-Windows-Delta-x64.zip",
                },
                {
                    "name": "SHA256SUMS",
                    "browser_download_url": "https://github.com/Socksicle/desktop/releases/download/v0.1.4/SHA256SUMS",
                },
                {
                    "name": "malicious.zip",
                    "browser_download_url": "https://evil.example.com/Socksicle-0.1.4-Windows-Delta-x64.zip",
                },
            ],
        }
    ]).encode("utf-8")

    with mock.patch("utils.updater._open_github_url", return_value=_make_fake_resp(api_payload)):
        rel = fetch_latest_release()

    assert rel.tag_name == "v0.1.4"
    assert "Faster **delta** updates" in rel.body
    assert rel.delta_zip_name == "Socksicle-0.1.4-Windows-Delta-x64.zip"
    assert rel.delta_zip_url.startswith("https://github.com/")
    assert rel.manifest_url.endswith("/delta-manifest.json")
    assert rel.sha256sums_url.endswith("/SHA256SUMS")


def test_download_and_stage_delta_stages_only_changed_files(tmp_path):
    app_dir = tmp_path / "app"
    app_dir.mkdir()
    unchanged_bytes = b"unchanged-ui-module"
    old_utils_bytes = b"old-utils"
    new_utils_bytes = b"new-utils-v0.1.4"

    (app_dir / "ui.cp311-win_amd64.pyd").write_bytes(unchanged_bytes)
    (app_dir / "utils.cp311-win_amd64.pyd").write_bytes(old_utils_bytes)

    manifest_obj = {
        "version": "0.1.4",
        "files": [
            {
                "path": "ui.cp311-win_amd64.pyd",
                "size": len(unchanged_bytes),
                "sha256": hashlib.sha256(unchanged_bytes).hexdigest(),
            },
            {
                "path": "utils.cp311-win_amd64.pyd",
                "size": len(new_utils_bytes),
                "sha256": hashlib.sha256(new_utils_bytes).hexdigest(),
            },
        ],
    }
    manifest_bytes = json.dumps(manifest_obj).encode("utf-8")

    zip_buf = io.BytesIO()
    with zipfile.ZipFile(zip_buf, "w") as zf:
        zf.writestr("delta-manifest.json", manifest_bytes)
        zf.writestr("ui.cp311-win_amd64.pyd", unchanged_bytes)
        zf.writestr("utils.cp311-win_amd64.pyd", new_utils_bytes)
    zip_bytes = zip_buf.getvalue()
    zip_sha = hashlib.sha256(zip_bytes).hexdigest()
    sums_bytes = f"{zip_sha}  Socksicle-0.1.4-Windows-Delta-x64.zip\n".encode("utf-8")

    rel = ReleaseInfo(
        tag_name="v0.1.4",
        html_url="https://github.com/Socksicle/desktop/releases/tag/v0.1.4",
        body="Notes",
        delta_zip_url="https://github.com/Socksicle/desktop/releases/download/v0.1.4/Socksicle-0.1.4-Windows-Delta-x64.zip",
        delta_zip_name="Socksicle-0.1.4-Windows-Delta-x64.zip",
        manifest_url="https://github.com/Socksicle/desktop/releases/download/v0.1.4/delta-manifest.json",
        sha256sums_url="https://github.com/Socksicle/desktop/releases/download/v0.1.4/SHA256SUMS",
    )

    def _fake_open(url, accept="", timeout=12.0):
        if url.endswith("delta-manifest.json"):
            return _make_fake_resp(manifest_bytes)
        if url.endswith("SHA256SUMS"):
            return _make_fake_resp(sums_bytes)
        return _make_fake_resp(zip_bytes)

    with mock.patch("utils.updater._open_github_url", side_effect=_fake_open):
        stage_dir = download_and_stage_delta(rel, app_dir=app_dir, stage_root=tmp_path / "ota")

    assert (stage_dir / "utils.cp311-win_amd64.pyd").read_bytes() == new_utils_bytes
    assert not (stage_dir / "ui.cp311-win_amd64.pyd").exists()


def test_download_and_stage_delta_rejects_bad_sha256(tmp_path):
    app_dir = tmp_path / "app"
    app_dir.mkdir()
    manifest_bytes = json.dumps({
        "version": "0.1.4",
        "files": [
            {
                "path": "utils.cp311-win_amd64.pyd",
                "size": 3,
                "sha256": "0" * 64,
            }
        ],
    }).encode("utf-8")

    zip_buf = io.BytesIO()
    with zipfile.ZipFile(zip_buf, "w") as zf:
        zf.writestr("utils.cp311-win_amd64.pyd", b"abc")
    zip_bytes = zip_buf.getvalue()

    rel = ReleaseInfo(
        tag_name="v0.1.4",
        html_url="https://github.com/Socksicle/desktop/releases/tag/v0.1.4",
        delta_zip_url="https://github.com/Socksicle/desktop/releases/download/v0.1.4/Socksicle-0.1.4-Windows-Delta-x64.zip",
        delta_zip_name="Socksicle-0.1.4-Windows-Delta-x64.zip",
        manifest_url="https://github.com/Socksicle/desktop/releases/download/v0.1.4/delta-manifest.json",
    )

    def _fake_open(url, accept="", timeout=12.0):
        if url.endswith("delta-manifest.json"):
            return _make_fake_resp(manifest_bytes)
        return _make_fake_resp(zip_bytes)

    with mock.patch("utils.updater._open_github_url", side_effect=_fake_open):
        with pytest.raises(ValueError, match="SHA-256 mismatch"):
            download_and_stage_delta(rel, app_dir=app_dir, stage_root=tmp_path / "ota")


def test_update_dialog_renders_markdown_and_screen_about_integration(qapp):
    theme = M3Theme()
    rel = ReleaseInfo(
        tag_name="v99.0.0",
        html_url="https://github.com/Socksicle/desktop/releases/tag/v99.0.0",
        body="## Changelog\n- Added **OTA**\n- Fixed bug",
    )

    with (
        mock.patch("ui.update_dialog.can_apply_windows_delta", return_value=False),
        mock.patch("ui.update_dialog.can_apply_git_update", return_value=False),
    ):
        dlg = UpdateDialog(release=rel, current_version="0.1.3", theme=theme)
        assert "Changelog" in dlg.txt_informative.toPlainText()
        assert "OTA" in dlg.txt_informative.toPlainText()
        with mock.patch("ui.update_dialog.webbrowser.open") as open_mock:
            QTest.mouseClick(dlg._btn_update, Qt.LeftButton)
            open_mock.assert_called_once_with(rel.html_url)

    screen = ScreenAbout(theme=theme, settings={"language": "ru"})
    opened = []
    with mock.patch.object(screen, "_open_update_dialog", side_effect=lambda r: opened.append(r)):
        screen._on_release_check_finished(rel, "")
        assert opened == [rel]
        assert screen._pending_release is rel


def test_update_channel_urls_and_settings_combo(qapp):
    assert normalize_update_channel(None) == "stable"
    assert normalize_update_channel("dev") == "dev"
    assert get_releases_api_url("stable") == "https://api.github.com/repos/Socksicle/desktop/releases?per_page=1"
    assert get_releases_api_url("dev") == "https://api.github.com/repos/Socksicle/desktop-dev/releases?per_page=1"
    assert get_releases_base_url("dev") == "https://github.com/Socksicle/desktop-dev/releases/"

    dev_payload = json.dumps([
        {
            "tag_name": "v0.1.3-dev.2",
            "html_url": "https://github.com/Socksicle/desktop-dev/releases/tag/v0.1.3-dev.2",
            "body": "Dev release",
            "assets": [],
        }
    ]).encode("utf-8")
    with mock.patch("utils.updater._open_github_url", return_value=_make_fake_resp(dev_payload)) as open_mock:
        rel = fetch_latest_release(channel="dev")
    assert open_mock.call_args[0][0] == "https://api.github.com/repos/Socksicle/desktop-dev/releases?per_page=1"
    assert rel.html_url == "https://github.com/Socksicle/desktop-dev/releases/tag/v0.1.3-dev.2"

    theme = M3Theme()
    settings_screen = SettingsScreen({"update_channel": "stable"}, theme)
    settings_screen.open_section("system", "System")
    emitted = []
    settings_screen.settingChanged.connect(lambda k, v: emitted.append((k, v)))
    dev_idx = settings_screen.update_channel_combo.findData("dev")
    stable_idx = settings_screen.update_channel_combo.findData("stable")
    assert dev_idx >= 0 and stable_idx >= 0
    assert settings_screen.update_channel_combo.itemText(stable_idx) == "Stable"
    assert settings_screen.update_channel_combo.itemText(dev_idx) == "Dev"
    settings_screen.update_channel_combo.setCurrentIndex(dev_idx)
    assert ("update_channel", "dev") in emitted


def test_git_update_source_checkout(tmp_path):
    (tmp_path / ".git").mkdir()
    with (
        mock.patch("utils.updater.is_frozen", return_value=False),
        mock.patch("utils.updater.shutil.which", return_value="git"),
    ):
        assert can_apply_git_update(app_dir=tmp_path) is True

    with mock.patch("utils.updater.is_frozen", return_value=True):
        assert can_apply_git_update(app_dir=tmp_path) is False

    ok_proc = mock.MagicMock(returncode=0, stdout="", stderr="")
    with mock.patch("utils.updater.subprocess.run", return_value=ok_proc) as run_mock:
        apply_git_update(channel="dev", app_dir=tmp_path)
    cmd = run_mock.call_args[0][0]
    assert cmd == ["git", "pull", "--ff-only", "https://github.com/Socksicle/desktop-dev.git", "main"]

    err_proc = mock.MagicMock(returncode=1, stdout="", stderr="fatal: Not possible to fast-forward")
    with mock.patch("utils.updater.subprocess.run", return_value=err_proc):
        with pytest.raises(RuntimeError, match="fast-forward"):
            apply_git_update(channel="stable", app_dir=tmp_path)
