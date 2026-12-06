import re
from pathlib import Path
from PySide6.QtGui import QGuiApplication, QImage, QWheelEvent
from PySide6.QtCore import Qt, QPoint, QPointF
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QLabel, QWidget, QPushButton

from utils.theme import M3Theme
from ui.screen_about import (
    ScreenAbout, CONTRIBUTORS,
    get_real_app_version,
    get_real_core_engine, get_real_os_version, get_real_hwid
)
from utils.platform_utils import get_real_device_name
from ui.blob_avatar_view import BlobAvatarView
from ui.legal_dialog import LegalDialog, load_legal_text
from ui.m3_scroll_area import M3ScrollArea, get_m3_scrollbar_stylesheet
from ui.screen_settings import SettingsScreen
from ui.message_box import MessageBox
from utils.icons import pixmap
from utils.i18n import set_language


def test_system_info_and_device_name_retrieval(monkeypatch):
    # Device name uses hostname only
    monkeypatch.setattr("utils.platform_utils.is_windows", lambda: False)
    monkeypatch.setattr("utils.platform_utils.socket.gethostname", lambda: "test-host")
    assert get_real_device_name() == "test-host"

    # Real data retrieval
    app_ver = get_real_app_version()
    toml_path = Path(__file__).resolve().parent.parent / "pyproject.toml"
    if toml_path.is_file():
        m = re.search(r'version\s*=\s*["\']([^"\']+)["\']', toml_path.read_text(encoding="utf-8"))
        if m:
            assert app_ver == m.group(1)
    assert bool(re.match(r"^\d+\.\d+(\.\d+)?", app_ver))
    assert "commit" not in app_ver
    assert len(get_real_device_name()) > 0
    assert "sing-box" in get_real_core_engine("sing-box")
    assert len(get_real_os_version()) > 0
    assert len(get_real_hwid()) > 0


def test_app_version_does_not_probe_cwd(tmp_path, monkeypatch):
    from utils import platform_utils
    platform_utils.get_real_app_version.cache_clear()
    fake_cwd = tmp_path / "foreign_project"
    fake_cwd.mkdir()
    (fake_cwd / "pyproject.toml").write_text('version = "99.99.99"\n', encoding="utf-8")
    monkeypatch.chdir(fake_cwd)
    # Ensure neither get_app_dir nor package root resolves to fake_cwd
    monkeypatch.setattr(platform_utils, "get_app_dir", lambda: tmp_path / "nonexistent")
    try:
        ver = platform_utils.get_real_app_version()
        assert ver != "99.99.99"
    finally:
        platform_utils.get_real_app_version.cache_clear()


def test_screen_about_full_flow(qapp):
    theme = M3Theme(preset_key="lavender")
    settings = {"engine": "sing-box", "hwid_value": "ABCDEF1234567890"}
    screen = ScreenAbout(theme, settings=settings)

    # 1. Structure check
    assert isinstance(screen.avatar, BlobAvatarView)
    assert screen.title_label.text() == "Socksicle"
    assert screen.version_label.text() == f"v{get_real_app_version()}"
    assert screen.val_device_name.text() == get_real_device_name()
    assert "sing-box" in screen.val_core_engine.text()
    assert "twscore" in screen.val_twscore.text()
    assert screen.edit_hwid.isReadOnly() and screen.edit_hwid.text() == "ABCDEF1234567890"
    assert screen.card_links is not None and screen.card_legal is not None
    assert len(screen._contrib_avatars) == len(CONTRIBUTORS)

    # 2. Copy HWID
    screen._copy_hwid()
    assert QGuiApplication.clipboard().text() == screen.hwid_value
    assert "Скопировано" in screen.btn_copy_hwid.text()

    # 3. Blur toggle on click & restore on hide
    screen.show()
    assert screen.edit_hwid.is_blurred()
    QTest.mouseClick(screen.edit_hwid, Qt.LeftButton)
    assert not screen.edit_hwid.is_blurred()
    QTest.mouseClick(screen.edit_hwid, Qt.LeftButton)
    assert screen.edit_hwid.is_blurred()
    QTest.mouseClick(screen.edit_hwid, Qt.LeftButton)
    assert not screen.edit_hwid.is_blurred()
    screen.hide()
    assert screen.edit_hwid.is_blurred()

    # 4. Dev unlock (5 clicks on card)
    unlocked = False
    screen.devUnlocked.connect(lambda: nonlocal_set())
    def nonlocal_set():
        nonlocal unlocked
        unlocked = True

    for _ in range(5):
        screen._on_hwid_card_clicked(None)
    assert unlocked is True

    # 5. Version button starts loading animation and handles update check
    assert isinstance(screen.version_btn, QPushButton)
    QTest.mouseClick(screen.version_btn, Qt.LeftButton)
    assert screen.version_btn._loading is True
    assert screen.version_btn._spin_timer.isActive() is True
    assert "Проверка" in screen.version_btn.text()

    # No update (older pre-release tag) -> shows "Актуально"
    screen._on_update_check_finished("v0.1.2-rc.1", "https://github.com/Socksicle/desktop/releases/tag/v0.1.2-rc.1", "")
    assert screen.version_btn._loading is False
    assert screen.version_btn.text() == "Актуально"

    # Newer tag -> shows "vX.Y.Z → v99.0.0" and opens release URL on click
    opened_urls = []
    from unittest import mock
    with mock.patch("ui.screen_about.webbrowser.open", side_effect=lambda u: opened_urls.append(u)):
        screen._on_update_check_finished("v99.0.0", "https://github.com/Socksicle/desktop/releases/tag/v99.0.0", "")
        assert screen.version_btn.text() == f"v{get_real_app_version()} → v99.0.0"
        QTest.mouseClick(screen.version_btn, Qt.LeftButton)
        assert opened_urls == ["https://github.com/Socksicle/desktop/releases/tag/v99.0.0"]

    # 6. Eye toggle button & logs signal
    assert screen.edit_hwid.is_blurred()
    QTest.mouseClick(screen.btn_toggle_hwid, Qt.LeftButton)
    assert not screen.edit_hwid.is_blurred()
    QTest.mouseClick(screen.btn_toggle_hwid, Qt.LeftButton)
    assert screen.edit_hwid.is_blurred()

    logs_requested = []
    screen.showLogsRequested.connect(lambda: logs_requested.append(True))
    QTest.mouseClick(screen.btn_open_logs, Qt.LeftButton)
    assert logs_requested == [True]

    # 7. Compact width (440px) never overflows viewport horizontally
    screen.resize(440, 800)
    screen.show()
    qapp.processEvents()
    vp_w = screen.scroll_area.viewport().width()
    assert screen.card_info.width() <= vp_w
    assert screen.card_hwid.width() <= vp_w
    assert screen.card_links.width() <= vp_w


def test_version_comparison_helpers():
    from ui.screen_about import _is_newer_version, _format_v

    assert _format_v("0.1.3") == "v0.1.3"
    assert _format_v("v0.1.3") == "v0.1.3"
    assert _is_newer_version("0.1.3", "v0.1.4") is True
    assert _is_newer_version("0.1.3", "v0.1.4-rc.1") is True
    assert _is_newer_version("0.1.3", "v0.1.3") is False
    assert _is_newer_version("0.1.3", "v0.1.3-rc.1") is False
    assert _is_newer_version("0.1.3", "v0.1.2-rc.1") is False
