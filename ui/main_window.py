import logging
import sys
import time

from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QFrame, QDialog,
    QApplication, QStackedWidget, QLineEdit, QTextEdit, QPlainTextEdit,
)
from .message_box import MessageBox
from PySide6.QtCore import (
    Qt, QTimer, Slot, Signal, QRunnable, QThreadPool,
)
from PySide6.QtGui import QKeySequence, QShortcut, QRegion, QPainterPath, QColor
from urllib.parse import urlparse

from .header_bar import HeaderBar
from .tray_manager import TrayManager
from .notification import NotificationManager, NotificationType
from .add_server_dialog import AddServerDialog
from .connection_log_dialog import ConnectionLogDialog
from .taskbar_view import TaskbarView
from .screen_main import ScreenMain
from .screen_settings import SettingsScreen
from .screen_about import ScreenAbout
from .edit_subscription_dialog import EditSubscriptionDialog
from .bottom_fade_overlay import BottomFadeOverlay

from utils import twinsock
from utils.connection_manager import ConnectionManager
from utils.i18n import set_language, tr, trn
from utils.server_manager import ServerManager
from utils.server_model import server_identity
from utils.server_filter import sort_servers
from utils.subscription_manager import SubscriptionManager
from utils.subscription_store import get_last_fetch_error
from utils.ping import DEFAULT_PING_METHOD, DEFAULT_PING_TIMEOUT, DEFAULT_PING_CONCURRENCY
from utils.theme import M3Theme
from utils.platform_utils import get_app_dir
from utils.window_utils import (
    configure_main_window,
    cursor_for_edge,
    get_default_window_size,
    get_resize_edge,
    restore_window_geometry,
    save_window_geometry,
    start_window_move,
    start_window_resize,
)
from utils.engines.engine_manager import get_engine, get_current_engine, EngineType
from utils.startup_utils import show_backend_missing, show_singbox_outdated
from .theme_transition import (
    ThemeColorTransition,
    apply_theme_tokens,
    theme_tokens,
)

log = logging.getLogger("main_window")


class _ToggleJob(QRunnable):
    """Run one ConnectionManager.toggle() off the GUI thread."""

    def __init__(self, manager, server, connect):
        super().__init__()
        self._manager = manager
        self._server = server
        self._connect = connect

    def run(self):
        try:
            self._manager.toggle(self._server, self._connect)
        except Exception:
            log.exception("Toggle job failed")


class _ShutdownJob(QRunnable):
    """Disconnect active tunnel and clean up killswitch off the GUI thread."""

    def __init__(self, window):
        super().__init__()
        self._window = window

    def run(self):
        try:
            self._window.connection_manager.disconnect()
        except Exception as e:
            log.debug("Connection disconnect error on quit: %s", e)
        try:
            from utils.killswitch import KillSwitchManager
            KillSwitchManager.get_instance().cleanup()
        except (ImportError, AttributeError, OSError, RuntimeError) as e:
            log.debug("Kill switch cleanup skipped on quit: %s", e)
        self._window._shutdownFinished.emit()


