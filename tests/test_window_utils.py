"""Tests for tiling window manager detection, resizing, and phone-shaped window configuration."""
from unittest import mock
import os

from PySide6.QtCore import QPoint, Qt
from PySide6.QtWidgets import QWidget

from utils.window_utils import (
    configure_main_window,
    cursor_for_edge,
    get_phone_window_size,
    get_resize_edge,
    is_tiling_wm,
)


def test_override_env():
    with mock.patch.dict(os.environ, {"SOCKSICLE_TILING": "1"}):
        assert is_tiling_wm() is True
    with mock.patch.dict(os.environ, {"SOCKSICLE_TILING": "0"}):
        assert is_tiling_wm() is False


def test_floating_desktops():
    for de in ("KDE", "GNOME", "xfce", "cinnamon", "ubuntu:GNOME"):
        with mock.patch("sys.platform", "linux"), \
                mock.patch("utils.window_utils.platform_name", return_value="x11"), \
                mock.patch.dict(
                    os.environ,
                    {
                        "XDG_CURRENT_DESKTOP": de,
                        "XDG_SESSION_DESKTOP": de,
                        "HYPRLAND_INSTANCE_SIGNATURE": "",
                        "SWAYSOCK": "",
                        "I3SOCK": "",
                    },
                    clear=True,
                ):
            assert is_tiling_wm() is False, f"Failed for {de}"


def test_tiling_desktops():
    for wm in ("Hyprland", "sway", "i3", "bspwm", "river"):
        with mock.patch("sys.platform", "linux"), \
                mock.patch("utils.window_utils.platform_name", return_value="x11"), \
                mock.patch.dict(
                    os.environ,
                    {
                        "XDG_CURRENT_DESKTOP": wm,
                        "XDG_SESSION_DESKTOP": wm,
                    },
                    clear=True,
                ):
            assert is_tiling_wm() is True, f"Failed for {wm}"


def test_configure_main_window_tiling(qapp):
    w = QWidget()
    with mock.patch("utils.window_utils.is_tiling_wm", return_value=True), \
            mock.patch("utils.window_utils.get_phone_window_size",
                       return_value=(440, 800)):
        configure_main_window(w, 440, 800)
        assert w.minimumWidth() == 360
        assert w.minimumHeight() == 500
        assert w.width() == 440
        assert w.height() == 800
        # Process pending timers to test unlocking
        qapp.processEvents()


def test_configure_main_window_floating(qapp):
    w = QWidget()
    with mock.patch("utils.window_utils.is_tiling_wm", return_value=False):
        configure_main_window(w, 440, 800)
        assert w.minimumWidth() == 360
        assert w.maximumWidth() > 440


def test_get_resize_edge():
    # Top-left corner
    assert get_resize_edge(QPoint(2, 2), 440, 800) == (Qt.TopEdge | Qt.LeftEdge)
    # Bottom-right corner
    assert get_resize_edge(QPoint(435, 795), 440, 800) == (Qt.RightEdge | Qt.BottomEdge)
    # Right border
    assert get_resize_edge(QPoint(435, 400), 440, 800) == Qt.RightEdge
    # Interior
    assert get_resize_edge(QPoint(200, 200), 440, 800) is None


def test_apply_hyprland_window_rules():
    from utils.window_utils import apply_hyprland_window_rules

    # When not in Hyprland
    with mock.patch.dict(os.environ, {"HYPRLAND_INSTANCE_SIGNATURE": "", "HYPRLAND_CMD": ""}, clear=True):
        with mock.patch("subprocess.run") as mock_run:
            apply_hyprland_window_rules()
            mock_run.assert_not_called()

    # When in Hyprland with Lua eval support
    with mock.patch.dict(os.environ, {"HYPRLAND_INSTANCE_SIGNATURE": "sig123"}):
        with mock.patch("shutil.which", return_value="/usr/bin/hyprctl"), \
             mock.patch("subprocess.run") as mock_run:
            mock_run.return_value = mock.Mock(returncode=0, stdout=b"ok")
            apply_hyprland_window_rules()
            mock_run.assert_called_once()
            args = mock_run.call_args[0][0]
            assert args[0] == "hyprctl"
            assert args[1] == "eval"
            assert "rounding = 0" in args[2]
            assert "no_shadow = true" in args[2]
            assert "no_blur = true" in args[2]


def test_default_window_size_scales_for_desktop_and_compact():
    from PySide6.QtCore import QRect
    from utils.window_utils import get_default_window_size

    wide_screen = mock.Mock()
    wide_screen.availableGeometry.return_value = QRect(0, 0, 1920, 1040)
    assert get_default_window_size(wide_screen) == (440, 800)

    small_screen = mock.Mock()
    small_screen.availableGeometry.return_value = QRect(0, 0, 1024, 720)
    assert get_default_window_size(small_screen) == (440, 680)


def test_save_and_restore_window_geometry(qapp):
    from PySide6.QtCore import QRect
    from utils.window_utils import restore_window_geometry, save_window_geometry

    w = QWidget()
    w.resize(860, 700)
    w.move(50, 60)
    settings = {}
    with mock.patch("utils.window_utils.is_tiling_wm", return_value=False):
        save_window_geometry(w, settings)
        assert settings["window_geometry"]["w"] == 860
        assert settings["window_geometry"]["h"] == 700

        mock_screen = mock.Mock()
        mock_screen.availableGeometry.return_value = QRect(0, 0, 1920, 1080)
        w2 = QWidget()
        with mock.patch("PySide6.QtGui.QGuiApplication.screens", return_value=[mock_screen]):
            assert restore_window_geometry(w2, settings) is True
        assert w2.width() == 860
        assert w2.height() == 700

        # Off-screen geometry on disconnected monitor must be rejected
        offscreen = {"window_geometry": {"x": 5000, "y": 5000, "w": 860, "h": 700}}
        with mock.patch("PySide6.QtGui.QGuiApplication.screens", return_value=[mock_screen]):
            assert restore_window_geometry(w2, offscreen) is False


def test_window_geometry_skipped_on_tiling_wm(qapp):
    from utils.window_utils import restore_window_geometry, save_window_geometry

    w = QWidget()
    w.resize(1920, 1080)
    settings = {}
    with mock.patch("utils.window_utils.is_tiling_wm", return_value=True):
        save_window_geometry(w, settings)
        assert "window_geometry" not in settings

        existing = {"window_geometry": {"x": 0, "y": 0, "w": 1920, "h": 1080}}
        assert restore_window_geometry(w, existing) is False


def test_screen_main_split_view_and_live_retranslate(qapp):
    from ui.screen_main import ScreenMain
    from utils.i18n import get_language, set_language, tr
    from utils.theme import M3Theme

    prev = get_language()
    try:
        set_language("ru")
        sm = ScreenMain(M3Theme(preset_key="lavender"))
        sm.resize(440, 720)
        sm.show()
        qapp.processEvents()
        assert sm._is_split_mode is False
        assert sm._split_container.isHidden()

        sm.resize(900, 720)
        qapp.processEvents()
        assert sm._is_split_mode is True
        assert not sm._split_container.isHidden()

        set_language("en")
        sm.retranslate_ui()
        assert sm.status_label.text() == tr("status.disconnected")
        assert sm.filter_bar.labels == [tr("filter.all"), tr("filter.subs"), tr("filter.local")]
    finally:
        set_language(prev)


