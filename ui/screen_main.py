from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QSizePolicy, QSpacerItem
)
from PySide6.QtCore import Qt, Signal, QPoint

from .hero_power_button import HeroPowerButton
from .traffic_speed_widget import TrafficSpeedWidget
from .card_active_server import CardActiveServer
from .bento_telemetry_card import BentoTelemetryCard
from .server_filter_bar import ServerFilterBar
from .server_list_panel import ServerListPanel
from .m3_scroll_area import M3ScrollArea
from utils.i18n import tr


class ScreenMain(QWidget):
    """Main (Home) screen - 1:1 port of Android screenMain (activity_main.xml).

    One QScrollArea holds the hero block (padding: sides 20, top 8 + hero
    mt14, bottom 14 + first group card top margin 6 = 20) and the server
    list (side 20, bottom 96 for the floating taskbar), so scrolling
    collapses the hero just like the AppBarLayout in the app. The header
    bar lives above the scroll area (main_window layout), so scroll minimum
    is the true top: nothing hides behind the header.

    Hero vertical rhythm (layoutMainHero children):
      power button mt14, status mt14, status hint mt3 (only while
      connecting), active server card mt18, telemetry card mt10, filter bar
      mt20.
    """

    connectClicked = Signal()
    filterChanged = Signal(int)
    SPLIT_VIEW_BREAKPOINT = 720

    def __init__(self, theme, parent=None, invert_scroll: bool = False, ping_display_mode: int = 0):
        super().__init__(parent)
        self.theme = theme
        self._invert_scroll = bool(invert_scroll)
        self._ping_display_mode = int(ping_display_mode)
        self._is_split_mode = None
        self._status_state = {"text": tr("status.disconnected"), "connected": False,
                              "connecting": False, "error": False}
        self._setup_ui()
        self.set_status(tr("status.disconnected"), False)

    def _setup_ui(self):
        self._show_active_card = False
        self._show_ip_card = False
        self._show_traffic_speed = True
        self._telemetry_connected = False
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        self._root_layout = root

        self.scroll = M3ScrollArea(self, invert_scroll=self._invert_scroll)
        root.addWidget(self.scroll)

        self.content = QWidget()
        self.content.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        self.scroll.setWidget(self.content)

        self._single_layout = QVBoxLayout(self.content)
        self._single_layout.setContentsMargins(20, 8, 20, 0)
        self._single_layout.setSpacing(0)

        self._split_container = QWidget(self)
        split_layout = QHBoxLayout(self._split_container)
        split_layout.setContentsMargins(20, 8, 20, 0)
        split_layout.setSpacing(20)
        self._split_left_host = QVBoxLayout()
        self._split_left_host.setContentsMargins(0, 0, 0, 0)
        self._split_left_host.addStretch(1)
        self._split_left_host.addStretch(1)
        split_layout.addLayout(self._split_left_host, 0)

        self._split_scroll = M3ScrollArea(self._split_container, invert_scroll=self._invert_scroll)
        self._split_right_content = QWidget()
        self._split_right_content.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        self._split_scroll.setWidget(self._split_right_content)
        self._split_right_layout = QVBoxLayout(self._split_right_content)
        self._split_right_layout.setContentsMargins(0, 0, 0, 0)
        self._split_right_layout.setSpacing(0)
        split_layout.addWidget(self._split_scroll, 1)
        self._split_container.hide()
        root.addWidget(self._split_container)

        self._hero_pane = QWidget()
        hero = QVBoxLayout(self._hero_pane)
        hero.setContentsMargins(0, 0, 0, 14)  # 14 + first card top 6 = 20
        hero.setSpacing(0)
        self._hero_layout = hero

        self.hero_btn = HeroPowerButton(theme=self.theme)
        self.hero_btn.clicked.connect(self.connectClicked.emit)
        hero.addSpacing(14)
        hero.addWidget(self.hero_btn, 0, Qt.AlignCenter)

        status_box = QVBoxLayout()
        status_box.setContentsMargins(0, 0, 0, 0)
        status_box.setSpacing(3)
        self.status_label = QLabel(tr("status.disconnected"))
        self.status_label.setAlignment(Qt.AlignCenter)
        self.status_label.setTextFormat(Qt.PlainText)
        status_box.addWidget(self.status_label, 0, Qt.AlignCenter)

        self.status_hint = QLabel(tr("status.tunnel"))
        self.status_hint.setAlignment(Qt.AlignCenter)
        self.status_hint.setTextFormat(Qt.PlainText)
        self.status_hint.hide()
        status_box.addWidget(self.status_hint, 0, Qt.AlignCenter)

        status_wrapper = QWidget()
        sw_lay = QVBoxLayout(status_wrapper)
        sw_lay.setContentsMargins(0, 0, 0, 0)
        sw_lay.addLayout(status_box)
        hero.addSpacing(14)
        hero.addWidget(status_wrapper)

        self.traffic_widget = TrafficSpeedWidget(theme=self.theme, parent=self)
        self._traffic_top_spacer = QSpacerItem(1, 0, QSizePolicy.Minimum, QSizePolicy.Fixed)
        hero.addItem(self._traffic_top_spacer)
        hero.addWidget(self.traffic_widget, 0, Qt.AlignCenter)
        self.traffic_widget.hide()

        self.card_active = CardActiveServer(theme=self.theme, ping_display_mode=self._ping_display_mode)
        self._active_spacer = QSpacerItem(1, 18, QSizePolicy.Minimum, QSizePolicy.Fixed)
        hero.addItem(self._active_spacer)
        hero.addWidget(self.card_active)
        self.card_active.hide()
        self._active_spacer.changeSize(1, 0, QSizePolicy.Minimum, QSizePolicy.Fixed)

        self.card_telemetry = BentoTelemetryCard(theme=self.theme)
        self._telemetry_spacer = QSpacerItem(1, 10, QSizePolicy.Minimum, QSizePolicy.Fixed)
        hero.addItem(self._telemetry_spacer)
        hero.addWidget(self.card_telemetry)
        self.card_telemetry.hide()
        self._telemetry_spacer.changeSize(1, 0, QSizePolicy.Minimum, QSizePolicy.Fixed)

        self._list_pane = QWidget()
        list_lay = QVBoxLayout(self._list_pane)
        list_lay.setContentsMargins(0, 0, 0, 0)
        list_lay.setSpacing(0)

        self.filter_bar = ServerFilterBar(theme=self.theme)
        self.filter_bar.filterChanged.connect(self.filterChanged.emit)
        list_lay.addSpacing(6)
        list_lay.addWidget(self.filter_bar, 0, Qt.AlignCenter)
        list_lay.addSpacing(12)

        self.server_panel = ServerListPanel(self.theme, ping_display_mode=self._ping_display_mode)
        list_lay.addWidget(self.server_panel)

        bottom_pad = QWidget()
        bottom_pad.setFixedHeight(96)  # floating taskbar clearance
        list_lay.addWidget(bottom_pad)

        self._apply_responsive_layout(force=True)
        self._apply_status_style()

    def _apply_responsive_layout(self, force: bool = False):
        split = self.width() >= self.SPLIT_VIEW_BREAKPOINT
        if not force and split == self._is_split_mode:
            return
        self._is_split_mode = split
        if split:
            self._single_layout.removeWidget(self._hero_pane)
            self._single_layout.removeWidget(self._list_pane)
            self._hero_pane.setFixedWidth(340)
            self._split_left_host.insertWidget(1, self._hero_pane)
            self._split_right_layout.addWidget(self._list_pane)
            self.scroll.hide()
            self._split_container.show()
        else:
            self._split_left_host.removeWidget(self._hero_pane)
            self._split_right_layout.removeWidget(self._list_pane)
            self._hero_pane.setMinimumWidth(0)
            self._hero_pane.setMaximumWidth(16777215)
            self._single_layout.addWidget(self._hero_pane)
            self._single_layout.addWidget(self._list_pane)
            self._split_container.hide()
            self.scroll.show()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._apply_responsive_layout()

    def showEvent(self, event):
        super().showEvent(event)
        self._apply_responsive_layout()

    def set_ping_display_mode(self, mode: int):
        self._ping_display_mode = int(mode)
        self.card_active.set_ping_display_mode(mode)
        self.server_panel.set_ping_display_mode(mode)

    def set_show_flags(self, show: bool):
        """Show or hide country flags (mobile showFlags parity)."""
        self.card_active.set_show_flags(show)
        self.card_telemetry.set_show_flags(show)
        self.server_panel.set_show_flags(show)

    def set_status(self, text: str, is_connected: bool,
                   is_connecting: bool = False, is_error: bool = False):
        self._status_state = {"text": text, "connected": bool(is_connected),
                              "connecting": bool(is_connecting),
                              "error": bool(is_error)}
        if is_connecting:
            self.hero_btn.set_connecting(True)
        else:
            self.hero_btn.set_connecting(False)
            self.hero_btn.set_connected(is_connected, animated=True)

        if is_error:
            self.status_label.setText(text or tr("status.error"))
            self.status_hint.setText(tr("status.error_hint"))
            self.status_hint.show()
            self._set_traffic_visible(False)
            self._set_telemetry(False, stop=True)
        elif is_connected:
            self.status_label.setText(text or tr("status.connected"))
            self.status_hint.hide()
            self._set_traffic_visible(self._show_traffic_speed)
            self._set_telemetry(True)
        elif is_connecting:
            self.status_label.setText(text or tr("status.connecting_alt"))
            self.status_hint.setText(tr("status.tunnel"))
            self.status_hint.show()
            self._set_traffic_visible(False)
            self._set_telemetry(False)
        else:
            self.status_label.setText(tr("status.disconnected"))
            self.status_hint.hide()
            self._set_traffic_visible(False)
            self._set_telemetry(False, stop=True)

        self._apply_status_style()

    def set_show_traffic_speed(self, show: bool):
        self._show_traffic_speed = bool(show)
        self._set_traffic_visible(self._status_state.get("connected", False) and self._show_traffic_speed)

    def _set_traffic_visible(self, visible: bool):
        self.traffic_widget.setVisible(bool(visible))
        self._traffic_top_spacer.changeSize(
            1, 10 if visible else 0, QSizePolicy.Minimum, QSizePolicy.Fixed
        )
        if not visible:
            self.traffic_widget.reset()
        self._hero_layout.invalidate()

    def update_traffic_speed(self, up_bps: int, down_bps: int):
        self.traffic_widget.set_speed(up_bps, down_bps)

    def _set_telemetry(self, visible: bool, stop: bool = False):
        self._telemetry_connected = bool(visible)
        shown = bool(visible and self._show_ip_card)
        self.card_telemetry.setVisible(shown)
        self._telemetry_spacer.changeSize(1, 10 if shown else 0, QSizePolicy.Minimum, QSizePolicy.Fixed)
        self._hero_layout.invalidate()
        if not visible and stop:
            self.card_telemetry.stop_session()

    def set_cards_visibility(self, show_active: bool = False, show_ip: bool = False):
        """Apply Settings toggles for the main-screen cards visibility."""
        self._show_active_card = bool(show_active)
        self._show_ip_card = bool(show_ip)
        self.card_active.setVisible(self._show_active_card)
        self._active_spacer.changeSize(
            1, 18 if self._show_active_card else 0, QSizePolicy.Minimum, QSizePolicy.Fixed)
        telem_shown = bool(self._telemetry_connected and self._show_ip_card)
        self.card_telemetry.setVisible(telem_shown)
        self._telemetry_spacer.changeSize(
            1, 10 if telem_shown else 0, QSizePolicy.Minimum, QSizePolicy.Fixed)
        self._hero_layout.invalidate()

    def _apply_status_style(self):
        from ui.theme_qss import set_role
        state = self._status_state
        if state["error"]:
            role = "status-error"
        elif state["connected"]:
            role = "status-ok"
        else:
            role = "status-idle"
        set_role(self.status_label, role, repolish=True)
        set_role(self.status_hint, "status-hint")



    def scroll_to_list(self):
        """Jump so the first server-list row sits at the top of the view."""
        if self._is_split_mode:
            self._split_scroll.verticalScrollBar().setValue(0)
            return
        target = self._list_pane.mapTo(self.content, QPoint(0, 0)).y()
        bar = self.scroll.verticalScrollBar()
        bar.setValue(max(bar.minimum(), min(target, bar.maximum())))

    def retranslate_ui(self):
        state = self._status_state
        if state["error"]:
            self.status_hint.setText(tr("status.error_hint"))
        elif state["connecting"]:
            self.status_label.setText(tr("status.connecting_alt"))
            self.status_hint.setText(tr("status.tunnel"))
        elif state["connected"]:
            self.status_label.setText(tr("status.connected"))
        else:
            self.status_label.setText(tr("status.disconnected"))
        self.card_active.retranslate_ui()
        self.card_telemetry.retranslate_ui()
        self.filter_bar.retranslate_ui()

    def apply_theme_fast(self, theme):
        self.theme = theme
        if hasattr(self, "hero_btn") and self.hero_btn:
            self.hero_btn.apply_theme(theme)
        if hasattr(self, "traffic_widget") and self.traffic_widget:
            self.traffic_widget.apply_theme(theme)
        self._apply_status_style()

    def apply_theme(self, theme):
        self.theme = theme
        self.scroll.apply_theme(theme)
        self._split_scroll.apply_theme(theme)
        self.hero_btn.apply_theme(theme)
        self.traffic_widget.apply_theme(theme)
        self.card_active.apply_theme(theme)
        self.card_telemetry.apply_theme(theme)
        self.filter_bar.apply_theme(theme)
        self.server_panel.apply_theme(theme)
        self._apply_status_style()