class RoundedWindow(QWidget):

    _shutdownFinished = Signal()

    def __init__(self):
        super().__init__()
        self._quitting = False
        self._shutdownFinished.connect(self._on_shutdown_finished, Qt.QueuedConnection)
        self.server_manager = ServerManager()
        self.manual_servers = self.server_manager.manual_servers
        self.settings = self.server_manager.settings
        set_language(self.settings.get("language", "ru"))
        self.theme = M3Theme(
            preset_key=self.settings.get("theme_preset", "dynamic"),
            seed=self._custom_theme_seed(),
            spec=self.settings.get("theme_spec", "2021"),
        )
        self._filter_mode = 0
        self._selected_server_key = self.settings.get("selected_server_key", None)

        self.setWindowTitle("Socksicle")
        if not restore_window_geometry(self, self.settings):
            def_w, def_h = get_default_window_size()
            configure_main_window(self, def_w, def_h)

        self._geometry_save_timer = QTimer(self)
        self._geometry_save_timer.setSingleShot(True)
        self._geometry_save_timer.setInterval(400)
        self._geometry_save_timer.timeout.connect(self._persist_window_geometry)

        icon_file = get_app_dir() / "icon.svg"
        self.icon_path = str(icon_file) if icon_file.exists() else "icon.svg"

        self.tray_manager = TrayManager(self.theme, self.icon_path)
        self._update_app_icon()
        self.notification_manager = NotificationManager(self.tray_manager, self.settings)
        self.tray_manager.showHideRequested.connect(self._toggle_visibility)
        self.tray_manager.quitRequested.connect(self.quit_app)
        self.tray_manager.connectRequested.connect(self._on_connect_from_tray)
        self.tray_manager.connectToggleRequested.connect(lambda: self.toggle_connection(True))
        self.tray_manager.disconnectRequested.connect(self._on_disconnect_from_tray)
        self.tray_manager.tunModeRequested.connect(self._on_tun_toggled)
        self.tray_manager.set_tun_mode(self.settings.get("tun_mode", False))
        if self._selected_server_key:
            self.tray_manager.set_selected_server(self._selected_server_key)
        self.tray_manager.update_status(is_connected=False)

        self.subscription_manager = SubscriptionManager(self.settings)
        self.connection_manager = ConnectionManager(self.settings)
        self.connection_manager.apply_settings(self.settings)

        if self.settings.get("update_subs_on_startup", True):
            QTimer.singleShot(3000, self.subscription_manager.update_all)
        if self.settings.get("ping_on_startup", False):
            QTimer.singleShot(1500, self._ping_all_on_startup)

        self.connection_manager.statusChanged.connect(self.on_status_changed)
        self.connection_manager.connectionStateChanged.connect(self.on_connection_state_changed)
        self.connection_manager.logUpdated.connect(self.add_log)
        self.connection_manager.geoInfoReady.connect(self.update_geo_ui)
        self.connection_manager.geoError.connect(self.on_geo_error)
        self.connection_manager.pingResultReady.connect(self.update_ping_ui)
        self.connection_manager.killSwitchFailed.connect(self._on_killswitch_failed)
        self.subscription_manager.updated.connect(self._on_sub_updated)
        self.subscription_manager.updateFailed.connect(self._on_sub_update_failed)

        self.log_dialog = ConnectionLogDialog(self, self.theme)
        self._ping_all_generation = 0
        self._theme_transition = ThemeColorTransition(self)
        self._theme_transition.frame.connect(self._on_theme_frame)
        self._theme_transition.finished.connect(self._on_theme_transition_finished)
        self._theme_target_tokens: dict = {}
        self._pinging_keys: set = set()
        self._refreshing_key = None

        self.main_layout = QVBoxLayout(self)
        margin = 10 if sys.platform == "win32" else 0
        self.main_layout.setContentsMargins(margin, margin, margin, margin)

        self.container = QFrame()
        self.container.setObjectName("rootContainer")
        self.container.setStyleSheet(
            f"QFrame#rootContainer {{ background-color: {self.theme.surface}; border-radius: 32px; border: none; outline: none; }}")
        self.main_layout.addWidget(self.container)

        self.inner_layout = QVBoxLayout(self.container)
        self.inner_layout.setContentsMargins(0, 0, 0, 0)
        self.inner_layout.setSpacing(0)

        self.header_bar = HeaderBar(self.theme, self.container)
        self.header_bar.closeRequested.connect(self.close)
        # Power-user shortcuts
        self._shortcut_search = QShortcut(QKeySequence("Ctrl+F"), self)
        self._shortcut_search.activated.connect(self._toggle_search_bar)
        self._shortcut_toggle = QShortcut(QKeySequence("Ctrl+X"), self)
        self._shortcut_toggle.activated.connect(self._on_toggle_connection_shortcut)
        self._shortcut_import = QShortcut(QKeySequence("Ctrl+V"), self)
        self._shortcut_import.activated.connect(self._on_auto_import_shortcut)
        self._shortcut_refresh = QShortcut(QKeySequence("Ctrl+R"), self)
        self._shortcut_refresh.activated.connect(self._on_refresh_subscription_shortcut)
        self.inner_layout.addWidget(self.header_bar)

        self.screen_stack = QStackedWidget()

        self.screen_main = ScreenMain(
            self.theme,
            invert_scroll=self.settings.get("invert_scroll", False),
            ping_display_mode=self.settings.get("ping_display", 0),
        )
        self.screen_main.connectClicked.connect(self.on_vpn_switch_clicked)
        self.connection_manager.trafficUpdated.connect(self.screen_main.update_traffic_speed)
        self.screen_main.filterChanged.connect(self._on_filter_changed)
        self.header_bar.tunToggled.connect(self._on_tun_toggled)
        self.header_bar.set_tun_mode(self.settings.get("tun_mode", False), animate=False)
        self.screen_main.card_active.clicked.connect(self._on_card_active_clicked)
        self.screen_main.set_cards_visibility(
            self.settings.get("show_active_server_card", False),
            self.settings.get("show_ip_card", False),
        )
        self.screen_main.set_show_flags(self.settings.get("show_flags", False))
        self.screen_main.set_show_traffic_speed(self.settings.get("show_traffic_speed", True))

        self.server_panel = self.screen_main.server_panel
        self.server_panel.serverSelected.connect(self._on_server_selected)
        self.server_panel.serverDeleted.connect(self._on_server_deleted)
        self.server_panel.groupCollapseToggled.connect(self._on_group_collapsed)
        self.server_panel.groupPingRequested.connect(self._on_ping_group)
        self.server_panel.groupRefreshRequested.connect(self._refresh_subscription)
        self.server_panel.groupEditRequested.connect(self._edit_subscription)
        self.server_panel.groupPinToggled.connect(self._toggle_group_pin)
        self.server_panel.groupDeleteRequested.connect(self._delete_subscription)
        self.server_panel.pingFinished.connect(self._on_group_ping_finished)

        self.screen_stack.addWidget(self.screen_main)

        self.screen_settings = SettingsScreen(self.settings, self.theme)
        self.screen_settings.themeChanged.connect(self._on_settings_theme_changed)
        self.screen_settings.settingChanged.connect(self._on_setting_value_changed)
        self.screen_settings.showLogsRequested.connect(self.show_log_dialog)
        self.screen_stack.addWidget(self.screen_settings)

        self.screen_about = ScreenAbout(self.theme, settings=self.settings)
        self.screen_about.showLogsRequested.connect(self.show_log_dialog)
        self.screen_stack.addWidget(self.screen_about)

        self.inner_layout.addWidget(self.screen_stack, 1)

        self.bottom_fade = BottomFadeOverlay(self.theme, self.container)

        from ui.theme_qss import set_role
        self.taskbar_container = QWidget(self.container)
        self.taskbar_container.setObjectName("taskbarContainer")
        self.taskbar_container.setAttribute(Qt.WA_TranslucentBackground, True)
        set_role(self.taskbar_container, "transparent-box")
        tc_layout = QHBoxLayout(self.taskbar_container)
        tc_layout.setContentsMargins(0, 0, 0, 0)
        tc_layout.setAlignment(Qt.AlignCenter)
        self.taskbar = TaskbarView(parent=self.taskbar_container, theme=self.theme)
        self.taskbar.tabChanged.connect(self._on_taskbar_tab_changed)
        self.taskbar.addClicked.connect(self.show_add_dialog)
        self.taskbar.searchTextChanged.connect(self._on_search_text)
        tc_layout.addWidget(self.taskbar)

        self._dragging = False

        self.apply_theme_styles(refresh=False)
        self._refresh_server_list()
        self._layout_overlays()

    def _layout_overlays(self):
        w = self.container.width()
        h = self.container.height()
        if w <= 0 or h <= 0:
            return

        self._apply_container_mask()
        fade_h = 110
        self.bottom_fade.setGeometry(0, max(0, h - fade_h), w, fade_h)
        self.bottom_fade.raise_()

        self.taskbar_container.adjustSize()
        th = self.taskbar_container.height()
        self.taskbar_container.setGeometry(16, h - th - 22, max(0, w - 32), th)
        self.taskbar_container.raise_()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._layout_overlays()
        if hasattr(self, "_geometry_save_timer"):
            self._geometry_save_timer.start()

    def moveEvent(self, event):
        super().moveEvent(event)
        if hasattr(self, "_geometry_save_timer"):
            self._geometry_save_timer.start()

    def _persist_window_geometry(self):
        save_window_geometry(self, self.settings)
        self.server_manager.save_settings()

    def _apply_container_mask(self):
        """Ensure clean anti-aliased corners without 1-bit raster mask artifacts."""
        self.clearMask()
        self.container.clearMask()

    def _toggle_search_bar(self):
        if self.taskbar.is_search_open():
            focused = QApplication.focusWidget() or self.focusWidget()
            if focused is not self.taskbar.capsule.search_input:
                self.taskbar.capsule.search_input.setFocus()
                self.taskbar.capsule.search_input.selectAll()
                return
        self.taskbar.toggle_search()

    def _on_toggle_connection_shortcut(self):
        focused = QApplication.focusWidget() or self.focusWidget()
        if isinstance(focused, (QLineEdit, QTextEdit, QPlainTextEdit)) and not focused.isReadOnly():
            focused.cut()
            return
        self.toggle_connection()

    def _on_auto_import_shortcut(self):
        focused = QApplication.focusWidget() or self.focusWidget()
        if isinstance(focused, (QLineEdit, QTextEdit, QPlainTextEdit)) and not focused.isReadOnly():
            focused.paste()
            return
        if self.screen_stack.currentIndex() != 0:
            self.taskbar.select_tab(0)
        self.auto_import_from_clipboard()

    def _on_refresh_subscription_shortcut(self):
        focused = QApplication.focusWidget() or self.focusWidget()
        if isinstance(focused, (QLineEdit, QTextEdit, QPlainTextEdit)):
            return
        self.refresh_active_subscription()

    def refresh_active_subscription(self):
        if self._refreshing_key is not None:
            return
        subs = self.subscription_manager.subscriptions
        if not subs:
            self.notification_manager.notify(
                NotificationType.SUB_ERROR,
                tr("dlg.info"),
                tr("sub.no_subscriptions"),
            )
            return

        target_sub = None
        curr_srv = self.connection_manager.current_server
        if curr_srv:
            target_key = getattr(curr_srv, "key", None)
            for s in subs:
                if any(getattr(srv, "key", None) == target_key for srv in s.get("servers", [])):
                    target_sub = s.get("name")
                    break

        if not target_sub and self._selected_server_key:
            for s in subs:
                if any(server_identity(srv) == self._selected_server_key for srv in s.get("servers", [])):
                    target_sub = s.get("name")
                    break

        if not target_sub:
            target_sub = subs[0].get("name")

        if target_sub:
            self._refresh_subscription(target_sub)

    def _on_search_text(self, text: str):
        self.server_panel.set_query(text or "")

    def _on_taskbar_tab_changed(self, idx: int):
        self.screen_stack.setCurrentIndex(idx)
        self.header_bar.tun_bar.setVisible(idx == 0)
        if idx == 0:
            self.header_bar.set_title("Socksicle")
        elif idx == 1:
            self.header_bar.set_title(tr("nav.settings"))
        elif idx == 2:
            self.header_bar.set_title(tr("nav.about"))
            self.screen_about.refresh_data()

    def _on_filter_changed(self, mode: int):
        self._filter_mode = mode
        self._refresh_server_list()

    def _on_card_active_clicked(self):
        # Tap on the active card scrolls to the server list (Android behavior)
        self.screen_main.scroll_to_list()

    def _custom_theme_seed(self):
        cand = QColor(str(self.settings.get("theme_custom_color", "")))
        return cand if cand.isValid() else None

    def _on_settings_theme_changed(self, key: str):
        self.settings["theme_preset"] = key
        self.server_manager.save_settings()
        start = theme_tokens(self.theme)
        probe = M3Theme(
            preset_key=key,
            seed=self._custom_theme_seed(),
            spec=self.settings.get("theme_spec", "2021"),
        )
        end = theme_tokens(probe)
        self._target_preset_key = probe.preset_key
        self._target_is_amoled = probe.is_amoled
        self._target_spec = probe.spec
        self.theme.preset_key = probe.preset_key
        self.theme.is_amoled = probe.is_amoled
        self.theme.spec = probe.spec
        if start == end:
            apply_theme_tokens(self.theme, end)
            self._clear_icon_cache()
            self.apply_theme_styles()
            return
        self._theme_target_tokens = end
        self._theme_transition.start(start, end)

    def _clear_icon_cache(self):
        try:
            from utils import icons as _icons
            _icons.clear_cache()
        except (ImportError, AttributeError, RuntimeError) as e:
            log.debug("Icon cache clear skipped: %s", e)

    @Slot(object)
    def _on_theme_frame(self, tokens):
        apply_theme_tokens(self.theme, tokens)
        self.apply_theme_fast()

    def apply_theme_fast(self):
        """Ultra-fast (<1ms) visual styling for intermediate theme transition frames.

        Avoids full QWidget tree repolishing (app.setStyleSheet) and expensive
        multi-screen CSS recalculations during animation ticks.
        """
        from ui.theme_qss import build_app_stylesheet
        self.container.setStyleSheet(build_app_stylesheet(self.theme))
        if hasattr(self, "header_bar") and self.header_bar:
            if hasattr(self.header_bar, "apply_theme_fast"):
                self.header_bar.apply_theme_fast(self.theme)
            else:
                self.header_bar.apply_theme(self.theme)
        if hasattr(self, "taskbar") and self.taskbar:
            self.taskbar.apply_theme(self.theme)
        if hasattr(self, "bottom_fade") and self.bottom_fade:
            self.bottom_fade.theme = self.theme
            self.bottom_fade.update()

        cur = self.screen_stack.currentWidget()
        if cur is self.screen_settings and hasattr(self.screen_settings, "apply_theme_fast"):
            self.screen_settings.apply_theme_fast(self.theme)
        elif cur is self.screen_main and hasattr(self.screen_main, "apply_theme_fast"):
            self.screen_main.apply_theme_fast(self.theme)

    @Slot()
    def _on_theme_transition_finished(self):
        if hasattr(self, "_target_preset_key"):
            self.theme.preset_key = self._target_preset_key
            self.theme.is_amoled = getattr(self, "_target_is_amoled", False)
            self.theme.spec = getattr(self, "_target_spec", "2021")
        if self._theme_target_tokens:
            apply_theme_tokens(self.theme, self._theme_target_tokens)
            self._theme_target_tokens = {}
        self._clear_icon_cache()
        self.apply_theme_styles()

    def _on_setting_value_changed(self, key: str, val):
        self.settings[key] = val
        self.server_manager.save_settings()

        if key == "invert_scroll":
            self.screen_main.scroll.set_invert_scroll(val)
            self.screen_settings.scroll_area.set_invert_scroll(val)
            self.screen_about.scroll_area.set_invert_scroll(val)
        elif key == "ping_display":
            self.screen_main.set_ping_display_mode(int(val))
        elif key in ("show_active_server_card", "show_ip_card"):
            self.screen_main.set_cards_visibility(
                self.settings.get("show_active_server_card", False),
                self.settings.get("show_ip_card", False),
            )
        elif key == "show_flags":
            self.screen_main.set_show_flags(bool(val))
        elif key == "show_traffic_speed":
            self.screen_main.set_show_traffic_speed(bool(val))
        elif key == "language":
            self.retranslate_ui()
        elif key == "server_sort":
            self._refresh_server_list()
        elif key == "engine":
            if not self.settings.get("tun_mode", False):
                self.connection_manager.switch_engine(get_current_engine(self.settings))
        elif key == "tun_mode":
            self._apply_tun_mode(val)
            self.header_bar.set_tun_mode(val, animate=True)
            if hasattr(self, "tray_manager") and self.tray_manager:
                self.tray_manager.set_tun_mode(val)

        self.connection_manager.apply_settings(self.settings)

    def _apply_tun_mode(self, val):
        if val:
            engine = get_engine(EngineType.SINGBOX)
        else:
            # "auto" and unknown values normalize to sing-box here
            # (EngineType(val) would raise for "auto").
            engine = get_current_engine(self.settings)
        self.connection_manager.switch_engine(engine)

    def _on_tun_toggled(self, on: bool):
        self.settings["tun_mode"] = bool(on)
        self.server_manager.save_settings()
        self.header_bar.set_tun_mode(bool(on), animate=True)
        self.screen_settings.set_tun_mode(bool(on))
        self._apply_tun_mode(bool(on))
        self.connection_manager.apply_settings(self.settings)
        if hasattr(self, "tray_manager") and self.tray_manager:
            self.tray_manager.set_tun_mode(bool(on))

    def on_vpn_switch_clicked(self):
        self.toggle_connection()

    def _ensure_backend(self):
        engine = self.connection_manager.engine
        binary = engine.find_binary()
        if binary is None or not binary.exists():
            show_backend_missing(parent=self)
            return False
        if engine.engine_type == EngineType.SINGBOX:
            try:
                from utils.engines.singbox_engine import (
                    get_singbox_version,
                    is_singbox_version_supported,
                )
                version_str, version = get_singbox_version(binary)
                if not is_singbox_version_supported(version):
                    show_singbox_outdated(parent=self, version_str=version_str)
            except Exception as e:
                log.debug("sing-box version check skipped: %s", e)
        return True

    @Slot(dict)
    def update_geo_ui(self, info):
        if self.connection_manager.is_connected:
            # The card stores the raw flag and applies show_flags itself, so
            # toggling the setting restores it without waiting for new geo.
            location = f"{info.get('city', '')}, {info.get('country', '')}".strip(" ,")
            self.screen_main.card_telemetry.set_geo_info(
                info.get("ip", "-"),
                location,
                info.get("flag", "🌐")
            )
            flag = info.get("flag", "🌐") if self.settings.get("show_flags", False) else ""
            curr = self.connection_manager.current_server
            srv_name = getattr(curr, "name", "") if curr else ""
            mode = "TUN" if self.settings.get("tun_mode", False) else tr("tray.mode_proxy")
            self.notification_manager.notify_connected(
                info.get("ip", ""),
                flag=flag,
                server_name=srv_name,
                location=location,
                mode=mode,
            )

    @Slot(str)
    def on_geo_error(self, reason):
        pass

    @Slot(str)
    def _on_killswitch_failed(self, reason: str):
        """Stop the session when the requested Kill Switch cannot be enabled."""
        message = tr("killswitch.failed").format(reason=reason)
        log.warning("Kill Switch failed: %s", reason)
        if self.connection_manager.is_connected:
            self.connection_manager.disconnect()
            self.screen_main.set_status(tr("status.error"), False, is_error=True)
        self.notification_manager.notify_killswitch_failed(reason)
        MessageBox.warning(self, tr("killswitch.title"), message)

    @Slot(object)
    def update_ping_ui(self, ms):
        if not self.connection_manager.is_connected:
            return
        self.screen_main.card_active.set_latency(ms)

    def on_status_changed(self, msg, err):
        if not self.connection_manager.is_connected and not self.connection_manager.is_connecting:
            self._ping_all_generation += 1
        is_conn = self.connection_manager.is_connected
        is_connecting = self.connection_manager.is_connecting or self.connection_manager.is_reconnecting or "Reconnecting" in msg
        curr_srv = self.connection_manager.current_server
        srv_name = curr_srv.name if curr_srv else None
        if hasattr(self, "tray_manager") and self.tray_manager:
            self.tray_manager.set_disconnect_enabled(is_conn or is_connecting)
            self.tray_manager.update_status(
                is_connected=is_conn,
                server_name=srv_name,
                is_connecting=is_connecting and not is_conn
            )
            if curr_srv:
                self.tray_manager.set_selected_server(curr_srv)
        if err:
            self.screen_main.set_status(tr("status.error"), False, is_error=True)
            self.notification_manager.notify_connection_error(msg)
        elif self.connection_manager.is_connected:
            self.screen_main.set_status(tr("status.connected"), True)
            self.screen_main.card_telemetry.start_session()
            if self.connection_manager.current_geo:
                geo = self.connection_manager.current_geo
                self.screen_main.card_telemetry.set_geo_info(
                    geo.get("ip", "-"),
                    f"{geo.get('city', '')}, {geo.get('country', '')}".strip(" ,"),
                    geo.get("flag", "🌐")
                )
        elif self.connection_manager.is_connecting or self.connection_manager.is_reconnecting or "Reconnecting" in msg:
            # A hot-reconnect emits "Disconnected" internally first: it must
            # never reset the hero button mid-handshake (spin would stop).
            if msg == tr("engine.disconnected"):
                msg = tr("status.connecting")
            self.screen_main.set_status(msg or tr("status.connecting"), False, is_connecting=True)
        else:
            self.screen_main.set_status(tr("status.disconnected"), False)
            self.screen_main.card_telemetry.stop_session()

    def on_connection_state_changed(self, conn):
        if conn:
            self.screen_main.set_status(tr("status.connected"), True)
        elif not self.connection_manager.is_connecting and not self.connection_manager.is_reconnecting:
            self.screen_main.set_status(tr("status.disconnected"), False)
        if hasattr(self, "tray_manager") and self.tray_manager:
            curr_srv = self.connection_manager.current_server
            srv_name = curr_srv.name if curr_srv else None
            is_connecting = self.connection_manager.is_connecting or self.connection_manager.is_reconnecting
            self.tray_manager.update_status(
                is_connected=bool(conn),
                server_name=srv_name,
                is_connecting=is_connecting and not bool(conn)
            )
            if curr_srv:
                self.tray_manager.set_selected_server(curr_srv)
        for item in self.server_panel._server_items:
            item.radio.update()

    def _save_selected_server_key(self, key: str | None):
        self._selected_server_key = key
        if self.settings.get("selected_server_key") != key:
            self.settings["selected_server_key"] = key
            self.server_manager.save_settings()
        if hasattr(self, "tray_manager") and self.tray_manager:
            self.tray_manager.set_selected_server(key)

    def _on_server_selected(self, idx):
        servers = self._current_servers()
        if 0 <= idx < len(servers):
            selected = servers[idx]
            if self.connection_manager.is_connected or self.connection_manager.is_connecting:
                curr = self.connection_manager.current_server
                if curr and curr.key == selected.key:
                    return
                from utils.engines.common import needs_xray_bridge
                selected_needs_bridge = needs_xray_bridge(selected)
                curr_needs_bridge = needs_xray_bridge(curr) if curr else False
                if selected_needs_bridge or curr_needs_bridge:
                    if curr:
                        curr_target = server_identity(curr)
                        curr_idx = next((i for i, s in enumerate(servers) if server_identity(s) == curr_target), -1)
                        if curr_idx >= 0:
                            self.server_panel.set_selected_index(curr_idx)
                        self._save_selected_server_key(curr_target)
                        self.screen_main.card_active.set_server({
                            "name": curr.name,
                            "server": curr.host,
                            "server_port": curr.port,
                            "flag": curr.flag_emoji,
                            "proto": curr.protocol.value,
                        })
                    MessageBox.information(
                        self,
                        tr("dlg.hotswap_unsupported_title"),
                        tr("dlg.hotswap_xhttp_text"),
                        theme=self.theme,
                    )
                    return

            self._save_selected_server_key(server_identity(selected))
            self.screen_main.card_active.set_server({
                "name": selected.name,
                "server": selected.host,
                "server_port": selected.port,
                "flag": selected.flag_emoji,
                "proto": selected.protocol.value,
            })
            if self.connection_manager.is_connected or self.connection_manager.is_connecting:
                self.toggle_connection(True)

    def toggle_connection(self, connect=None):
        if connect is None:
            connect = not (self.connection_manager.is_connected or self.connection_manager.is_connecting)
        if connect:
            if not self._ensure_backend():
                return
            tun_mode = bool(self.settings.get("tun_mode", False))
            if tun_mode:
                from utils.platform_utils import (
                    is_admin, elevate_restart, is_windows, is_linux,
                    grant_tun_capabilities
                )
                if is_windows() and not is_admin():
                    reply = MessageBox.question(
                        self, tr("dlg.admin_title"), tr("dlg.admin_text"),
                        MessageBox.Yes | MessageBox.No,
                        MessageBox.Yes)
                    if reply == MessageBox.Yes:
                        elevate_restart()
                    return
                if is_linux():
                    # grant_tun_capabilities is a silent no-op when privileges
                    # are already in place; prompts once through Polkit otherwise.
                    engine = self.connection_manager.engine
                    binary = engine.find_binary()
                    if binary and not grant_tun_capabilities(binary, parent_window=self):
                        MessageBox.warning(
                            self, tr("dlg.tun_title"),
                            tr("dlg.tun_text").format(binary=binary)
                        )
                        return
            idx = self.server_panel.get_selected_index()
            servers = self._current_servers()
            if idx < 0 and self._selected_server_key is not None:
                # The chosen row is hidden inside a collapsed group: the radio
                # has no button, but the stored identity still points at it.
                idx = next((i for i, s in enumerate(servers)
                            if server_identity(s) == self._selected_server_key), -1)
            if 0 <= idx < len(servers):
                server = servers[idx]
                if server.is_expired:
                    MessageBox.warning(
                        self, tr("dlg.server_expired_title"),
                        tr("dlg.server_expired_text").format(name=server.name))
                    self.screen_main.set_status(tr("status.disconnected"), False)
                    return
                if self.connection_manager.is_connected or self.connection_manager.is_connecting:
                    curr = self.connection_manager.current_server
                    if curr and curr.key != server.key:
                        from utils.engines.common import needs_xray_bridge
                        selected_needs_bridge = needs_xray_bridge(server)
                        curr_needs_bridge = needs_xray_bridge(curr) if curr else False
                        if selected_needs_bridge or curr_needs_bridge:
                            curr_target = server_identity(curr)
                            curr_idx = next((i for i, s in enumerate(servers) if server_identity(s) == curr_target), -1)
                            if curr_idx >= 0:
                                self.server_panel.set_selected_index(curr_idx)
                            self._save_selected_server_key(curr_target)
                            self.screen_main.card_active.set_server({
                                "name": curr.name,
                                "server": curr.host,
                                "server_port": curr.port,
                                "flag": curr.flag_emoji,
                                "proto": curr.protocol.value,
                            })
                            MessageBox.information(
                                self,
                                tr("dlg.hotswap_unsupported_title"),
                                tr("dlg.hotswap_xhttp_text"),
                                theme=self.theme,
                            )
                            return
                self.connection_manager.set_available_servers(servers)
                log.info("Connecting to server index %d...", idx)
                self.screen_main.set_status(tr("status.connecting"), False, is_connecting=True)
                is_tun = self.settings.get("tun_mode", False)
                self.notification_manager.notify_connecting(server.name, is_tun=is_tun)

                QThreadPool.globalInstance().start(
                    _ToggleJob(self.connection_manager, server, True))
            else:
                MessageBox.warning(self, tr("dlg.error"), tr("dlg.no_server"))
        else:
            log.info("Disconnecting...")
            self.screen_main.set_status(tr("status.disconnected"), False)
            self.notification_manager.notify_disconnected()
            QThreadPool.globalInstance().start(
                _ToggleJob(self.connection_manager, None, False))

    def _build_groups(self):
        """Return group cards in stable order for the server list."""
        mode = self._filter_mode
        collapsed = self.settings.get("collapsed_groups", []) or []
        sort_mode = self.settings.get("server_sort", "default")
        groups = []

        if mode in (0, 2) and self.manual_servers:
            groups.append({
                "key": "__manual__",
                "title": tr("groups.manual"),
                "icon": "sub_bolt",
                "subtitle": "",
                "is_direct": True,
                "collapsed": "__manual__" in collapsed,
                "servers": sort_servers(self.manual_servers, sort_mode),
            })

        if mode in (0, 1):
            subs = list(self.subscription_manager.subscriptions)
            subs.sort(key=lambda s: not bool(s.get("is_pinned", False)))
            for sub in subs:
                name = sub.get("name", "")
                groups.append({
                    "key": name,
                    "title": name,
                    "icon": sub.get("icon_emoji", "sub_public"),
                    "subtitle": self._group_subtitle(sub),
                    "is_direct": False,
                    "is_pinned": bool(sub.get("is_pinned", False)),
                    "collapsed": name in collapsed,
                    "servers": sort_servers(sub.get("servers", []), sort_mode),
                })
        return groups

    @staticmethod
    def _group_subtitle(sub: dict) -> str:
        """Expiry line for a subscription group card (display-time formatting)."""
        from utils.locale import format_subscription_subtitle
        return format_subscription_subtitle(sub.get("expires_at"))

    def _current_servers(self):
        return [s for g in self._build_groups() for s in g["servers"]]

    def _group_servers(self, key: str):
        for g in self._build_groups():
            if g["key"] == key:
                return g["servers"]
        return []

    def reconnect_after_resume(self):
        log.info("System resumed or network restored, reconnecting proxy...")
        if not self.connection_manager.is_connected:
            return
        self.connection_manager.disconnect()
        self.screen_main.set_status(tr("status.disconnected"), False)
        QTimer.singleShot(1500, lambda: self.toggle_connection(True))

    def _refresh_server_list(self):
        self.manual_servers = self.server_manager.manual_servers
        groups = self._build_groups()
        servers = [s for g in groups for s in g["servers"]]
        self.connection_manager.set_available_servers(servers)
        connected_key = None
        curr = self.connection_manager.current_server
        if self.connection_manager.is_connected and curr:
            connected_key = curr.key
        self.server_panel.refresh(servers, connected_key, groups=groups)

        if servers:
            target_idx = 0
            if self._selected_server_key is not None:
                for i, s in enumerate(servers):
                    if server_identity(s) == self._selected_server_key:
                        target_idx = i
                        break
                else:
                    self._save_selected_server_key(server_identity(servers[0]))
            else:
                self._save_selected_server_key(server_identity(servers[0]))
            target_srv = servers[target_idx]
            self.server_panel.set_selected_index(target_idx)
            self.screen_main.card_active.set_server({
                "name": target_srv.name,
                "server": target_srv.host,
                "server_port": target_srv.port,
                "flag": target_srv.flag_emoji,
                "proto": target_srv.protocol.value,
            })
        else:
            self._selected_server_key = None
            self.screen_main.card_active.set_server(None)

        self.tray_manager.rebuild_menu_if_changed(
            self.manual_servers, self.subscription_manager.subscriptions)

        # Rebuilding reuses or recreates cards/rows, dropping transient busy
        # visuals: restore them for operations still running off-thread.
        if self._refreshing_key is not None:
            self._set_group_refresh_enabled(False)
            self._set_card_refreshing(self._refreshing_key, True)
        for key in self._pinging_keys:
            self._set_card_pinging(key, True)

    def _on_group_collapsed(self, key: str):
        collapsed = list(self.settings.get("collapsed_groups", []) or [])
        if key in collapsed:
            collapsed.remove(key)
        else:
            collapsed.append(key)
        self.settings["collapsed_groups"] = collapsed
        self.server_manager.save_settings()
        self._refresh_server_list()

    def _ping_all_on_startup(self):
        servers = self._current_servers()
        if not servers:
            return
        method = self.settings.get("ping_method", DEFAULT_PING_METHOD)
        try:
            timeout = float(self.settings.get("ping_timeout", DEFAULT_PING_TIMEOUT))
        except (ValueError, TypeError):
            timeout = DEFAULT_PING_TIMEOUT
        url = self.settings.get("ping_url") or None
        try:
            concurrency = int(self.settings.get("ping_concurrency", DEFAULT_PING_CONCURRENCY))
        except (ValueError, TypeError):
            concurrency = DEFAULT_PING_CONCURRENCY
        self.server_panel.ping_all(
            method, None,
            servers=servers,
            timeout=timeout, url=url,
            concurrency=concurrency)

    def _on_ping_group(self, key: str):
        if key in self._pinging_keys:
            return
        servers = self._group_servers(key)
        if not servers:
            return
        self._pinging_keys.add(key)
        self._set_card_pinging(key, True)
        method = self.settings.get("ping_method", DEFAULT_PING_METHOD)
        try:
            timeout = float(self.settings.get("ping_timeout", DEFAULT_PING_TIMEOUT))
        except (ValueError, TypeError):
            timeout = DEFAULT_PING_TIMEOUT
        url = self.settings.get("ping_url") or None
        try:
            concurrency = int(self.settings.get("ping_concurrency", DEFAULT_PING_CONCURRENCY))
        except (ValueError, TypeError):
            concurrency = DEFAULT_PING_CONCURRENCY
        self.server_panel.ping_all(
            method, None,
            servers=servers, group_key=key,
            timeout=timeout, url=url,
            concurrency=concurrency)

    @Slot(str)
    def _on_group_ping_finished(self, key: str):
        self._pinging_keys.discard(key)
        self._set_card_pinging(key, False)
        if self.settings.get("server_sort", "default") == "ping":
            self._refresh_server_list()

    def _set_group_refresh_enabled(self, enabled: bool):
        for card in self.server_panel._group_cards:
            card.btn_refresh.setEnabled(enabled)

    def _card_for_key(self, key: str):
        for card in self.server_panel._group_cards:
            if card.key == key:
                return card
        return None

    def _set_card_pinging(self, key: str, busy: bool):
        card = self._card_for_key(key)
        if card is not None:
            card.set_pinging(busy)

    def _set_card_refreshing(self, key: str, refreshing: bool):
        card = self._card_for_key(key)
        if card is not None:
            card.set_refreshing(refreshing)

    def _clear_refresh_state(self):
        key = self._refreshing_key
        self._refreshing_key = None
        self._set_group_refresh_enabled(True)
        if key:
            self._set_card_refreshing(key, False)

    def _refresh_subscription(self, key: str):
        if self._refreshing_key is not None:
            return
        sub = self.subscription_manager.get(key)
        if not sub:
            return
        self._refreshing_key = key
        self._set_group_refresh_enabled(False)
        self._set_card_refreshing(key, True)
        # SubscriptionManager.update() fetches off the GUI thread and
        # reports back via updated/updateFailed, so the UI never blocks.
        self.subscription_manager.update(sub)

    def _toggle_group_pin(self, key: str):
        sub = self.subscription_manager.get(key)
        if not sub:
            return
        new_pinned = not bool(sub.get("is_pinned", False))
        self.subscription_manager.set_pinned(key, new_pinned)
        self._refresh_server_list()

    def _delete_subscription(self, key: str):
        sub = self.subscription_manager.get(key)
        if not sub:
            return
        reply = MessageBox.question(
            self,
            tr("sub.delete_title"),
            tr("sub.delete_confirm").format(name=sub.get("name", key)),
            MessageBox.Yes | MessageBox.No,
            MessageBox.No,
            theme=self.theme,
        )
        if reply == MessageBox.Yes:
            self.subscription_manager.delete(sub.get("name", key))
            self._refresh_server_list()

    def _edit_subscription(self, key: str):
        sub = self.subscription_manager.get(key)
        if not sub:
            return
        old_url = sub.get("url", "")
        old_name = sub.get("name", "")
        dlg = EditSubscriptionDialog(sub, self.subscription_manager, self.theme, parent=self)
        if dlg.exec() == QDialog.Accepted:
            self._refresh_server_list()
            if not dlg.deleted:
                new_name = dlg.edit_name.text().strip()
                current_sub = self.subscription_manager.get(new_name or old_name)
                if current_sub and current_sub.get("url", "") != old_url:
                    self._refresh_subscription(current_sub.get("name", ""))

    def _on_connect_from_tray(self, server):
        # The tray menu and the panel list share the same server objects,
        # but group-local menu positions mean nothing to the flat panel
        # list: resolve by identity. Syncing _selected_server_key first
        # keeps the hidden-row fallback in toggle_connection() on target
        # when the row lives in a collapsed group.
        target = server_identity(server)
        for i, s in enumerate(self._current_servers()):
            if server_identity(s) == target:
                self._save_selected_server_key(target)
                self.server_panel.set_selected_index(i)
                QTimer.singleShot(100, lambda: self.toggle_connection(True))
                return

    def _on_disconnect_from_tray(self):
        self.toggle_connection(False)

    def show_log_dialog(self):
        if self.log_dialog:
            self.log_dialog.set_theme(self.theme)
            self.log_dialog.show()
            self.log_dialog.raise_()
            self.log_dialog.activateWindow()

    def add_log(self, msg):
        if self.log_dialog:
            timestamp = time.strftime("%H:%M:%S")
            self.log_dialog.add_log(f"[{timestamp}] {msg}")

    @Slot(str, str, str)
    def _on_sub_update_failed(self, sub_name, url, err_msg):
        is_manual = self._refreshing_key is not None
        self._clear_refresh_state()
        self.notification_manager.notify_sub_error(sub_name, err_msg)
        if is_manual:
            MessageBox.warning(
                self,
                tr("dlg.sub_failed_title"),
                tr("dlg.sub_failed_text").format(sub=sub_name, err=err_msg, url=url)
            )

    @Slot(bool, int)
    def _on_sub_updated(self, success, new_count):
        is_manual = self._refreshing_key is not None
        self._clear_refresh_state()
        if success:
            self._refresh_server_list()
            self.notification_manager.notify_sub_updated(new_count, is_manual=is_manual)

    def _on_server_deleted(self, server):
        target = server_identity(server)
        for i, s in enumerate(self.server_manager.manual_servers):
            if server_identity(s) == target:
                self.server_manager.delete_manual(i)
                self._refresh_server_list()
                return
        MessageBox.information(
            self, tr("dlg.info"), tr("dlg.delete_sub_info"))

    def auto_import_from_clipboard(self):
        clipboard = QApplication.clipboard()
        text = clipboard.text().strip() if clipboard else ""
        return self.import_from_text(text, is_clipboard=True)

    def import_from_text(self, raw: str, is_clipboard: bool = False) -> bool:
        if not raw:
            MessageBox.warning(
                self, tr("dlg.empty_link_title"), tr("dlg.empty_link_text"),
                theme=self.theme,
            )
            return False
        link = raw
        metadata = {}
        if isinstance(link, str) and link.startswith(("tws3://", "tws3.")):
            share_key = self.server_manager.get_share_key()
            try:
                link, metadata = twinsock.decrypt_share_payload(share_key, raw)
            except (twinsock.VaultError, ValueError) as e:
                MessageBox.warning(
                    self, "TwinSock",
                    tr("dlg.decrypt_failed").format(e=e),
                    theme=self.theme,
                )
                return False

        lock_export = metadata.get("lock_export", False)
        expires_at = metadata.get("expires_at")
        is_expired = False
        if expires_at is not None and expires_at > 0 and time.time() >= expires_at:
            is_expired = True

        links_to_import = []
        if isinstance(link, list):
            links_to_import = [str(x).strip() for x in link if str(x).strip()]
        elif isinstance(link, str):
            lines = [l.strip() for l in link.splitlines() if l.strip()]
            links_to_import = lines if len(lines) > 1 else [link.strip()]
        else:
            links_to_import = [str(link).strip()]

        imported_servers_count = 0
        imported_subs_count = 0
        last_imported_srv = None
        attempted_urls = []

        for single_link in links_to_import:
            is_http_sub = (
                (single_link.startswith("http://") or single_link.startswith("https://"))
                and urlparse(single_link).username is None
            )
            if is_http_sub:
                attempted_urls.append(single_link)
                name = urlparse(single_link).hostname or urlparse(single_link).netloc or tr("sub.default_name")
                try:
                    if self.subscription_manager.add(
                            name, single_link, lock_export=lock_export,
                            expires_at=expires_at, use_remote_title=True):
                        imported_subs_count += 1
                except Exception as e:
                    safe_url = f"{urlparse(single_link).scheme}://{urlparse(single_link).hostname or 'subscription'}"
                    log.error("Failed to add subscription %s: %s", safe_url, e)
            else:
                try:
                    srv = self.server_manager.add_from_link(
                        single_link,
                        lock_export=lock_export,
                        expires_at=expires_at
                    )
                    if srv:
                        last_imported_srv = srv
                        imported_servers_count += 1
                except Exception as e:
                    scheme = single_link.split("://", 1)[0] if "://" in single_link else "server"
                    log.error("Failed to add %s link: %s", scheme, e)

        if imported_subs_count > 0 or imported_servers_count > 0:
            if last_imported_srv:
                self._save_selected_server_key(server_identity(last_imported_srv))
            self._refresh_server_list()
            if is_clipboard:
                if imported_servers_count > 0 and imported_subs_count > 0:
                    msg = f"{trn('tray.nodes_added', imported_servers_count).format(n=imported_servers_count)} {tr('tray.sub_updated')}"
                elif imported_servers_count > 0:
                    msg = trn("tray.nodes_added", imported_servers_count).format(n=imported_servers_count)
                else:
                    msg = tr("tray.sub_updated")
                self.notification_manager.notify(
                    NotificationType.SUB_UPDATED,
                    tr("dlg.success"),
                    msg,
                )

        if imported_servers_count == 0 and imported_subs_count == 0:
            err = next((get_last_fetch_error(u) for u in attempted_urls if get_last_fetch_error(u)), None)
            if err:
                MessageBox.warning(
                    self, tr("dlg.load_failed_title"),
                    tr("dlg.load_failed_text").format(err=err),
                    theme=self.theme,
                )
            else:
                MessageBox.warning(
                    self, tr("dlg.bad_link_title"),
                    tr("dlg.bad_link_text"),
                    theme=self.theme,
                )
            return False

        if is_expired:
            MessageBox.information(
                self, tr("dlg.expired_title"),
                tr("dlg.expired_text"),
                theme=self.theme,
            )

        return True

    def show_add_dialog(self):
        d = AddServerDialog(self, self.theme)
        if d.exec() != QDialog.Accepted:
            return
        self.import_from_text(d.get_server_key(), is_clipboard=False)


    def _update_app_icon(self):
        try:
            from utils.icons import app_icon
            ic = app_icon(self.theme, icon_path=self.icon_path)
            if ic is not None and not getattr(ic, "isNull", lambda: False)():
                self.setWindowIcon(ic)
                app = QApplication.instance()
                if app:
                    app.setWindowIcon(ic)
                if hasattr(self, "tray_manager") and self.tray_manager:
                    self.tray_manager.set_icon(ic)
        except Exception as e:
            log.debug("Failed to update themed app icon: %s", e)
    def apply_theme_styles(self, refresh: bool = True):
        from ui.theme_qss import build_app_stylesheet
        app = QApplication.instance()
        tt_style = self.theme.get_tooltip_style()
        if app and tt_style:
            app.setStyleSheet(tt_style)
        self.theme.apply_tooltip_palette()
        qss = build_app_stylesheet(self.theme)
        self.container.setStyleSheet(f"{qss}\n{tt_style}" if tt_style else qss)
        self.header_bar.apply_theme(self.theme)
        self.screen_main.apply_theme(self.theme)
        self.screen_settings.apply_theme(self.theme)
        self.screen_about.apply_theme(self.theme)
        self.taskbar.apply_theme(self.theme)
        if hasattr(self, "tray_manager") and self.tray_manager:
            self.tray_manager.apply_theme(self.theme)
        self._update_app_icon()
        if hasattr(self, "bottom_fade") and self.bottom_fade:
            self.bottom_fade.theme = self.theme
            self.bottom_fade.update()
        if self.log_dialog:
            self.log_dialog.set_theme(self.theme)
        if refresh:
            self._refresh_server_list()

    def retranslate_ui(self):
        """Re-apply translated strings across UI components after a live language change."""
        if hasattr(self, "header_bar") and self.header_bar:
            self.header_bar.retranslate_ui()
        if hasattr(self, "screen_main") and self.screen_main:
            self.screen_main.retranslate_ui()
        if hasattr(self, "screen_settings") and self.screen_settings:
            self.screen_settings.retranslate_ui()
        if hasattr(self, "screen_about") and self.screen_about:
            self.screen_about.retranslate_ui()
        if hasattr(self, "taskbar") and self.taskbar:
            self.taskbar.retranslate_ui()
        if hasattr(self, "tray_manager") and self.tray_manager:
            self.tray_manager.retranslate_ui()
        self._refresh_server_list()

    def quit_app(self):
        if getattr(self, "_quitting", False):
            return
        self._quitting = True
        if hasattr(self, "_geometry_save_timer"):
            self._geometry_save_timer.stop()
        self._persist_window_geometry()
        if getattr(self, "log_dialog", None):
            self.log_dialog.hide()
        self.hide()
        self.tray_manager.hide()
        QThreadPool.globalInstance().start(_ShutdownJob(self))

    def _on_shutdown_finished(self):
        QApplication.quit()

    def closeEvent(self, event):
        self._persist_window_geometry()
        if self.settings.get("minimize_to_tray", True) and self.tray_manager.tray_available:
            event.ignore()
            self.hide()
            self.notification_manager.notify_tray_minimized()
        else:
            event.ignore()
            self.quit_app()

    def show_and_activate(self):
        """Restore from tray/taskbar and bring the window to the foreground."""
        if self.isMinimized():
            self.setWindowState(
                self.windowState() & ~Qt.WindowState.WindowMinimized | Qt.WindowState.WindowActive
            )
            self.showNormal()
        if not self.isVisible():
            self.show()
        self.raise_()
        self.activateWindow()
        if sys.platform == "win32":
            try:
                import ctypes
                hwnd = int(self.winId())
                ctypes.windll.user32.SetForegroundWindow(hwnd)
            except Exception as e:
                log.debug("SetForegroundWindow failed: %s", e)
        active_modal = QApplication.activeModalWidget()
        if active_modal:
            try:
                active_modal.raise_()
                active_modal.activateWindow()
            except Exception as e:
                log.debug("Failed to activate modal widget: %s", e)

    def _toggle_visibility(self):
        if self.isVisible():
            self.hide()
        else:
            self.show()
            self.activateWindow()

    def mousePressEvent(self, e):
        edge = get_resize_edge(e.position().toPoint(), self.width(), self.height())
        if edge and e.button() == Qt.LeftButton:
            if start_window_resize(self, edge):
                return

        if e.button() == Qt.LeftButton and e.position().y() < 60:
            if start_window_move(self):
                return
            self._dragging = True
            self._drag_pos = e.globalPosition().toPoint() - self.frameGeometry().topLeft()

    def mouseMoveEvent(self, e):
        edge = get_resize_edge(e.position().toPoint(), self.width(), self.height())
        if edge:
            self.setCursor(cursor_for_edge(edge))
        else:
            self.unsetCursor()

        if self._dragging:
            self.move(e.globalPosition().toPoint() - self._drag_pos)

    def mouseReleaseEvent(self, e):
        self._dragging = False
