import logging

from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel,
    QFrame, QComboBox, QSpinBox, QPushButton, QLineEdit, QSizePolicy,
    QColorDialog, QAbstractItemView, QApplication,
)
from PySide6.QtCore import Qt, Signal, QPointF, QSize, Property, QPropertyAnimation, QTimer
from PySide6.QtGui import QPainter, QColor, QBrush, QPen, QPalette, QPainterPath

from .toggle_switch import AnimatedToggleSwitch
from .m3_scroll_area import M3ScrollArea
from .chevron_view import ChevronView
from .slide_container import SlideDeck
from .anim_utils import fluid_easing
from .settings_options import (
    AUTO_UPDATE_INTERVAL_OPTIONS,
    DNS_OPTIONS,
    DNS_PRESET_URLS,
    LANGUAGE_OPTIONS,
    MUX_OPTIONS,
    PING_DISPLAY_OPTIONS,
    PING_METHOD_OPTIONS,
    PING_TIMEOUT_DEFAULT,
    PING_TIMEOUT_MAX,
    PING_TIMEOUT_MIN,
    SERVER_SORT_OPTIONS,
    THEME_SPEC_OPTIONS,
    THEME_SWATCHES,
    USER_AGENT_OPTIONS,
)
from utils.engines.singbox_config import (
    MUX_DEFAULT_PROTOCOL,
    MUX_MAX_CONNECTIONS_DEFAULT,
    MUX_MAX_CONNECTIONS_LIMIT,
)
from utils.i18n import tr, trn
from utils.lan_utils import (
    DEFAULT_LAN_PORT,
    build_socks5_uri,
    generate_lan_password,
    get_primary_lan_ip,
)
from utils.platform_utils import is_windows
from utils.startup_utils import is_autostart_enabled, set_autostart
from utils import icons
from utils.window_utils import compositing_available

log = logging.getLogger(__name__)


# Persistent cache of dynamic theme quadrant colors across screen transitions
_CACHED_DYNAMIC_SWATCH_COLORS: dict[str, list[str]] = {}


class ThemeSwatchButton(QWidget):
    """Circular/squircle color swatch button for Material 3 theme palette selection."""
    clicked = Signal(str)

    def __init__(self, key: str, name: str, color_hex: str, is_dynamic: bool = False, dynamic_colors: list[str] | None = None, parent=None):
        super().__init__(parent)
        self.key = key
        self.name = name
        self.color_hex = color_hex
        self.is_dynamic = is_dynamic
        self.dynamic_colors = list(dynamic_colors) if dynamic_colors else []
        self._selected = False
        self.setFixedSize(38, 38)
        self.setCursor(Qt.PointingHandCursor)
        self.setToolTip(name)

    def set_dynamic_colors(self, colors: list[str]):
        if colors and self.dynamic_colors != colors:
            self.dynamic_colors = list(colors)
            self.update()

    def set_selected(self, selected: bool):
        if self._selected != selected:
            self._selected = selected
            self.update()

    def set_color(self, color_hex: str):
        if self.color_hex != color_hex:
            self.color_hex = color_hex
            self.update()

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.clicked.emit(self.key)
            event.accept()
        else:
            super().mousePressEvent(event)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)

        w = float(self.width())
        h = float(self.height())
        cx = w / 2.0
        cy = h / 2.0
        r = 14.0

        if self.is_dynamic:
            p.setPen(Qt.NoPen)
            if self.dynamic_colors and len(self.dynamic_colors) >= 4:
                colors = [QColor(c) for c in self.dynamic_colors[:4]]
            else:
                colors = [QColor("#CCC2DC"), QColor("#D0BCFF"), QColor("#EFB8C8"), QColor("#4A4458")]
            for i, c in enumerate(colors):
                p.setBrush(QBrush(c))
                p.drawPie(int(cx - r), int(cy - r), int(r * 2), int(r * 2), i * 90 * 16, 90 * 16)
        elif self.key == "custom":
            if self._selected:
                p.setPen(Qt.NoPen)
                p.setBrush(QBrush(QColor(self.color_hex)))
                p.drawEllipse(int(cx - r), int(cy - r), int(r * 2), int(r * 2))
                lum = QColor(self.color_hex).lightnessF()
                plus_col = QColor(0, 0, 0) if lum > 0.6 else QColor(255, 255, 255)
                pen = QPen(plus_col, 2.0, Qt.SolidLine, Qt.RoundCap)
                p.setPen(pen)
                p.drawLine(int(cx - 5), int(cy), int(cx + 5), int(cy))
                p.drawLine(int(cx), int(cy - 5), int(cx), int(cy + 5))
            else:
                p.setPen(QPen(QColor(147, 143, 153, 120), 1.5))
                p.setBrush(QBrush(QColor(255, 255, 255, 18)))
                p.drawEllipse(int(cx - r), int(cy - r), int(r * 2), int(r * 2))
                pen = QPen(QColor("#E6E0E9"), 2.0, Qt.SolidLine, Qt.RoundCap)
                p.setPen(pen)
                p.drawLine(int(cx - 5), int(cy), int(cx + 5), int(cy))
                p.drawLine(int(cx), int(cy - 5), int(cx), int(cy + 5))
        else:
            p.setPen(Qt.NoPen)
            p.setBrush(QBrush(QColor(self.color_hex)))
            p.drawEllipse(int(cx - r), int(cy - r), int(r * 2), int(r * 2))

        if self._selected:
            ring_pen = QPen(QColor(255, 255, 255), 2.5)
            p.setPen(ring_pen)
            p.setBrush(Qt.NoBrush)
            p.drawEllipse(int(cx - (r + 3.0)), int(cy - (r + 3.0)), int((r + 3.0) * 2), int((r + 3.0) * 2))


def _style_beta_badge(lbl: QLabel, theme) -> None:
    """Style a compact M3 tonal pill badge (e.g. 'beta') next to a title."""
    bg = getattr(theme, "secondary_container", "#3F4759") if theme else "#3F4759"
    fg = getattr(theme, "on_secondary_container", "#DBE2F9") if theme else "#DBE2F9"
    lbl.setFixedHeight(19)
    lbl.setStyleSheet(f"""
        QLabel {{
            background-color: {bg};
            color: {fg};
            font-size: 10.5px;
            font-weight: 600;
            border-radius: 7px;
            padding: 1px 7px;
            border: none;
        }}
    """)


class HubRow(QFrame):
    """Clickable menu row inside the Settings hub styled as an M3 Expressive segmented item."""
    clicked = Signal()

    def __init__(self, icon_name: str, title: str, subtitle: str, theme, parent=None,
                 position: str = "single", role: str = "primary"):
        super().__init__(parent)
        self.icon_name = icon_name
        self.title_text = title
        self.subtitle_text = subtitle
        self.theme = theme
        self.position = position
        self.role = role
        self.setCursor(Qt.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Minimum)
        self._setup_ui()
        self.apply_theme(theme)

    def _setup_ui(self):
        self.setMinimumHeight(64)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(14, 10, 14, 10)
        lay.setSpacing(14)

        self.icon_box = QLabel()
        self.icon_box.setFixedSize(40, 40)
        self.icon_box.setAlignment(Qt.AlignCenter)
        self.icon_box.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        lay.addWidget(self.icon_box)

        text_lay = QVBoxLayout()
        text_lay.setSpacing(2)
        text_lay.setAlignment(Qt.AlignVCenter)

        title_row = QHBoxLayout()
        title_row.setContentsMargins(0, 0, 0, 0)
        title_row.setSpacing(6)

        self.lbl_title = QLabel(self.title_text)
        self.lbl_title.setStyleSheet("font-size: 13.5px; font-weight: bold; background: transparent;")
        self.lbl_title.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        title_row.addWidget(self.lbl_title)

        self.title_badge_lbl = QLabel()
        self.title_badge_lbl.setAlignment(Qt.AlignCenter)
        self.title_badge_lbl.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.title_badge_lbl.hide()
        title_row.addWidget(self.title_badge_lbl, 0, Qt.AlignVCenter)
        title_row.addStretch(1)

        text_lay.addLayout(title_row)

        self.lbl_sub = QLabel(self.subtitle_text)
        self.lbl_sub.setStyleSheet("font-size: 11.5px; background: transparent;")
        self.lbl_sub.setWordWrap(True)
        self.lbl_sub.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        text_lay.addWidget(self.lbl_sub)

        lay.addLayout(text_lay, 1)

        right_lay = QHBoxLayout()
        right_lay.setContentsMargins(0, 0, 0, 0)
        right_lay.setSpacing(8)
        right_lay.setAlignment(Qt.AlignVCenter)

        self.badge_lbl = QLabel()
        self.badge_lbl.setAlignment(Qt.AlignCenter)
        self.badge_lbl.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.badge_lbl.hide()
        right_lay.addWidget(self.badge_lbl, 0, Qt.AlignVCenter)

        self.chevron = ChevronView(size=18, parent=self)
        self.chevron.set_angle(-90)
        self.chevron.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        right_lay.addWidget(self.chevron, 0, Qt.AlignVCenter)

        self.lbl_arrow = self.chevron

        lay.addLayout(right_lay, 0)

    def set_subtitle(self, text: str):
        self.subtitle_text = text
        self.lbl_sub.setText(text)

    def set_title_badge(self, text: str):
        if not text:
            self.title_badge_lbl.hide()
            return
        self.title_badge_lbl.setText(text)
        _style_beta_badge(self.title_badge_lbl, self.theme)
        self.title_badge_lbl.show()

    def set_badge(self, text: str, bg_color: str = "", text_color: str = ""):
        if not text:
            self.badge_lbl.hide()
            return
        self.badge_lbl.setText(text)
        accent = getattr(self.theme, "primary", "#D0BCFF")
        bg = bg_color or "rgba(255, 255, 255, 0.08)"
        fg = text_color or accent
        self.badge_lbl.setFixedHeight(18)
        self.badge_lbl.setStyleSheet(f"""
            QLabel {{
                background-color: {bg};
                color: {fg};
                font-size: 10px;
                font-weight: 700;
                border-radius: 6px;
                padding: 1px 7px;
                border: 1px solid rgba(255, 255, 255, 0.10);
            }}
        """)
        self.badge_lbl.show()

    def hide_badge(self):
        self.badge_lbl.hide()

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.clicked.emit()
            event.accept()
        else:
            super().mousePressEvent(event)

    def apply_theme(self, theme):
        self.theme = theme
        surface_high = getattr(theme, "surface_container_high", "#241F32")
        text_c = getattr(theme, "on_surface", "#E6E0E9")
        muted_c = getattr(theme, "outline", "#938F99")

        # Corner radii for M3 Expressive segmented shapes:
        # 20px outer corners, 4px inner joints
        if self.position == "top":
            corner_css = "border-top-left-radius: 20px; border-top-right-radius: 20px; border-bottom-left-radius: 4px; border-bottom-right-radius: 4px;"
        elif self.position == "bottom":
            corner_css = "border-top-left-radius: 4px; border-top-right-radius: 4px; border-bottom-left-radius: 20px; border-bottom-right-radius: 20px;"
        elif self.position == "middle":
            corner_css = "border-radius: 4px;"
        else:
            corner_css = "border-radius: 20px;"

        if self.role == "tertiary":
            icon_bg = getattr(theme, "tertiary_container", "#492532")
            icon_fg = getattr(theme, "on_tertiary_container", "#FFD8E4")
        elif self.role == "secondary":
            icon_bg = getattr(theme, "secondary_container", "#332D41")
            icon_fg = getattr(theme, "on_secondary_container", "#E8DEF8")
        elif self.role == "warning":
            icon_bg = getattr(theme, "warning_container", "#5F4100")
            icon_fg = getattr(theme, "on_warning_container", getattr(theme, "warning", "#F1C047"))
        else:  # "primary"
            icon_bg = getattr(theme, "primary_container", "#381E72")
            icon_fg = getattr(theme, "on_primary_container", "#EADDFF")

        self.setStyleSheet(f"""
            HubRow {{
                background-color: {surface_high};
                {corner_css}
                border: none;
            }}
            HubRow:hover {{
                background-color: rgba(255, 255, 255, 0.08);
                {corner_css}
            }}
        """)
        self.icon_box.setStyleSheet(f"""
            QLabel {{
                background-color: {icon_bg};
                border-radius: 12px;
                border: none;
            }}
        """)
        pix = icons.pixmap(self.icon_name, icon_fg, 20)
        if pix:
            self.icon_box.setPixmap(pix)
        if self.title_badge_lbl.text():
            _style_beta_badge(self.title_badge_lbl, theme)

        self.lbl_title.setStyleSheet(f"color: {text_c}; font-size: 13.5px; font-weight: bold; background: transparent;")
        self.lbl_sub.setStyleSheet(f"color: {muted_c}; font-size: 11.5px; background: transparent;")
        self.chevron.set_color(muted_c)


class OptionCard(QFrame):
    """Segmented option card with radio circle indicator matching Android buildPingOptionGroup."""
    clicked = Signal(int)

    def __init__(self, index: int, title: str, subtitle: str, theme, parent=None):
        super().__init__(parent)
        self.index = index
        self.title_text = title
        self.subtitle_text = subtitle
        self.theme = theme
        self._selected = False
        self.setCursor(Qt.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Minimum)
        self._setup_ui()
        self.apply_theme(theme)

    def _setup_ui(self):
        self.setMinimumHeight(54)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(14, 10, 14, 10)
        lay.setSpacing(12)

        self.radio_indicator = QWidget()
        self.radio_indicator.setFixedSize(20, 20)
        self.radio_indicator.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.radio_indicator.paintEvent = self._paint_radio
        lay.addWidget(self.radio_indicator)

        text_box = QVBoxLayout()
        text_box.setSpacing(2)
        text_box.setAlignment(Qt.AlignVCenter)

        self.title_lbl = QLabel(self.title_text)
        self.title_lbl.setStyleSheet("font-size: 13.5px; font-weight: bold; background: transparent;")
        self.title_lbl.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        text_box.addWidget(self.title_lbl)

        if self.subtitle_text:
            self.sub_lbl = QLabel(self.subtitle_text)
            self.sub_lbl.setStyleSheet("font-size: 11px; background: transparent;")
            self.sub_lbl.setWordWrap(True)
            self.sub_lbl.setAttribute(Qt.WA_TransparentForMouseEvents, True)
            text_box.addWidget(self.sub_lbl)
        else:
            self.sub_lbl = None

        lay.addLayout(text_box, 1)

    def _paint_radio(self, event):
        p = QPainter(self.radio_indicator)
        p.setRenderHint(QPainter.Antialiasing)
        cx, cy = 10.0, 10.0
        accent = QColor(getattr(self.theme, "primary", "#D0BCFF"))
        muted = QColor(getattr(self.theme, "outline", "#938F99"))
        if self._selected:
            p.setPen(QPen(accent, 2.0))
            p.setBrush(Qt.NoBrush)
            p.drawEllipse(QPointF(cx, cy), 8.0, 8.0)
            p.setPen(Qt.NoPen)
            p.setBrush(QBrush(accent))
            p.drawEllipse(QPointF(cx, cy), 4.5, 4.5)
        else:
            p.setPen(QPen(QColor(muted.red(), muted.green(), muted.blue(), 140), 1.8))
            p.setBrush(Qt.NoBrush)
            p.drawEllipse(QPointF(cx, cy), 8.0, 8.0)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.clicked.emit(self.index)
            event.accept()
        else:
            super().mousePressEvent(event)

    def set_selected(self, selected: bool):
        self._selected = bool(selected)
        self.apply_theme(self.theme)

    def apply_theme(self, theme):
        self.theme = theme
        accent = getattr(theme, "primary", "#D0BCFF")
        text_c = getattr(theme, "on_surface", "#E6E0E9")
        muted_c = getattr(theme, "outline", "#938F99")
        surface_c = getattr(theme, "surface_container_high", "#241F32")

        if self._selected:
            q_accent = QColor(accent)
            bg_rgba = f"rgba({q_accent.red()}, {q_accent.green()}, {q_accent.blue()}, 0.12)"
            self.setStyleSheet(f"""
                OptionCard {{
                    background-color: {bg_rgba};
                    border: 2px solid {accent};
                    border-radius: 14px;
                }}
            """)
            self.title_lbl.setStyleSheet(f"color: {accent}; font-size: 13.5px; font-weight: bold; background: transparent;")
        else:
            self.setStyleSheet(f"""
                OptionCard {{
                    background-color: {surface_c};
                    border: 1px solid rgba(147, 143, 153, 0.22);
                    border-radius: 14px;
                }}
                OptionCard:hover {{
                    border: 1px solid rgba(147, 143, 153, 0.4);
                }}
            """)
            self.title_lbl.setStyleSheet(f"color: {text_c}; font-size: 13.5px; font-weight: bold; background: transparent;")

        if self.sub_lbl:
            self.sub_lbl.setStyleSheet(f"color: {muted_c}; font-size: 11px; background: transparent;")
        self.radio_indicator.update()


class OptionCardGroup(QWidget):
    """Container managing single selection among OptionCards."""
    selectionChanged = Signal(int)

    def __init__(self, options: list[tuple[str, str]], initial_index: int = 0, theme=None, parent=None):
        super().__init__(parent)
        self.theme = theme
        self._cards = []
        self._current_index = initial_index

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)

        for idx, (title, sub) in enumerate(options):
            card = OptionCard(idx, title, sub, theme=self.theme, parent=self)
            card.clicked.connect(self._on_card_clicked)
            card.set_selected(idx == initial_index)
            lay.addWidget(card)
            self._cards.append(card)

    def _on_card_clicked(self, idx: int):
        if self._current_index != idx:
            self.set_selected_index(idx)
            self.selectionChanged.emit(idx)

    def set_selected_index(self, idx: int):
        self._current_index = idx
        for i, card in enumerate(self._cards):
            card.set_selected(i == idx)

    def current_index(self) -> int:
        return self._current_index

    def apply_theme(self, theme):
        self.theme = theme
        for card in self._cards:
            card.apply_theme(theme)


class _SettingsComboBox(QComboBox):
    """QComboBox whose popup window is frameless with an animated M3 vector chevron."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._chevron_angle = 0.0
        self._chevron_color = QColor("#938F99")
        self._anim = QPropertyAnimation(self, b"chevron_angle", self)
        self._anim.setDuration(200)
        self._anim.setEasingCurve(fluid_easing())
        self._anim.finished.connect(self._on_anim_finished)

    def get_chevron_angle(self) -> float:
        return self._chevron_angle

    def set_chevron_angle(self, val: float):
        self._chevron_angle = float(val)
        self.update()

    chevron_angle = Property(float, get_chevron_angle, set_chevron_angle)

    def set_chevron_color(self, color):
        self._chevron_color = QColor(color)
        self.update()

    def _on_anim_finished(self):
        if self._chevron_angle >= 359.0:
            self._chevron_angle = 0.0
            self.update()

    def showPopup(self):
        self._anim.stop()
        start = self._chevron_angle if self._chevron_angle < 180.0 else 0.0
        self._anim.setStartValue(start)
        self._anim.setEndValue(180.0)
        self._anim.start()

        view = self.view()
        popup_win = view.window()
        popup_win.setObjectName("comboPopupContainer")
        popup_win.setAttribute(Qt.WA_TranslucentBackground, True)
        popup_win.setWindowFlags(Qt.Popup | Qt.FramelessWindowHint | Qt.NoDropShadowWindowHint)
        popup_win.setStyleSheet("#comboPopupContainer { background: transparent; border: none; }")
        pal = popup_win.palette()
        pal.setColor(QPalette.Window, Qt.transparent)
        pal.setColor(QPalette.Base, Qt.transparent)
        popup_win.setPalette(pal)
        if isinstance(popup_win, QFrame):
            popup_win.setFrameShape(QFrame.NoFrame)
            popup_win.setLineWidth(0)
        if popup_win.layout():
            popup_win.layout().setContentsMargins(0, 0, 0, 0)
            popup_win.layout().setSpacing(0)
        super().showPopup()

    def hidePopup(self):
        super().hidePopup()
        self._anim.stop()
        start = self._chevron_angle
        target = 360.0 if start >= 170.0 else 0.0
        self._anim.setStartValue(start)
        self._anim.setEndValue(target)
        self._anim.start()

    def paintEvent(self, event):
        super().paintEvent(event)
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        cx = self.width() - 18.0
        cy = self.height() / 2.0

        p.save()
        p.translate(cx, cy)
        p.rotate(self._chevron_angle)
        path = QPainterPath(QPointF(-4.5, -2.5))
        path.lineTo(0.0, 2.5)
        path.lineTo(4.5, -2.5)

        pen = QPen(self._chevron_color, 2.0, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
        p.setPen(pen)
        p.setBrush(Qt.NoBrush)
        p.drawPath(path)
        p.restore()


class SettingsScreen(QWidget):
    """Full-page Material 3 Settings view matching Android MainSettingsDelegate.kt."""

    themeChanged = Signal(str)
    settingChanged = Signal(str, object)
    showLogsRequested = Signal()

    def __init__(self, settings_dict: dict, theme, parent=None):
        super().__init__(parent)
        self.settings = settings_dict
        self.theme = theme
        self._swatches = []
        self._active_section = None
        # Sub-screen sections are built lazily on first open (P2 memory):
        # the hub shows ~5 rows, while all five sections together hold
        # hundreds of widgets. Builders fill these in; until then they stay
        # None and apply_theme() skips them.
        self._built_sections = set()
        self._reset_section_refs()
        self._setup_ui()
        self.apply_theme(theme)

    def _reset_section_refs(self):
        self._swatches = []
        self._built_sections = set()
        self.theme_spec_combo = None
        self.sw_amoled = None
        self.sw_invert_scroll = None
        self.sw_show_server_card = None
        self.sw_show_ip_card = None
        self.sw_show_traffic_speed = None
        self.sw_show_flags = None
        self.engine_combo = None
        self.sw_tun = None
        self.sw_hy2_insecure = None
        self.sw_bypass_lan = None
        self.sw_bypass_torrents = None
        self.sw_tls_fragment = None
        self.sw_mux = None
        self.mux_settings = None
        self.mux_protocol_combo = None
        self.mux_max_conn_spin = None
        self.dns_combo = None
        self.edit_custom_dns = None
        self.ua_combo = None
        self.group_ping_methods = None
        self.group_ping_display = None
        self.stepper_box = None
        self.lbl_timeout_val = None
        self.edit_ping_url = None
        self.sw_autostart = None
        self.sw_run_as_admin = None
        self.sw_tray = None
        self._syncing_notif_switches = False
        self.sw_notif_master = None
        self.sw_notif_connecting = None
        self.sw_notif_connected = None
        self.sw_notif_disconnected = None
        self.sw_notif_connection_error = None
        self.sw_notif_sub_updated = None
        self.sw_notif_sub_error = None
        self.sw_notif_tray_minimized = None
        self.notif_types_box = None
        self.sw_auto_update_subs = None
        self.sw_update_subs_on_startup = None
        self.sw_ping_on_startup = None
        self.container_update_interval = None
        self.auto_update_interval_combo = None
        self.sub_stepper_box = None
        self.btn_sub_timeout_minus = None
        self.btn_sub_timeout_plus = None
        self.sw_fake_hwid = None
        self.sort_combo = None
        self.lang_combo = None
        self.lbl_lang_hint = None
        self.port_spin = None
        self.btn_logs = None
        self.sw_lan_enabled = None
        self.lan_details_box = None
        self.lbl_lan_addr = None
        self.btn_lan_copy = None
        self.btn_lan_qr = None
        self.lan_port_spin = None
        self.lbl_lan_port_warn = None
        self.sw_lan_auth = None
        self.lan_auth_box = None
        self.edit_lan_user = None
        self.edit_lan_pass = None
        self.btn_lan_toggle_pass = None
        self.btn_lan_gen = None

    def retranslate_ui(self):
        """Rebuild settings UI with newly selected language while preserving active section."""
        active_section = self._active_section
        built_sections = list(self._built_sections)
        root_layout = self.layout()
        if root_layout is not None:
            for attr in ("header_widget", "scroll_area"):
                w = getattr(self, attr, None)
                if w is not None:
                    root_layout.removeWidget(w)
                    w.hide()
                    w.deleteLater()
        self._active_section = None
        self._reset_section_refs()
        self._setup_ui()
        for sec in built_sections:
            if sec != active_section:
                self._ensure_section(sec)
        if active_section:
            title_key = f"set.hub_{active_section}"
            self.open_section(active_section, tr(title_key), animated=False)
        self.apply_theme(self.theme)

    def _setup_ui(self):
        root_layout = self.layout()
        if root_layout is None:
            root_layout = QVBoxLayout(self)
            root_layout.setContentsMargins(0, 0, 0, 0)
            root_layout.setSpacing(0)

        self.header_widget = QWidget(self)
        header_lay = QHBoxLayout(self.header_widget)
        header_lay.setContentsMargins(18, 14, 18, 6)
        header_lay.setSpacing(10)

        self.btn_back = QPushButton(self.header_widget)
        self.btn_back.setFixedSize(36, 36)
        self.btn_back.setCursor(Qt.PointingHandCursor)
        self.btn_back.clicked.connect(lambda: self.show_hub(True))
        self.btn_back.hide()
        header_lay.addWidget(self.btn_back)

        self.title_label = QLabel(tr("nav.settings"), self.header_widget)
        self.title_label.setStyleSheet("font-size: 20px; font-weight: bold; background: transparent;")
        header_lay.addWidget(self.title_label)

        self.section_badge_lbl = QLabel("beta", self.header_widget)
        self.section_badge_lbl.setAlignment(Qt.AlignCenter)
        self.section_badge_lbl.hide()
        header_lay.addWidget(self.section_badge_lbl, 0, Qt.AlignVCenter)

        header_lay.addStretch()

        root_layout.addWidget(self.header_widget)

        self.scroll_area = M3ScrollArea(self, invert_scroll=self.settings.get("invert_scroll", False))

        content = QWidget()
        content.setObjectName("settingsContent")
        content.setStyleSheet("#settingsContent { background: transparent; }")
        content.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Maximum)
        self.content_layout = QVBoxLayout(content)
        self.content_layout.setContentsMargins(16, 6, 16, 110)
        self.content_layout.setSpacing(12)

        self.card_hub = QFrame()
        self.card_hub.setObjectName("hubContainer")
        self.card_hub.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Maximum)
        hub_layout = QVBoxLayout(self.card_hub)
        hub_layout.setContentsMargins(0, 0, 0, 0)
        hub_layout.setSpacing(14)

        # 1. Semantic Group: Network (Connection, Ping, Subs)
        self.lbl_group_network = QLabel(tr("set.group_network"))
        hub_layout.addWidget(self.lbl_group_network)

        self.group_network = QFrame(self.card_hub)
        self.group_network.setStyleSheet("background: transparent; border: none;")
        net_layout = QVBoxLayout(self.group_network)
        net_layout.setContentsMargins(0, 0, 0, 0)
        net_layout.setSpacing(3)

        self.hub_row_connection = HubRow(
            "hub_connection", tr("set.hub_connection"),
            tr("set.hub_connection_sub"),
            self.theme, self.group_network,
            position="top", role="primary"
        )
        self.hub_row_connection.clicked.connect(lambda: self.open_section("connection", tr("set.hub_connection")))
        net_layout.addWidget(self.hub_row_connection)

        self.hub_row_routing = HubRow(
            "hub_routing", tr("set.hub_routing"),
            tr("set.hub_routing_sub"),
            self.theme, self.group_network,
            position="middle", role="primary"
        )
        self.hub_row_routing.set_title_badge("beta")
        self.hub_row_routing.clicked.connect(lambda: self.open_section("routing", tr("set.hub_routing")))
        net_layout.addWidget(self.hub_row_routing)

        self.hub_row_tunnel = HubRow(
            "hub_tunnel", tr("set.hub_tunnel"),
            tr("set.hub_tunnel_sub"),
            self.theme, self.group_network,
            position="middle", role="primary"
        )
        self.hub_row_tunnel.clicked.connect(lambda: self.open_section("tunnel", tr("set.hub_tunnel")))
        net_layout.addWidget(self.hub_row_tunnel)

        self.hub_row_lan = HubRow(
            "sub_hub", tr("set.hub_lan"),
            tr("lan.status_off"),
            self.theme, self.group_network,
            position="middle", role="primary"
        )
        self.hub_row_lan.clicked.connect(lambda: self.open_section("lan", tr("set.hub_lan")))
        net_layout.addWidget(self.hub_row_lan)

        self.hub_row_ping = HubRow(
            "hub_ping", tr("set.hub_ping"),
            tr("set.hub_ping_sub"),
            self.theme, self.group_network,
            position="middle", role="primary"
        )
        self.hub_row_ping.clicked.connect(lambda: self.open_section("ping", tr("set.hub_ping")))
        net_layout.addWidget(self.hub_row_ping)

        self.hub_row_subs = HubRow(
            "hub_subs", tr("set.hub_subs"),
            tr("set.hub_subs_sub"),
            self.theme, self.group_network,
            position="bottom", role="primary"
        )
        self.hub_row_subs.clicked.connect(lambda: self.open_section("subs", tr("set.hub_subs")))
        net_layout.addWidget(self.hub_row_subs)

        hub_layout.addWidget(self.group_network)

        # 2. Semantic Group: Application (Appearance, System)
        self.lbl_group_app = QLabel(tr("set.group_app"))
        hub_layout.addWidget(self.lbl_group_app)

        self.group_app = QFrame(self.card_hub)
        self.group_app.setStyleSheet("background: transparent; border: none;")
        app_layout = QVBoxLayout(self.group_app)
        app_layout.setContentsMargins(0, 0, 0, 0)
        app_layout.setSpacing(3)

        self.hub_row_appearance = HubRow(
            "hub_appearance", tr("set.hub_appearance"),
            tr("set.hub_appearance_sub"),
            self.theme, self.group_app,
            position="top", role="tertiary"
        )
        self.hub_row_appearance.clicked.connect(lambda: self.open_section("appearance", tr("set.hub_appearance")))
        app_layout.addWidget(self.hub_row_appearance)

        self.hub_row_notifications = HubRow(
            "hub_notifications", tr("set.hub_notifications"),
            tr("set.hub_notifications_sub"),
            self.theme, self.group_app,
            position="middle", role="primary"
        )
        self.hub_row_notifications.clicked.connect(lambda: self.open_section("notifications", tr("set.hub_notifications")))
        app_layout.addWidget(self.hub_row_notifications)

        self.hub_row_system = HubRow(
            "tab_settings", tr("set.hub_system"),
            tr("set.hub_system_sub"),
            self.theme, self.group_app,
            position="bottom", role="secondary"
        )
        self.hub_row_system.clicked.connect(lambda: self.open_section("system", tr("set.hub_system")))
        app_layout.addWidget(self.hub_row_system)

        hub_layout.addWidget(self.group_app)
        hub_layout.addStretch(1)

        self._update_hub_live_values()

        self.card_appearance = self._create_card(tr("set.hub_appearance"))
        self.card_notifications = self._create_card(tr("set.hub_notifications"))
        self.card_connection = self._create_card(tr("set.hub_connection"))
        self.card_routing = self._create_card(tr("set.hub_routing"))
        self.card_tunnel = self._create_card(tr("set.hub_tunnel"))
        self.card_lan = self._create_card(tr("set.hub_lan"))
        self.card_ping = self._create_card(tr("set.hub_ping"))
        self.card_subs = self._create_card(tr("set.hub_subs"))
        self.card_system = self._create_card(tr("set.hub_system"))

        self.deck = SlideDeck(content)
        self.deck.setObjectName("settingsDeck")
        self.deck.setStyleSheet("#settingsDeck { background: transparent; border: none; }")
        self.content_layout.addWidget(self.deck)
        self.content_layout.addStretch(1)

        for card in [
            self.card_hub, self.card_appearance, self.card_notifications,
            self.card_connection, self.card_routing, self.card_tunnel,
            self.card_lan, self.card_ping, self.card_subs, self.card_system,
        ]:
            self.deck.add_card(card)

        self.scroll_area.setWidget(content)
        root_layout.addWidget(self.scroll_area)

        self.show_hub(animated=False)

    def _ensure_section(self, section_name: str):
        """Build a sub-screen section on first open and theme it."""
        if section_name in self._built_sections:
            return
        builder = getattr(self, f"_build_{section_name}", None)
        if builder is None:
            return
        builder()
        self._built_sections.add(section_name)
        self.apply_theme(self.theme)

    def _get_dynamic_swatch_colors(self, spec: str | None = None) -> list[str]:
        current_spec = spec or self.settings.get("theme_spec", "2021")
        if current_spec in _CACHED_DYNAMIC_SWATCH_COLORS:
            return list(_CACHED_DYNAMIC_SWATCH_COLORS[current_spec])
        try:
            from utils.theme import M3Theme
            dyn = M3Theme("dynamic", spec=current_spec)
            cols = dyn.get_swatch_quadrant_colors()
            if cols and len(cols) >= 4:
                _CACHED_DYNAMIC_SWATCH_COLORS[current_spec] = list(cols)
                return cols
        except (ImportError, AttributeError, ValueError, RuntimeError, OSError) as e:
            log.warning("Failed to obtain dynamic swatch colors, falling back to default palette: %s", e)
        return ["#CCC2DC", "#D0BCFF", "#EFB8C8", "#4A4458"]

    def _get_default_scale(self) -> str:
        raw = self.settings.get("scale", "auto")
        if isinstance(raw, bool):
            return "auto"
        try:
            factor = float(raw)
        except (TypeError, ValueError):
            return "auto"
        for value in ("0.75", "0.8", "0.9", "1.0", "1.25", "1.5", "1.75", "2.0"):
            if abs(float(value) - factor) < 1e-9:
                return value
        return "auto"

    def _on_scale_changed(self, idx: int):
        val = self.scale_combo.itemData(idx)
        if val is not None:
            self._emit_setting("scale", val)

    def _build_appearance(self):
        app_layout = QVBoxLayout(self.card_appearance)
        app_layout.setContentsMargins(16, 16, 16, 16)
        app_layout.setSpacing(14)

        swatch_layout = QHBoxLayout()
        swatch_layout.setSpacing(10)

        current_theme = self.settings.get("theme_preset", "dynamic")
        dyn_colors = self._get_dynamic_swatch_colors()
        for idx, (key, label_key, color, is_dyn) in enumerate(THEME_SWATCHES):
            if key == "custom":
                color = self._custom_color_hex(color)
            btn = ThemeSwatchButton(
                key, tr(label_key), color,
                is_dynamic=is_dyn,
                dynamic_colors=dyn_colors if is_dyn else None
            )
            btn.set_selected(key == current_theme)
            btn.clicked.connect(self._on_swatch_clicked)
            swatch_layout.addWidget(btn)
            self._swatches.append(btn)
            if idx == 0:
                div = QFrame()
                div.setFrameShape(QFrame.VLine)
                div.setFixedWidth(2)
                div.setFixedHeight(22)
                div.setStyleSheet("background-color: rgba(147, 143, 153, 0.3); border: none;")
                swatch_layout.addWidget(div)

        swatch_layout.addStretch()
        app_layout.addLayout(swatch_layout)

        self.theme_spec_combo = self._add_combo_row(
            app_layout,
            tr("set.theme_spec"),
            [(val, tr(label_key)) for val, label_key in THEME_SPEC_OPTIONS],
            self.settings.get("theme_spec", "2021"),
        )
        self.theme_spec_combo.currentIndexChanged.connect(self._on_theme_spec_changed)

        self.sw_amoled = self._add_toggle_row(
            app_layout,
            tr("set.amoled"),
            tr("set.amoled_sub"),
            self.settings.get("theme_preset") == "amoled"
        )
        self.sw_amoled.toggled.connect(self._on_amoled_toggled)

        self.sw_invert_scroll = self._add_toggle_row(
            app_layout,
            tr("set.invert"),
            tr("set.invert_sub"),
            self.settings.get("invert_scroll", False)
        )
        self.sw_invert_scroll.toggled.connect(self._on_invert_scroll_toggled)

        self.sw_show_traffic_speed = self._add_toggle_row(
            app_layout,
            tr("set.traffic_speed"),
            tr("set.traffic_speed_sub"),
            self.settings.get("show_traffic_speed", True),
        )
        self.sw_show_traffic_speed.toggled.connect(lambda s: self._emit_setting("show_traffic_speed", s))

        self.sw_show_server_card = self._add_toggle_row(
            app_layout,
            tr("set.card_server"),
            tr("set.card_server_sub"),
            self.settings.get("show_active_server_card", False),
            visible=False,
        )
        self.sw_show_server_card.toggled.connect(lambda s: self._emit_setting("show_active_server_card", s))

        self.sw_show_ip_card = self._add_toggle_row(
            app_layout,
            tr("set.card_ip"),
            tr("set.card_ip_sub"),
            self.settings.get("show_ip_card", False),
            visible=False,
        )
        self.sw_show_ip_card.toggled.connect(lambda s: self._emit_setting("show_ip_card", s))

        self.sw_show_flags = self._add_toggle_row(
            app_layout,
            tr("set.flags"),
            tr("set.flags_sub"),
            self.settings.get("show_flags", False),
            visible=False,
        )
        self.sw_show_flags.toggled.connect(lambda s: self._emit_setting("show_flags", s))

        self.sort_combo = self._add_combo_row(
            app_layout,
            tr("set.server_sort_label"),
            [(val, tr(label_key)) for val, label_key in SERVER_SORT_OPTIONS],
            self.settings.get("server_sort", "default"),
        )
        self.sort_combo.currentIndexChanged.connect(self._on_server_sort_changed)

        self.scale_combo = self._add_combo_row(
            app_layout,
            tr("set.scale_label"),
            [
                ("auto", tr("set.scale_auto")),
                ("0.75", tr("set.scale_75p")),
                ("0.8", tr("set.scale_80p")),
                ("0.9", tr("set.scale_90p")),
                ("1.0", tr("set.scale_100p")),
                ("1.25", tr("set.scale_125p")),
                ("1.5", tr("set.scale_150p")),
                ("1.75", tr("set.scale_175p")),
                ("2.0", tr("set.scale_200p")),
            ],
            self._get_default_scale()
        )
        self.scale_combo.currentIndexChanged.connect(self._on_scale_changed)

        self.lang_combo = self._add_combo_row(
            app_layout,
            tr("set.language_label"),
            LANGUAGE_OPTIONS,
            self.settings.get("language", "ru")
        )
        self.lang_combo.currentIndexChanged.connect(self._on_language_changed)

        self.lbl_lang_hint = QLabel(tr("set.restart_hint"))
        self.lbl_lang_hint.setStyleSheet("font-size: 11px; color: #938F99; background: transparent;")
        self.lbl_lang_hint.setWordWrap(True)
        app_layout.addWidget(self.lbl_lang_hint)
        app_layout.addStretch(1)

    def _build_connection(self):
        conn_layout = QVBoxLayout(self.card_connection)
        conn_layout.setContentsMargins(16, 16, 16, 16)
        conn_layout.setSpacing(14)

        # Engine is fixed to auto
        self.settings["engine"] = "auto"
        self.engine_combo = None

        port_row = QHBoxLayout()
        port_row.setSpacing(12)
        port_lbl_box = QVBoxLayout()
        port_lbl_box.setSpacing(2)
        port_title = QLabel(tr("set.port_title"))
        port_title.setStyleSheet("font-size: 13.5px; font-weight: bold; background: transparent;")
        port_desc = QLabel(tr("set.port_sub"))
        port_desc.setStyleSheet("font-size: 11px; color: #938F99; background: transparent;")
        port_desc.setWordWrap(True)
        port_lbl_box.addWidget(port_title)
        port_lbl_box.addWidget(port_desc)
        port_row.addLayout(port_lbl_box, 1)

        self.port_spin = QSpinBox()
        self.port_spin.setRange(1024, 65535)
        self.port_spin.setValue(int(self.settings.get("local_port", 1080)))
        self.port_spin.setFixedWidth(90)
        self.port_spin.setFixedHeight(38)
        self.port_spin.valueChanged.connect(lambda v: (self._emit_setting("local_port", v), self._refresh_lan_preview()))
        port_row.addWidget(self.port_spin)
        conn_layout.addLayout(port_row)

        current_provider = self.settings.get("dns_provider", "system")

        self.dns_combo = self._add_combo_row(
            conn_layout,
            tr("set.dns_label"),
            [(val, tr(label_key)) for val, label_key in DNS_OPTIONS],
            current_provider
        )
        self.dns_combo.currentIndexChanged.connect(self._on_dns_changed)

        self.edit_custom_dns = QLineEdit()
        self.edit_custom_dns.setPlaceholderText(tr("set.dns_custom_ph"))
        self._apply_placeholder_color(self.edit_custom_dns)
        self.edit_custom_dns.setFixedHeight(42)
        self.edit_custom_dns.setText(self.settings.get("custom_dns_manual", "") or (self.settings.get("custom_dns", "") if current_provider == "custom" else ""))
        self.edit_custom_dns.textChanged.connect(self._on_custom_dns_changed)
        self.edit_custom_dns.setVisible(current_provider == "custom")
        conn_layout.addWidget(self.edit_custom_dns)
        conn_layout.addStretch(1)

    def _build_routing(self):
        from ui.screen_routing import RoutingScreenView
        self.card_routing.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Maximum)
        routing_layout = QVBoxLayout(self.card_routing)
        routing_layout.setContentsMargins(16, 16, 16, 16)
        routing_layout.setSpacing(14)
        self.routing_view = RoutingScreenView(self.settings, theme=self.theme, parent=self.card_routing)
        self.routing_view.rulesChanged.connect(lambda r: self._emit_setting("routing_rules", r))
        self.routing_view.contentResized.connect(
            lambda: self.deck.update_active_card_height(animated=False)
        )
        routing_layout.addWidget(self.routing_view)

    def _build_tunnel(self):
        tunnel_layout = QVBoxLayout(self.card_tunnel)
        tunnel_layout.setContentsMargins(16, 16, 16, 16)
        tunnel_layout.setSpacing(14)

        self.sw_bypass_lan = self._add_toggle_row(
            tunnel_layout,
            tr("set.bypass_lan"),
            tr("set.bypass_lan_sub"),
            bool(self.settings.get("bypass_lan", True))
        )
        self.sw_bypass_lan.toggled.connect(
            lambda s: self._emit_setting("bypass_lan", bool(s)))

        self.sw_bypass_torrents = self._add_toggle_row(
            tunnel_layout,
            tr("set.bypass_torrents"),
            tr("set.bypass_torrents_sub"),
            bool(self.settings.get("bypass_torrents", False))
        )
        self.sw_bypass_torrents.toggled.connect(
            lambda s: self._emit_setting("bypass_torrents", bool(s)))

        self.sw_tls_fragment = self._add_toggle_row(
            tunnel_layout,
            tr("set.fragmentation"),
            tr("set.fragmentation_sub"),
            bool(self.settings.get("tls_fragment", False))
        )
        self.sw_tls_fragment.toggled.connect(
            lambda s: self._emit_setting("tls_fragment", bool(s)))

        self.sw_mux = self._add_toggle_row(
            tunnel_layout,
            tr("set.mux"),
            tr("set.mux_sub"),
            bool(self.settings.get("mux_enabled", False))
        )
        self.sw_mux.toggled.connect(self._on_mux_toggled)

        self.mux_settings = QWidget()
        self.mux_settings.setStyleSheet("background: transparent; border: none;")
        mux_layout = QVBoxLayout(self.mux_settings)
        mux_layout.setContentsMargins(0, 0, 0, 0)
        mux_layout.setSpacing(14)

        self.mux_protocol_combo = self._add_combo_row(
            mux_layout,
            tr("set.mux_protocol"),
            [(val, tr(label_key)) for val, label_key in MUX_OPTIONS],
            self.settings.get("mux_protocol", MUX_DEFAULT_PROTOCOL)
        )
        self.mux_protocol_combo.currentIndexChanged.connect(
            self._on_mux_protocol_changed)

        mux_max_row = QHBoxLayout()
        mux_max_row.setSpacing(12)
        mux_max_labels = QVBoxLayout()
        mux_max_labels.setSpacing(2)
        mux_max_title = QLabel(tr("set.mux_max_conn"))
        mux_max_title.setStyleSheet(
            "font-size: 13.5px; font-weight: bold; background: transparent;")
        mux_max_sub = QLabel(tr("set.mux_max_conn_sub"))
        mux_max_sub.setStyleSheet(
            "font-size: 11px; color: #938F99; background: transparent;")
        mux_max_sub.setWordWrap(True)
        mux_max_labels.addWidget(mux_max_title)
        mux_max_labels.addWidget(mux_max_sub)
        mux_max_row.addLayout(mux_max_labels, 1)

        self.mux_max_conn_spin = QSpinBox()
        self.mux_max_conn_spin.setRange(1, MUX_MAX_CONNECTIONS_LIMIT)
        self.mux_max_conn_spin.setValue(self._mux_max_connections())
        self.mux_max_conn_spin.setFixedWidth(90)
        self.mux_max_conn_spin.setFixedHeight(38)
        self.mux_max_conn_spin.valueChanged.connect(
            lambda v: self._emit_setting("mux_max_connections", int(v)))
        mux_max_row.addWidget(self.mux_max_conn_spin)
        mux_layout.addLayout(mux_max_row)

        self.mux_settings.setVisible(
            bool(self.settings.get("mux_enabled", False)))
        tunnel_layout.addWidget(self.mux_settings)
        tunnel_layout.addStretch(1)

    def _mux_max_connections(self) -> int:
        try:
            value = int(self.settings.get(
                "mux_max_connections", MUX_MAX_CONNECTIONS_DEFAULT))
        except (TypeError, ValueError):
            value = MUX_MAX_CONNECTIONS_DEFAULT
        return max(1, min(MUX_MAX_CONNECTIONS_LIMIT, value))

    def _on_mux_toggled(self, enabled: bool):
        self.mux_settings.setVisible(bool(enabled))
        self._emit_setting("mux_enabled", bool(enabled))

    def _on_mux_protocol_changed(self, idx: int):
        val = self.mux_protocol_combo.itemData(idx)
        if val:
            self._emit_setting("mux_protocol", val)

    def _build_lan(self):
        lan_layout = QVBoxLayout(self.card_lan)
        lan_layout.setContentsMargins(16, 16, 16, 16)
        lan_layout.setSpacing(14)

        self.sw_lan_enabled = self._add_toggle_row(
            lan_layout,
            tr("lan.enable_title"),
            tr("lan.enable_sub"),
            bool(self.settings.get("lan_enabled", False)),
        )
        self.sw_lan_enabled.toggled.connect(self._on_lan_toggled)

        self.lan_details_box = QWidget()
        self.lan_details_box.setObjectName("lanDetailsBox")
        self.lan_details_box.setStyleSheet("#lanDetailsBox { background: transparent; border: none; }")
        details_lay = QVBoxLayout(self.lan_details_box)
        details_lay.setContentsMargins(0, 0, 0, 0)
        details_lay.setSpacing(14)

        addr_card = QFrame()
        addr_card.setObjectName("lanAddrBox")
        addr_lay = QVBoxLayout(addr_card)
        addr_lay.setContentsMargins(14, 12, 14, 12)
        addr_lay.setSpacing(10)

        addr_text_col = QVBoxLayout()
        addr_text_col.setSpacing(4)
        addr_caption = QLabel(tr("lan.addr_label"))
        addr_caption.setStyleSheet("font-size: 11px; color: #938F99; background: transparent; border: none;")
        self.lbl_lan_addr = QLabel()
        self.lbl_lan_addr.setMinimumHeight(26)
        self.lbl_lan_addr.setStyleSheet(
            "font-size: 16px; font-weight: bold; padding: 2px 0px; background: transparent; border: none;"
        )
        self.lbl_lan_addr.setTextInteractionFlags(Qt.TextSelectableByMouse)
        addr_text_col.addWidget(addr_caption)
        addr_text_col.addWidget(self.lbl_lan_addr)
        addr_lay.addLayout(addr_text_col)

        addr_btn_row = QHBoxLayout()
        addr_btn_row.setSpacing(8)

        self.btn_lan_copy = QPushButton(tr("lan.copy_addr"))
        self.btn_lan_copy.setCursor(Qt.PointingHandCursor)
        self.btn_lan_copy.setFixedHeight(36)
        self.btn_lan_copy.clicked.connect(self._copy_lan_address)
        addr_btn_row.addWidget(self.btn_lan_copy, 1)

        self.btn_lan_qr = QPushButton(tr("lan.show_qr"))
        self.btn_lan_qr.setCursor(Qt.PointingHandCursor)
        self.btn_lan_qr.setFixedHeight(36)
        self.btn_lan_qr.clicked.connect(self._show_lan_qr)
        addr_btn_row.addWidget(self.btn_lan_qr, 1)

        addr_lay.addLayout(addr_btn_row)
        details_lay.addWidget(addr_card)

        port_row = QHBoxLayout()
        port_row.setSpacing(12)
        port_lbl_box = QVBoxLayout()
        port_lbl_box.setSpacing(2)
        port_title = QLabel(tr("lan.port_title"))
        port_title.setStyleSheet("font-size: 13.5px; font-weight: bold; background: transparent;")
        port_desc = QLabel(tr("lan.port_sub"))
        port_desc.setStyleSheet("font-size: 11px; color: #938F99; background: transparent;")
        port_desc.setWordWrap(True)
        port_lbl_box.addWidget(port_title)
        port_lbl_box.addWidget(port_desc)
        port_row.addLayout(port_lbl_box, 1)

        self.lan_port_spin = QSpinBox()
        self.lan_port_spin.setRange(1024, 65535)
        self.lan_port_spin.setValue(int(self.settings.get("lan_port", DEFAULT_LAN_PORT)))
        self.lan_port_spin.setFixedWidth(90)
        self.lan_port_spin.setFixedHeight(38)
        self.lan_port_spin.valueChanged.connect(self._on_lan_port_changed)
        port_row.addWidget(self.lan_port_spin)
        details_lay.addLayout(port_row)

        self.lbl_lan_port_warn = QLabel(tr("lan.port_conflict"))
        self.lbl_lan_port_warn.setStyleSheet("font-size: 11px; color: #F2B8B5; background: transparent;")
        self.lbl_lan_port_warn.setWordWrap(True)
        details_lay.addWidget(self.lbl_lan_port_warn)

        self.sw_lan_auth = self._add_toggle_row(
            details_lay,
            tr("lan.auth_title"),
            tr("lan.auth_sub"),
            bool(self.settings.get("lan_auth_enabled", False)),
        )
        self.sw_lan_auth.toggled.connect(self._on_lan_auth_toggled)

        self.lan_auth_box = QWidget()
        self.lan_auth_box.setObjectName("lanAuthBox")
        self.lan_auth_box.setStyleSheet("#lanAuthBox { background: transparent; border: none; }")
        auth_lay = QVBoxLayout(self.lan_auth_box)
        auth_lay.setContentsMargins(0, 0, 0, 0)
        auth_lay.setSpacing(10)

        self.edit_lan_user = QLineEdit()
        self.edit_lan_user.setPlaceholderText(tr("lan.user_ph"))
        self._apply_placeholder_color(self.edit_lan_user)
        self.edit_lan_user.setFixedHeight(40)
        self.edit_lan_user.setText(str(self.settings.get("lan_username", "") or ""))
        self.edit_lan_user.textChanged.connect(lambda txt: self._emit_setting("lan_username", txt.strip()))
        auth_lay.addWidget(self.edit_lan_user)

        pass_row = QHBoxLayout()
        pass_row.setSpacing(8)
        self.edit_lan_pass = QLineEdit()
        self.edit_lan_pass.setPlaceholderText(tr("lan.pass_ph"))
        self._apply_placeholder_color(self.edit_lan_pass)
        self.edit_lan_pass.setFixedHeight(40)
        self.edit_lan_pass.setEchoMode(QLineEdit.Password)
        self.edit_lan_pass.setText(str(self.settings.get("lan_password", "") or ""))
        self.edit_lan_pass.textChanged.connect(lambda txt: self._emit_setting("lan_password", txt))
        pass_row.addWidget(self.edit_lan_pass, 1)

        self.btn_lan_toggle_pass = QPushButton(tr("lan.show_pass"))
        self.btn_lan_toggle_pass.setCursor(Qt.PointingHandCursor)
        self.btn_lan_toggle_pass.setFixedHeight(38)
        self.btn_lan_toggle_pass.clicked.connect(self._toggle_lan_pass_visibility)
        pass_row.addWidget(self.btn_lan_toggle_pass)

        self.btn_lan_gen = QPushButton(tr("lan.generate"))
        self.btn_lan_gen.setCursor(Qt.PointingHandCursor)
        self.btn_lan_gen.setFixedHeight(38)
        self.btn_lan_gen.clicked.connect(self._generate_lan_creds)
        pass_row.addWidget(self.btn_lan_gen)
        auth_lay.addLayout(pass_row)

        self.lan_auth_box.setVisible(bool(self.settings.get("lan_auth_enabled", False)))
        details_lay.addWidget(self.lan_auth_box)

        hint_lbl = QLabel(tr("lan.hint"))
        hint_lbl.setStyleSheet("font-size: 11px; color: #938F99; background: transparent;")
        hint_lbl.setWordWrap(True)
        details_lay.addWidget(hint_lbl)

        self.lan_details_box.setVisible(bool(self.settings.get("lan_enabled", False)))
        lan_layout.addWidget(self.lan_details_box)
        self._refresh_lan_preview()

    def _refresh_lan_preview(self):
        if self.lbl_lan_addr is None:
            return
        ip = get_primary_lan_ip()
        port = int(self.settings.get("lan_port", DEFAULT_LAN_PORT))
        local_port = int(self.settings.get("local_port", 1080))
        if ip:
            self.lbl_lan_addr.setText(f"{ip}:{port}")
        else:
            self.lbl_lan_addr.setText(f"0.0.0.0:{port}")
        if self.btn_lan_qr is not None:
            self.btn_lan_qr.setEnabled(ip is not None)
        if self.lbl_lan_port_warn is not None:
            self.lbl_lan_port_warn.setVisible(port == local_port)

    def _on_lan_toggled(self, enabled: bool):
        self.lan_details_box.setVisible(bool(enabled))
        self._emit_setting("lan_enabled", bool(enabled))
        self._refresh_lan_preview()
        if hasattr(self, "deck") and self.deck is not None:
            self.deck.update_active_card_height(animated=True)

    def _on_lan_port_changed(self, value: int):
        self._emit_setting("lan_port", int(value))
        self._refresh_lan_preview()
        if hasattr(self, "deck") and self.deck is not None:
            self.deck.update_active_card_height(animated=True)

    def _on_lan_auth_toggled(self, enabled: bool):
        if enabled:
            if not self.edit_lan_user.text().strip():
                self.edit_lan_user.setText("socksicle")
            if not self.edit_lan_pass.text():
                self.edit_lan_pass.setText(generate_lan_password())
        self.lan_auth_box.setVisible(bool(enabled))
        self._emit_setting("lan_auth_enabled", bool(enabled))
        if hasattr(self, "deck") and self.deck is not None:
            self.deck.update_active_card_height(animated=True)

    def _toggle_lan_pass_visibility(self):
        if self.edit_lan_pass is None:
            return
        is_hidden = self.edit_lan_pass.echoMode() == QLineEdit.Password
        self.edit_lan_pass.setEchoMode(QLineEdit.Normal if is_hidden else QLineEdit.Password)
        self.btn_lan_toggle_pass.setText(tr("lan.hide_pass") if is_hidden else tr("lan.show_pass"))

    def _generate_lan_creds(self):
        if self.edit_lan_user is not None and not self.edit_lan_user.text().strip():
            self.edit_lan_user.setText("socksicle")
        if self.edit_lan_pass is not None:
            self.edit_lan_pass.setText(generate_lan_password())

    def _copy_lan_address(self):
        ip = get_primary_lan_ip() or "0.0.0.0"
        port = int(self.settings.get("lan_port", DEFAULT_LAN_PORT))
        cb = QApplication.clipboard()
        if cb is not None:
            cb.setText(f"{ip}:{port}")
        if self.btn_lan_copy is not None:
            self.btn_lan_copy.setText(tr("lan.copied"))
            QTimer.singleShot(1500, lambda: self.btn_lan_copy and self.btn_lan_copy.setText(tr("lan.copy_addr")))

    def _show_lan_qr(self):
        ip = get_primary_lan_ip()
        if not ip:
            return
        port = int(self.settings.get("lan_port", DEFAULT_LAN_PORT))
        auth_on = bool(self.settings.get("lan_auth_enabled", False))
        user = str(self.settings.get("lan_username", "") or "") if auth_on else ""
        pwd = str(self.settings.get("lan_password", "") or "") if auth_on else ""
        uri = build_socks5_uri(ip, port, username=user, password=pwd)
        from ui.qr_overlay_dialog import show_lan_qr_dialog
        show_lan_qr_dialog(uri, f"{ip}:{port}", self.theme, self, auth_enabled=auth_on and bool(user and pwd))

    def _build_subs(self):
        subs_layout = QVBoxLayout(self.card_subs)
        subs_layout.setContentsMargins(16, 16, 16, 16)
        subs_layout.setSpacing(14)

        self.sw_auto_update_subs = self._add_toggle_row(
            subs_layout,
            tr("set.autoupdate"),
            tr("set.autoupdate_sub"),
            self.settings.get("auto_update_subs", True)
        )
        self.sw_auto_update_subs.toggled.connect(self._on_auto_update_subs_toggled)

        self.container_update_interval = QWidget()
        self.container_update_interval.setObjectName("containerUpdateInterval")
        self.container_update_interval.setStyleSheet("#containerUpdateInterval { background: transparent; border: none; }")
        interval_layout = QVBoxLayout(self.container_update_interval)
        interval_layout.setContentsMargins(0, 0, 0, 2)
        interval_layout.setSpacing(6)

        cur_interval = self.settings.get("auto_update_interval", 2.0)
        try:
            cur_interval = float(cur_interval)
        except (ValueError, TypeError):
            cur_interval = 2.0

        self.auto_update_interval_combo = self._add_combo_row(
            interval_layout,
            tr("set.autoupdate_interval"),
            [(val, tr(label_key)) for val, label_key in AUTO_UPDATE_INTERVAL_OPTIONS],
            cur_interval
        )
        self.auto_update_interval_combo.currentIndexChanged.connect(self._on_auto_update_interval_changed)
        subs_layout.addWidget(self.container_update_interval)
        self.container_update_interval.setVisible(bool(self.settings.get("auto_update_subs", True)))

        self.sw_update_subs_on_startup = self._add_toggle_row(
            subs_layout,
            tr("set.update_on_startup"),
            tr("set.update_on_startup_sub"),
            bool(self.settings.get("update_subs_on_startup", True))
        )
        self.sw_update_subs_on_startup.toggled.connect(
            lambda s: self._emit_setting("update_subs_on_startup", bool(s)))

        self.sw_ping_on_startup = self._add_toggle_row(
            subs_layout,
            tr("set.ping_on_startup"),
            tr("set.ping_on_startup_sub"),
            bool(self.settings.get("ping_on_startup", False))
        )
        self.sw_ping_on_startup.toggled.connect(
            lambda s: self._emit_setting("ping_on_startup", bool(s)))

        lbl_sub_to = QLabel(tr("set.sub_timeout_label"))
        lbl_sub_to.setObjectName("subSectionLabel")
        subs_layout.addWidget(lbl_sub_to)

        self.sub_stepper_box = QFrame()
        self.sub_stepper_box.setObjectName("stepperBox")
        self.sub_stepper_box.setFixedHeight(44)
        sub_sb_lay = QHBoxLayout(self.sub_stepper_box)
        sub_sb_lay.setContentsMargins(14, 0, 8, 0)
        sub_sb_lay.setSpacing(6)

        self.lbl_sub_timeout_val = QLabel(tr("set.timeout_sec").format(
            n=int(self.settings.get("sub_request_timeout", 10))))
        self.lbl_sub_timeout_val.setStyleSheet("font-size: 13.5px; font-weight: bold; background: transparent; border: none;")
        sub_sb_lay.addWidget(self.lbl_sub_timeout_val, 1)

        self.btn_sub_timeout_minus = QPushButton()
        self.btn_sub_timeout_minus.setFixedSize(34, 34)
        self.btn_sub_timeout_minus.setIconSize(QSize(18, 18))
        self.btn_sub_timeout_minus.setCursor(Qt.PointingHandCursor)
        self.btn_sub_timeout_minus.clicked.connect(self._decrease_sub_timeout)
        sub_sb_lay.addWidget(self.btn_sub_timeout_minus)

        self.btn_sub_timeout_plus = QPushButton()
        self.btn_sub_timeout_plus.setFixedSize(34, 34)
        self.btn_sub_timeout_plus.setIconSize(QSize(18, 18))
        self.btn_sub_timeout_plus.setCursor(Qt.PointingHandCursor)
        self.btn_sub_timeout_plus.clicked.connect(self._increase_sub_timeout)
        sub_sb_lay.addWidget(self.btn_sub_timeout_plus)
        self._update_stepper_icons()

        subs_layout.addWidget(self.sub_stepper_box)

        self.sw_fake_hwid = self._add_toggle_row(
            subs_layout,
            tr("set.send_hwid"),
            tr("set.send_hwid_sub"),
            bool(self.settings.get("fake_hwid", False))
        )
        self.sw_fake_hwid.toggled.connect(lambda s: self._emit_setting("fake_hwid", s))

        self.ua_combo = self._add_combo_row(
            subs_layout,
            tr("set.ua_label"),
            USER_AGENT_OPTIONS,
            self.settings.get("user_agent_key", "socksicle")
        )
        self.ua_combo.currentIndexChanged.connect(self._on_ua_changed)
        subs_layout.addStretch(1)

    def _on_auto_update_subs_toggled(self, enabled: bool):
        if self.container_update_interval is not None:
            self.container_update_interval.setVisible(bool(enabled))
        self._emit_setting("auto_update_subs", bool(enabled))

    def _on_auto_update_interval_changed(self, idx: int):
        val = self.auto_update_interval_combo.itemData(idx)
        if val is not None:
            self._emit_setting("auto_update_interval", float(val))

    def _build_ping(self):
        ping_layout = QVBoxLayout(self.card_ping)
        ping_layout.setContentsMargins(16, 16, 16, 16)
        ping_layout.setSpacing(14)

        pm_header_row = QHBoxLayout()
        lbl_pm = QLabel(tr("set.ping_method_label"))
        lbl_pm.setObjectName("subSectionLabel")
        pm_header_row.addWidget(lbl_pm, 1)

        btn_thp_help = QPushButton("?")
        btn_thp_help.setFixedSize(22, 22)
        btn_thp_help.setCursor(Qt.PointingHandCursor)
        btn_thp_help.setToolTip(tr("ping.thp_help_title"))
        btn_thp_help.setStyleSheet(f"""
            QPushButton {{
                background: rgba(255, 255, 255, 0.08);
                color: {self.theme.primary};
                border-radius: 11px;
                font-weight: bold;
                font-size: 12px;
                border: 1px solid rgba(255, 255, 255, 0.12);
            }}
            QPushButton:hover {{
                background: rgba(255, 255, 255, 0.16);
            }}
        """)
        btn_thp_help.clicked.connect(self._show_thp_help)
        pm_header_row.addWidget(btn_thp_help)
        ping_layout.addLayout(pm_header_row)

        pm_list = [(tr(title_key), tr(sub_key)) for _, title_key, sub_key in PING_METHOD_OPTIONS]
        pm_keys = [key for key, _, _ in PING_METHOD_OPTIONS]
        cur_pm = self.settings.get("ping_method", "thp")
        init_pm_idx = pm_keys.index(cur_pm) if cur_pm in pm_keys else 0

        self.group_ping_methods = OptionCardGroup(pm_list, init_pm_idx, theme=self.theme, parent=self.card_ping)
        self.group_ping_methods.selectionChanged.connect(
            lambda idx: self._emit_setting("ping_method", pm_keys[idx])
        )
        ping_layout.addWidget(self.group_ping_methods)

        lbl_pd = QLabel(tr("set.ping_display_label"))
        lbl_pd.setObjectName("subSectionLabel")
        ping_layout.addWidget(lbl_pd)

        pd_list = [(tr(title_key), tr(sub_key)) for title_key, sub_key in PING_DISPLAY_OPTIONS]
        init_pd_idx = int(self.settings.get("ping_display", 0)) % len(PING_DISPLAY_OPTIONS)
        self.group_ping_display = OptionCardGroup(pd_list, init_pd_idx, theme=self.theme, parent=self.card_ping)
        self.group_ping_display.selectionChanged.connect(
            lambda idx: self._emit_setting("ping_display", idx)
        )
        ping_layout.addWidget(self.group_ping_display)

        lbl_to = QLabel(tr("set.ping_timeout_label"))
        lbl_to.setObjectName("subSectionLabel")
        ping_layout.addWidget(lbl_to)

        self.stepper_box = QFrame()
        self.stepper_box.setObjectName("stepperBox")
        self.stepper_box.setFixedHeight(44)
        sb_lay = QHBoxLayout(self.stepper_box)
        sb_lay.setContentsMargins(14, 4, 10, 4)
        sb_lay.setSpacing(6)

        self.lbl_timeout_val = QLabel(tr("set.timeout_sec").format(
            n=int(self.settings.get('ping_timeout', PING_TIMEOUT_DEFAULT))))
        self.lbl_timeout_val.setStyleSheet("font-size: 13.5px; font-weight: bold; background: transparent; border: none;")
        sb_lay.addWidget(self.lbl_timeout_val, 1)

        self.btn_timeout_minus = QPushButton()
        self.btn_timeout_minus.setFixedSize(34, 34)
        self.btn_timeout_minus.setIconSize(QSize(18, 18))
        self.btn_timeout_minus.setCursor(Qt.PointingHandCursor)
        self.btn_timeout_minus.clicked.connect(self._decrease_timeout)
        sb_lay.addWidget(self.btn_timeout_minus)

        self.btn_timeout_plus = QPushButton()
        self.btn_timeout_plus.setFixedSize(34, 34)
        self.btn_timeout_plus.setIconSize(QSize(18, 18))
        self.btn_timeout_plus.setCursor(Qt.PointingHandCursor)
        self.btn_timeout_plus.clicked.connect(self._increase_timeout)
        sb_lay.addWidget(self.btn_timeout_plus)
        self._update_stepper_icons()

        ping_layout.addWidget(self.stepper_box)

        lbl_url = QLabel(tr("set.ping_url_label"))
        lbl_url.setObjectName("subSectionLabel")
        ping_layout.addWidget(lbl_url)

        self.edit_ping_url = QLineEdit()
        self.edit_ping_url.setFixedHeight(42)
        self.edit_ping_url.setPlaceholderText("https://connectivitycheck.gstatic.com/generate_204")
        self._apply_placeholder_color(self.edit_ping_url)
        self.edit_ping_url.setText(self.settings.get("ping_url", "https://connectivitycheck.gstatic.com/generate_204"))
        self.edit_ping_url.textChanged.connect(lambda u: self._emit_setting("ping_url", u.strip()))
        ping_layout.addWidget(self.edit_ping_url)
        ping_layout.addStretch(1)

    def _build_notifications(self):
        notif_layout = QVBoxLayout(self.card_notifications)
        notif_layout.setContentsMargins(16, 16, 16, 16)
        notif_layout.setSpacing(14)

        self.sw_notif_master = self._add_toggle_row(
            notif_layout,
            tr("set.notify_master"),
            tr("set.notify_master_sub"),
            self.settings.get("notifications_enabled", True)
        )
        self.sw_notif_master.toggled.connect(self._on_notif_master_toggled)

        self.notif_types_box = QWidget()
        self.notif_types_box.setStyleSheet("background: transparent; border: none;")
        types_layout = QVBoxLayout(self.notif_types_box)
        types_layout.setContentsMargins(0, 0, 0, 0)
        types_layout.setSpacing(14)

        self.sw_notif_connecting = self._add_toggle_row(
            types_layout,
            tr("set.notify_connecting"),
            tr("set.notify_connecting_sub"),
            self.settings.get("notify_connecting", True)
        )
        self.sw_notif_connecting.toggled.connect(
            lambda s: self._on_notif_child_toggled("notify_connecting", s)
        )

        self.sw_notif_connected = self._add_toggle_row(
            types_layout,
            tr("set.notify_connected"),
            tr("set.notify_connected_sub"),
            self.settings.get("notify_connected", True)
        )
        self.sw_notif_connected.toggled.connect(
            lambda s: self._on_notif_child_toggled("notify_connected", s)
        )

        self.sw_notif_disconnected = self._add_toggle_row(
            types_layout,
            tr("set.notify_disconnected"),
            tr("set.notify_disconnected_sub"),
            self.settings.get("notify_disconnected", True)
        )
        self.sw_notif_disconnected.toggled.connect(
            lambda s: self._on_notif_child_toggled("notify_disconnected", s)
        )

        self.sw_notif_connection_error = self._add_toggle_row(
            types_layout,
            tr("set.notify_connection_error"),
            tr("set.notify_connection_error_sub"),
            self.settings.get("notify_connection_error", True)
        )
        self.sw_notif_connection_error.toggled.connect(
            lambda s: self._on_notif_child_toggled("notify_connection_error", s)
        )

        self.sw_notif_sub_updated = self._add_toggle_row(
            types_layout,
            tr("set.notify_sub_updated"),
            tr("set.notify_sub_updated_sub"),
            self.settings.get("notify_sub_updated", True)
        )
        self.sw_notif_sub_updated.toggled.connect(
            lambda s: self._on_notif_child_toggled("notify_sub_updated", s)
        )

        self.sw_notif_sub_error = self._add_toggle_row(
            types_layout,
            tr("set.notify_sub_error"),
            tr("set.notify_sub_error_sub"),
            self.settings.get("notify_sub_error", True)
        )
        self.sw_notif_sub_error.toggled.connect(
            lambda s: self._on_notif_child_toggled("notify_sub_error", s)
        )

        self.sw_notif_tray_minimized = self._add_toggle_row(
            types_layout,
            tr("set.notify_tray_minimized"),
            tr("set.notify_tray_minimized_sub"),
            self.settings.get("notify_tray_minimized", True)
        )
        self.sw_notif_tray_minimized.toggled.connect(
            lambda s: self._on_notif_child_toggled("notify_tray_minimized", s)
        )

        notif_layout.addWidget(self.notif_types_box)
        notif_layout.addStretch(1)

    def _on_notif_child_toggled(self, key: str, checked: bool):
        if self._syncing_notif_switches:
            return
        child_switches = {
            "notify_connecting": self.sw_notif_connecting,
            "notify_connected": self.sw_notif_connected,
            "notify_disconnected": self.sw_notif_disconnected,
            "notify_connection_error": self.sw_notif_connection_error,
            "notify_sub_updated": self.sw_notif_sub_updated,
            "notify_sub_error": self.sw_notif_sub_error,
            "notify_tray_minimized": self.sw_notif_tray_minimized,
        }
        sw = child_switches.get(key)
        if sw is not None and sw.isChecked() != checked:
            sw.setChecked(checked)
        self._emit_setting(key, checked)

        if checked:
            if self.sw_notif_master is not None and not self.sw_notif_master.isChecked():
                self._syncing_notif_switches = True
                try:
                    self.sw_notif_master.setChecked(True)
                    self._emit_setting("notifications_enabled", True)
                finally:
                    self._syncing_notif_switches = False
        else:
            if not any(s.isChecked() for s in child_switches.values() if s is not None):
                if self.sw_notif_master is not None and self.sw_notif_master.isChecked():
                    self._syncing_notif_switches = True
                    try:
                        self.sw_notif_master.setChecked(False)
                        self._emit_setting("notifications_enabled", False)
                    finally:
                        self._syncing_notif_switches = False

    def _on_notif_master_toggled(self, checked: bool):
        if self._syncing_notif_switches:
            return
        if self.sw_notif_master is not None and self.sw_notif_master.isChecked() != checked:
            self.sw_notif_master.setChecked(checked)
        self._emit_setting("notifications_enabled", checked)
        child_pairs = [
            ("notify_connecting", self.sw_notif_connecting),
            ("notify_connected", self.sw_notif_connected),
            ("notify_disconnected", self.sw_notif_disconnected),
            ("notify_connection_error", self.sw_notif_connection_error),
            ("notify_sub_updated", self.sw_notif_sub_updated),
            ("notify_sub_error", self.sw_notif_sub_error),
            ("notify_tray_minimized", self.sw_notif_tray_minimized),
        ]
        self._syncing_notif_switches = True
        try:
            if not checked:
                for key, sw in child_pairs:
                    if sw is not None and sw.isChecked():
                        sw.setChecked(False)
                        self._emit_setting(key, False)
            else:
                if not any(sw.isChecked() for _, sw in child_pairs if sw is not None):
                    for key, sw in child_pairs:
                        if sw is not None and not sw.isChecked():
                            sw.setChecked(True)
                            self._emit_setting(key, True)
        finally:
            self._syncing_notif_switches = False

    def _build_system(self):
        sys_layout = QVBoxLayout(self.card_system)
        sys_layout.setContentsMargins(16, 16, 16, 16)
        sys_layout.setSpacing(14)

        self.sw_autostart = self._add_toggle_row(
            sys_layout,
            tr("set.autostart"),
            tr("set.autostart_sub"),
            is_autostart_enabled()
        )
        self.sw_autostart.toggled.connect(self._on_autostart_toggled)

        if is_windows():
            self.sw_run_as_admin = self._add_toggle_row(
                sys_layout,
                tr("set.run_as_admin"),
                tr("set.run_as_admin_sub"),
                bool(self.settings.get("run_as_admin", False))
            )
            self.sw_run_as_admin.toggled.connect(
                lambda s: self._emit_setting("run_as_admin", bool(s)))

        self.sw_tray = self._add_toggle_row(
            sys_layout,
            tr("set.tray"),
            tr("set.tray_sub"),
            self.settings.get("minimize_to_tray", True)
        )
        self.sw_tray.toggled.connect(lambda s: self._emit_setting("minimize_to_tray", s))

        from utils.updater import normalize_update_channel
        current_channel = normalize_update_channel(self.settings.get("update_channel", "stable"))
        self.update_channel_combo = self._add_combo_row(
            sys_layout,
            tr("set.update_channel"),
            [
                ("stable", tr("opt.update_channel.stable")),
                ("dev", tr("opt.update_channel.dev")),
            ],
            current_channel,
        )
        self.update_channel_combo.currentIndexChanged.connect(
            lambda _idx: self._emit_setting("update_channel", self.update_channel_combo.currentData())
        )

        self.btn_logs = QPushButton(tr("set.logs_btn"))
        self.btn_logs.setCursor(Qt.PointingHandCursor)
        self.btn_logs.setFixedHeight(42)
        self.btn_logs.clicked.connect(self.showLogsRequested.emit)
        self._set_logs_icon()
        sys_layout.addWidget(self.btn_logs)
        sys_layout.addStretch(1)

    def _get_active_card(self) -> QWidget:
        if self._active_section is None:
            return self.card_hub
        return getattr(self, f"card_{self._active_section}", self.card_hub)

    def _hide_all_cards_except(self, visible_card: QWidget):
        if hasattr(self, "deck") and self.deck is not None:
            self.deck.show_card(visible_card)
        else:
            cards = [
                self.card_hub, self.card_appearance, self.card_notifications,
                self.card_connection, self.card_routing, self.card_tunnel,
                self.card_ping, self.card_subs, self.card_system,
            ]
            for c in cards:
                c.setVisible(c is visible_card)

    def show_hub(self, animated: bool = True):
        """Show main Settings Hub menu and slide back from sub-screen section."""
        if not isinstance(animated, bool):
            animated = True
        curr_card = self._get_active_card()
        self._active_section = None
        self._update_hub_live_values()
        self.scroll_area._stop_wheel_scroll()
        self.scroll_area.verticalScrollBar().setValue(0)

        self.header_widget.hide()
        self.btn_back.hide()
        self.section_badge_lbl.hide()
        self.title_label.setText(tr("nav.settings"))

        if not hasattr(self, "deck") or self.deck is None or curr_card is self.card_hub:
            self._hide_all_cards_except(self.card_hub)
            return

        self.deck.transition_to(curr_card, self.card_hub, forward=False, animated=animated)

    def open_section(self, section_name: str, title_text: str, animated: bool = True):
        """Open a standalone sub-screen section with smooth slide transition."""
        self._ensure_section(section_name)
        target_card = getattr(self, f"card_{section_name}", None)
        if not target_card:
            return

        curr_card = self._get_active_card()
        self._active_section = section_name
        self.header_widget.show()
        self.btn_back.show()
        self.section_badge_lbl.setVisible(section_name == "routing")
        self.title_label.setText(title_text)
        self.scroll_area._stop_wheel_scroll()
        self.scroll_area.verticalScrollBar().setValue(0)

        if not hasattr(self, "deck") or self.deck is None or curr_card is target_card:
            self._hide_all_cards_except(target_card)
            return

        self.deck.transition_to(curr_card, target_card, forward=True, animated=animated)

    def keyPressEvent(self, event):
        if event.key() == Qt.Key_Escape:
            if self._active_section is not None:
                self.show_hub(animated=True)
                event.accept()
                return
        super().keyPressEvent(event)

    def _create_card(self, header_title: str) -> QFrame:
        card = QFrame()
        card.setObjectName("settingsCard")
        card.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Maximum)
        return card

    def _add_toggle_row(self, parent_layout: QVBoxLayout, title: str, subtitle: str, checked: bool, visible: bool = True) -> AnimatedToggleSwitch:
        row_widget = QWidget()
        row_widget.setStyleSheet("border: none; background: transparent;")
        row_widget.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Fixed)
        row = QHBoxLayout(row_widget)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(12)
        lbl_box = QVBoxLayout()
        lbl_box.setSpacing(2)

        t_lbl = QLabel(title)
        t_lbl.setStyleSheet("font-size: 13.5px; font-weight: bold; background: transparent; border: none;")
        t_lbl.setWordWrap(True)
        lbl_box.addWidget(t_lbl)

        if subtitle:
            s_lbl = QLabel(subtitle)
            s_lbl.setStyleSheet("font-size: 11px; color: #938F99; background: transparent; border: none;")
            s_lbl.setWordWrap(True)
            lbl_box.addWidget(s_lbl)

        row.addLayout(lbl_box, 1)

        sw = AnimatedToggleSwitch(theme=self.theme)
        sw.setChecked(checked)
        sw.setFixedWidth(52)
        sw.row_widget = row_widget
        row.addWidget(sw, 0, Qt.AlignVCenter)

        if not visible:
            row_widget.setVisible(False)

        parent_layout.addWidget(row_widget)
        return sw

    @staticmethod
    def _arrow_rule(name: str, color_hex: str, size: int = 20) -> str:
        """Stylesheet rule body for arrow subcontrols (combo/spin arrows).

        Qt always paints subcontrol borders as rectangles, so the CSS border
        triangle only works as a fallback when the SVG icon is unavailable.
        """
        path = icons.svg_file(name, color_hex)
        if path is not None:
            return f'image: url("{path}"); width: {size}px; height: {size}px;'
        half = size // 4
        base = (
            f"width: 0px; height: 0px;"
            f" border-left: {half}px solid transparent;"
            f" border-right: {half}px solid transparent;"
        )
        edge = "border-bottom" if name.endswith("_up") else "border-top"
        return f"{base} {edge}: {half}px solid {color_hex};"

    @staticmethod
    def _combobox_stylesheet(theme) -> str:
        accent_hex = getattr(theme, "primary", "#D0BCFF")
        surface_high = getattr(theme, "surface_container_high", "#241F32")
        surface_highest = getattr(theme, "surface_container_highest", "#2E283E")
        text_hex = getattr(theme, "on_surface", "#E6E0E9")
        muted_hex = getattr(theme, "outline", "#938F99")
        c = QColor(accent_hex)
        sel_bg = f"rgba({c.red()}, {c.green()}, {c.blue()}, 0.25)"
        return f"""
            QComboBox {{
                background-color: {surface_high};
                color: {text_hex};
                border: 1px solid rgba(147, 143, 153, 0.25);
                border-radius: 12px;
                padding: 6px 14px;
                font-size: 13px;
                outline: none;
            }}
            QComboBox:hover {{
                border: 1px solid rgba(255, 255, 255, 0.22);
                background-color: {surface_highest};
            }}
            QComboBox:focus, QComboBox:on {{
                border: 1.5px solid {accent_hex};
            }}
            QComboBox::drop-down {{
                subcontrol-origin: padding;
                subcontrol-position: top right;
                width: 32px;
                border: none;
                background: transparent;
            }}
            QComboBox::down-arrow, QComboBox::down-arrow:on {{
                image: none;
                width: 0px;
                height: 0px;
                border: none;
            }}
            #comboPopupContainer {{
                background: transparent;
                border: none;
            }}
            QComboBoxPrivateContainer {{
                background: transparent;
                border: none;
            }}
            QComboBox QAbstractItemView {{
                background-color: {surface_high};
                color: {text_hex};
                border: 1px solid rgba(255, 255, 255, 0.12);
                border-radius: 14px;
                padding: 6px;
                margin: 0px;
                outline: none;
                selection-background-color: {sel_bg};
                selection-color: #FFFFFF;
            }}
            QComboBox QAbstractItemView::item {{
                min-height: 36px;
                padding: 4px 12px;
                border-radius: 8px;
                color: {text_hex};
            }}
            QComboBox QAbstractItemView::item:selected {{
                background-color: {sel_bg};
                color: #FFFFFF;
            }}
            QComboBox QAbstractItemView::item:hover {{
                background-color: rgba(255, 255, 255, 0.08);
            }}
            QComboBox QAbstractItemView::item:selected:hover {{
                background-color: {sel_bg};
                color: #FFFFFF;
            }}
            QComboBox QAbstractItemView QScrollBar:vertical {{
                background: transparent;
                width: 6px;
                margin: 6px 2px 6px 0;
            }}
            QComboBox QAbstractItemView QScrollBar::handle:vertical {{
                background: rgba(255, 255, 255, 0.2);
                border-radius: 3px;
                min-height: 20px;
            }}
            QComboBox QAbstractItemView QScrollBar::handle:vertical:hover {{
                background: rgba(255, 255, 255, 0.35);
            }}
            QComboBox QAbstractItemView QScrollBar::add-line:vertical,
            QComboBox QAbstractItemView QScrollBar::sub-line:vertical {{
                height: 0px;
            }}
            QComboBox QAbstractItemView QScrollBar::add-page:vertical,
            QComboBox QAbstractItemView QScrollBar::sub-page:vertical {{
                background: transparent;
            }}
        """

    def _style_combobox(self, combo: QComboBox, theme=None):
        t = theme or self.theme
        if t:
            combo.setStyleSheet(self._combobox_stylesheet(t))
            if hasattr(combo, "set_chevron_color"):
                combo.set_chevron_color(getattr(t, "outline", "#938F99"))
            view = combo.view()
            popup_win = view.window()
            popup_win.setObjectName("comboPopupContainer")
            popup_win.setAttribute(Qt.WA_TranslucentBackground, True)
            popup_win.setWindowFlags(Qt.Popup | Qt.FramelessWindowHint | Qt.NoDropShadowWindowHint)
            popup_win.setStyleSheet("#comboPopupContainer { background: transparent; border: none; }")
            pal = popup_win.palette()
            pal.setColor(QPalette.Window, Qt.transparent)
            pal.setColor(QPalette.Base, Qt.transparent)
            popup_win.setPalette(pal)
            if isinstance(popup_win, QFrame):
                popup_win.setFrameShape(QFrame.NoFrame)
                popup_win.setLineWidth(0)
            if popup_win.layout():
                popup_win.layout().setContentsMargins(0, 0, 0, 0)
                popup_win.layout().setSpacing(0)

    def _add_combo_row(self, parent_layout: QVBoxLayout, title: str, items: list[tuple[str, str]], current_val: str) -> QComboBox:
        row = QVBoxLayout()
        row.setSpacing(6)

        t_lbl = QLabel(title)
        t_lbl.setStyleSheet("font-size: 12.5px; font-weight: 600; color: #938F99; background: transparent;")
        row.addWidget(t_lbl)

        combo = _SettingsComboBox()
        combo.setFixedHeight(42)
        combo.setCursor(Qt.PointingHandCursor)

        view = combo.view()
        view.setMouseTracking(True)
        view.viewport().setAttribute(Qt.WA_Hover, True)
        view.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)

        self._style_combobox(combo)

        for val, label in items:
            combo.addItem(label, val)

        idx = combo.findData(current_val)
        if idx >= 0:
            combo.setCurrentIndex(idx)

        row.addWidget(combo)
        parent_layout.addLayout(row)
        return combo

    def _custom_color_hex(self, fallback: str) -> str:
        cand = QColor(str(self.settings.get("theme_custom_color", "")))
        return cand.name() if cand.isValid() else fallback

    def _pick_custom_color(self) -> bool:
        """Open the Material 3 color picker dialog and store the choice; False on cancel."""
        from ui.color_picker_dialog import ColorPickerDialog

        current = QColor(self._custom_color_hex("#B388FF"))
        picked = ColorPickerDialog.get_color(current, self, tr("opt.theme.custom"), theme=self.theme)
        if not picked.isValid():
            return False
        hex_code = picked.name()
        self.settings["theme_custom_color"] = hex_code
        for btn in self._swatches:
            if btn.key == "custom":
                btn.set_color(hex_code)
        return True

    def _on_swatch_clicked(self, key: str):
        if key == "custom" and not self._pick_custom_color():
            current = self.settings.get("theme_preset", "dynamic")
            for btn in self._swatches:
                btn.set_selected(btn.key == current)
            return
        for btn in self._swatches:
            btn.set_selected(btn.key == key)
        self.sw_amoled.setChecked(False)
        self.settings["theme_preset"] = key
        self.themeChanged.emit(key)

    def _on_amoled_toggled(self, checked: bool):
        if checked:
            for btn in self._swatches:
                btn.set_selected(False)
            self.settings["theme_preset"] = "amoled"
            self.themeChanged.emit("amoled")
        else:
            prev = "dynamic"
            self.settings["theme_preset"] = prev
            for btn in self._swatches:
                btn.set_selected(btn.key == prev)
            self.themeChanged.emit(prev)

    def _on_theme_spec_changed(self, idx: int):
        spec = self.theme_spec_combo.itemData(idx)
        if not spec:
            return
        self.settings["theme_spec"] = spec
        dyn_colors = self._get_dynamic_swatch_colors(spec=spec)
        for btn in getattr(self, "_swatches", []):
            if btn.is_dynamic:
                btn.set_dynamic_colors(dyn_colors)
        self.themeChanged.emit(self.settings.get("theme_preset", "dynamic"))

    def _on_invert_scroll_toggled(self, checked: bool):
        self.scroll_area.set_invert_scroll(checked)
        self._emit_setting("invert_scroll", checked)

    def _on_engine_changed(self, idx: int):
        val = self.engine_combo.itemData(idx)
        if val:
            self._emit_setting("engine", val)

    def _on_server_sort_changed(self, idx: int):
        val = self.sort_combo.itemData(idx)
        if val:
            self._emit_setting("server_sort", val)

    def _on_language_changed(self, idx: int):
        val = self.lang_combo.itemData(idx)
        if val:
            from utils.i18n import set_language
            self._emit_setting("language", set_language(val))

    def _on_dns_changed(self, idx: int):
        val = self.dns_combo.itemData(idx)
        if not val:
            return
        is_custom = (val == "custom")
        self.edit_custom_dns.setVisible(is_custom)
        self._emit_setting("dns_provider", val)
        if is_custom:
            target_dns = self.edit_custom_dns.text().strip()
            self._emit_setting("custom_dns", target_dns)
            self._emit_setting("custom_dns_manual", target_dns)
        else:
            url = DNS_PRESET_URLS.get(val, "")
            self._emit_setting("custom_dns", url)

    def _on_custom_dns_changed(self, text: str):
        val = text.strip()
        self._emit_setting("custom_dns_manual", val)
        if self.dns_combo.currentData() == "custom":
            self._emit_setting("custom_dns", val)

    def _on_ua_changed(self, idx: int):
        val = self.ua_combo.itemData(idx)
        if val:
            self._emit_setting("user_agent_key", val)

    def _show_thp_help(self):
        from ui.message_box import MessageBox
        MessageBox.information(self, tr("ping.thp_help_title"), tr("ping.thp_help_text"), theme=self.theme)

    def _decrease_timeout(self):
        curr = int(self.settings.get("ping_timeout", PING_TIMEOUT_DEFAULT))
        new_val = max(PING_TIMEOUT_MIN, curr - 1)
        self.lbl_timeout_val.setText(tr("set.timeout_sec").format(n=new_val))
        self._emit_setting("ping_timeout", new_val)

    def _increase_timeout(self):
        curr = int(self.settings.get("ping_timeout", PING_TIMEOUT_DEFAULT))
        new_val = min(PING_TIMEOUT_MAX, curr + 1)
        self.lbl_timeout_val.setText(tr("set.timeout_sec").format(n=new_val))
        self._emit_setting("ping_timeout", new_val)

    def _decrease_sub_timeout(self):
        curr = int(self.settings.get("sub_request_timeout", 10))
        new_val = max(3, curr - 1)
        self.lbl_sub_timeout_val.setText(tr("set.timeout_sec").format(n=new_val))
        self._emit_setting("sub_request_timeout", new_val)

    def _increase_sub_timeout(self):
        curr = int(self.settings.get("sub_request_timeout", 10))
        new_val = min(60, curr + 1)
        self.lbl_sub_timeout_val.setText(tr("set.timeout_sec").format(n=new_val))
        self._emit_setting("sub_request_timeout", new_val)

    def _on_autostart_toggled(self, checked: bool):
        set_autostart(checked)
        self._emit_setting("auto_start", checked)

    def set_tun_mode(self, on: bool):
        pass

    def _update_hub_live_values(self):
        pm = self.settings.get("ping_method", "thp")
        pm_names = {
            "thp": "THP",
            "tcp_connect": "TCP-Connect",
            "http_head": "HTTP-HEAD",
        }
        method_str = pm_names.get(pm, pm.upper())
        sec = int(self.settings.get("ping_timeout", PING_TIMEOUT_DEFAULT))
        pd_idx = int(self.settings.get("ping_display", 0)) % len(PING_DISPLAY_OPTIONS)
        timeout_str = tr("set.timeout_sec").format(n=sec)
        display_str = tr(PING_DISPLAY_OPTIONS[pd_idx][0])
        self.hub_row_ping.set_subtitle(f"{method_str}, {timeout_str}, {display_str}")

        port = self.settings.get("local_port", self.settings.get("socks5_port", 1080))
        self.hub_row_connection.set_subtitle(str(port))
        self.hub_row_connection.hide_badge()

        if hasattr(self, "hub_row_lan"):
            if self.settings.get("lan_enabled", False):
                lan_ip = get_primary_lan_ip() or "0.0.0.0"
                lan_port = self.settings.get("lan_port", DEFAULT_LAN_PORT)
                sub = f"{lan_ip}:{lan_port}"
                if self.settings.get("lan_auth_enabled", False):
                    sub = f"{sub}, {tr('lan.auth_badge')}"
                self.hub_row_lan.set_subtitle(sub)
            else:
                self.hub_row_lan.set_subtitle(tr("lan.status_off"))

        if hasattr(self, "hub_row_routing"):
            rules = self.settings.get("routing_rules", [])
            active_count = sum(1 for r in rules if r.get("enabled", True))
            if active_count > 0:
                self.hub_row_routing.set_subtitle(trn("routing.active_rules", active_count).format(count=active_count))
            else:
                self.hub_row_routing.set_subtitle(tr("set.hub_routing_sub"))

        if hasattr(self, "hub_row_notifications"):
            if not self.settings.get("notifications_enabled", True):
                self.hub_row_notifications.set_subtitle(tr("set.notify_status_off"))
            else:
                types = [
                    "notify_connecting",
                    "notify_connected",
                    "notify_disconnected",
                    "notify_connection_error",
                    "notify_sub_updated",
                    "notify_sub_error",
                    "notify_tray_minimized",
                ]
                enabled_count = sum(1 for t in types if self.settings.get(t, True))
                if enabled_count == len(types):
                    self.hub_row_notifications.set_subtitle(tr("set.notify_status_on"))
                elif enabled_count == 0:
                    self.hub_row_notifications.set_subtitle(tr("set.notify_status_off"))
                else:
                    self.hub_row_notifications.set_subtitle(
                        tr("set.notify_status_count").format(
                            enabled=enabled_count, total=len(types)
                        )
                    )

    def _emit_setting(self, key: str, val):
        self.settings[key] = val
        self.settingChanged.emit(key, val)
        self._update_hub_live_values()

    def _update_stepper_icons(self, accent_hex: str | None = None):
        color = accent_hex or getattr(self.theme, "primary", "#D0BCFF")
        for btn, name in (
            (getattr(self, "btn_timeout_minus", None), "remove"),
            (getattr(self, "btn_timeout_plus", None), "add"),
            (getattr(self, "btn_sub_timeout_minus", None), "remove"),
            (getattr(self, "btn_sub_timeout_plus", None), "add"),
        ):
            if btn is not None:
                ic = icons.icon(name, color, 18)
                if ic is not None:
                    btn.setIcon(ic)

    def _set_logs_icon(self):
        text_hex = getattr(self.theme, "on_surface", "#E6E0E9")
        ic = icons.icon("description", text_hex, 20)
        if ic is not None:
            self.btn_logs.setIcon(ic)
            self.btn_logs.setIconSize(QSize(20, 20))

    @staticmethod
    def _apply_placeholder_color(edit, color: str = "#938F99"):
        pal = edit.palette()
        pal.setColor(QPalette.PlaceholderText, QColor(color))
        edit.setPalette(pal)

    def apply_theme_fast(self, theme):
        """Fast surface and title update during intermediate transition ticks."""
        self.theme = theme
        text_hex = getattr(theme, "on_surface", "#E6E0E9")
        surface_hex = getattr(theme, "surface_container", getattr(theme, "surface", "#1A1624"))
        surface_high = getattr(theme, "surface_container_high", "#241F32")

        fast_card_style = (
            f"QFrame#settingsCard {{ background-color: {surface_hex}; "
            f"border-radius: 20px; border: 1px solid rgba(255, 255, 255, 0.08); }}"
        )
        for card in [
            getattr(self, "card_appearance", None),
            getattr(self, "card_connection", None),
            getattr(self, "card_routing", None),
            getattr(self, "card_tunnel", None),
            getattr(self, "card_lan", None),
            getattr(self, "card_ping", None),
            getattr(self, "card_subs", None),
            getattr(self, "card_notifications", None),
            getattr(self, "card_system", None),
        ]:
            if card is not None and card.isVisible():
                card.setStyleSheet(fast_card_style)

        # Query the C++ base type; filter the Python subclass explicitly so the
        # lookup does not depend on metaobject introspection of Python classes.
        for cb in self.findChildren(QComboBox):
            if isinstance(cb, _SettingsComboBox) and cb.isVisible():
                self._style_combobox(cb, theme)

        if hasattr(self, "card_hub") and self.card_hub.isVisible():
            for row in [
                self.hub_row_appearance, self.hub_row_notifications, self.hub_row_connection,
                self.hub_row_routing, self.hub_row_tunnel, self.hub_row_lan, self.hub_row_ping,
                self.hub_row_subs, self.hub_row_system
            ]:
                row.apply_theme(theme)

        if hasattr(self, "routing_view") and self.routing_view:
            self.routing_view.apply_theme_fast(theme)

        if hasattr(self, "title_label") and self.title_label:
            self.title_label.setStyleSheet(f"color: {text_hex}; font-size: 20px; font-weight: bold; background: transparent; border: none;")
        if hasattr(self, "btn_back") and self.btn_back:
            self.btn_back.setStyleSheet(f"background-color: {surface_high}; color: {text_hex}; border: none; border-radius: 18px; font-size: 18px; font-weight: bold;")

    def apply_theme(self, theme):
        self.theme = theme
        accent_hex = getattr(theme, "primary", "#D0BCFF")
        surface_hex = getattr(theme, "surface_container", getattr(theme, "surface", "#1A1624"))
        surface_high = getattr(theme, "surface_container_high", "#241F32")
        surface_highest = getattr(theme, "surface_container_highest", "#2E283E")
        text_hex = getattr(theme, "on_surface", "#E6E0E9")
        muted_hex = getattr(theme, "outline", "#938F99")

        card_style = f"""
            QFrame#settingsCard {{
                background-color: {surface_hex};
                border-radius: 20px;
                border: 1px solid rgba(255, 255, 255, 0.08);
            }}
            QFrame#lanAddrBox {{
                background-color: {surface_high};
                border-radius: 14px;
                border: 1px solid rgba(255, 255, 255, 0.06);
            }}
            QLabel {{
                color: {text_hex};
                border: none;
                background: transparent;
            }}
        """
        for card in [
            getattr(self, "card_appearance", None),
            getattr(self, "card_notifications", None),
            getattr(self, "card_connection", None),
            getattr(self, "card_routing", None),
            getattr(self, "card_tunnel", None),
            getattr(self, "card_lan", None),
            getattr(self, "card_ping", None),
            getattr(self, "card_subs", None),
            getattr(self, "card_system", None),
        ]:
            if card is not None:
                card.setStyleSheet(card_style)

        card_qss = f"""
            QWidget {{
                border: none;
            }}
            QFrame#hubContainer {{
                background-color: transparent;
                border: none;
            }}
            QFrame#settingsCard {{
                background-color: {surface_hex};
                border-radius: 20px;
                border: 1px solid rgba(255, 255, 255, 0.08);
            }}
            QFrame#lanAddrBox {{
                background-color: {surface_high};
                border-radius: 14px;
                border: 1px solid rgba(255, 255, 255, 0.06);
            }}
            QLabel {{
                color: {text_hex};
                border: none;
                background: transparent;
            }}
            QLabel#subSectionLabel {{
                color: {muted_hex};
                font-size: 12px;
                font-weight: 600;
                background: transparent;
                margin-top: 4px;
            }}
{self._combobox_stylesheet(theme)}
            QLineEdit {{
                background-color: {surface_high};
                color: {text_hex};
                border: 1px solid rgba(147, 143, 153, 0.25);
                border-radius: 12px;
                padding: 6px 14px;
                font-size: 13px;
                outline: none;
            }}
            QLineEdit:hover {{
                border: 1px solid rgba(255, 255, 255, 0.22);
                background-color: {surface_highest};
            }}
            QLineEdit:focus {{
                border: 1.5px solid {accent_hex};
            }}
            QSpinBox {{
                background-color: {surface_high};
                color: {text_hex};
                border: 1px solid rgba(147, 143, 153, 0.25);
                border-radius: 12px;
                padding: 3px 10px 3px 14px;
                font-size: 13px;
                outline: none;
            }}
            QSpinBox:hover {{
                border: 1px solid rgba(255, 255, 255, 0.22);
                background-color: {surface_highest};
            }}
            QSpinBox:focus {{
                border: 1.5px solid {accent_hex};
            }}
            QSpinBox::up-button, QSpinBox::down-button {{
                subcontrol-origin: border;
                background: transparent;
                border: none;
                width: 26px;
            }}
            QSpinBox::up-button {{
                subcontrol-position: top right;
                height: 17px;
            }}
            QSpinBox::down-button {{
                subcontrol-position: bottom right;
                height: 17px;
            }}
            QSpinBox::up-button:hover, QSpinBox::down-button:hover {{
                background: rgba(255, 255, 255, 0.08);
                border-radius: 6px;
            }}
            QSpinBox::up-arrow {{
                {self._arrow_rule("arrow_drop_up", muted_hex, 18)}
            }}
            QSpinBox::down-arrow {{
                {self._arrow_rule("arrow_drop_down", muted_hex, 18)}
            }}
            QPushButton {{
                background-color: {surface_high};
                color: {accent_hex};
                border: 1px solid rgba(147, 143, 153, 0.2);
                border-radius: 12px;
                font-size: 13px;
                font-weight: bold;
            }}
            QPushButton:hover {{
                background-color: rgba(255, 255, 255, 0.08);
            }}
        """

        self.setStyleSheet(card_qss)
        self.scroll_area.apply_theme(theme)

        self.title_label.setStyleSheet(f"color: {text_hex}; font-size: 20px; font-weight: bold; background: transparent;")
        _style_beta_badge(self.section_badge_lbl, theme)

        back_pix = icons.pixmap("arrow_back", text_hex, 18)
        if back_pix:
            self.btn_back.setIcon(back_pix)
            self.btn_back.setText("")
        else:
            self.btn_back.setText("‹")
        self.btn_back.setStyleSheet(f"""
            QPushButton {{
                background-color: {surface_high};
                color: {text_hex};
                border: none;
                border-radius: 18px;
                font-size: 18px;
                font-weight: bold;
            }}
            QPushButton:hover {{
                background-color: rgba(255, 255, 255, 0.12);
                border: none;
            }}
        """)

        # Stepper box styling (ping section may not be built yet)
        stepper_qss = f"""
            QFrame#stepperBox {{
                background-color: {surface_high};
                border: 1px solid rgba(147, 143, 153, 0.22);
                border-radius: 12px;
            }}
            QLabel {{
                border: none;
                background: transparent;
            }}
            QPushButton {{
                background-color: transparent;
                border: none;
                color: {accent_hex};
                font-size: 18px;
                font-weight: bold;
                border-radius: 17px;
            }}
            QPushButton:hover {{
                background-color: rgba(255, 255, 255, 0.08);
            }}
        """
        for box in (self.stepper_box, self.sub_stepper_box):
            if box is not None:
                box.setStyleSheet(stepper_qss)
        self._update_stepper_icons(accent_hex)

        if hasattr(self, "btn_logs") and self.btn_logs is not None:
            self._set_logs_icon()

        if hasattr(self, "lbl_group_network"):
            self.lbl_group_network.setStyleSheet(
                f"color: {muted_hex}; font-size: 11px; font-weight: bold; letter-spacing: 0.5px; background: transparent; padding-left: 6px;"
            )
        if hasattr(self, "lbl_group_app"):
            self.lbl_group_app.setStyleSheet(
                f"color: {muted_hex}; font-size: 11px; font-weight: bold; letter-spacing: 0.5px; background: transparent; padding-left: 6px;"
            )

        self._update_hub_live_values()

        for row in [self.hub_row_appearance, self.hub_row_notifications, self.hub_row_connection, self.hub_row_routing, self.hub_row_tunnel, self.hub_row_lan, self.hub_row_ping, self.hub_row_subs, self.hub_row_system]:
            row.apply_theme(theme)

        for group in [self.group_ping_methods, self.group_ping_display]:
            if group is not None:
                group.apply_theme(theme)

        for sw in [self.sw_amoled, self.sw_invert_scroll, self.sw_show_traffic_speed, self.sw_show_server_card, self.sw_show_ip_card, self.sw_show_flags, self.sw_hy2_insecure, self.sw_bypass_lan, self.sw_bypass_torrents, self.sw_tls_fragment, self.sw_mux, self.sw_lan_enabled, self.sw_lan_auth, self.sw_autostart, self.sw_run_as_admin, self.sw_tray, self.sw_auto_update_subs, self.sw_update_subs_on_startup, self.sw_ping_on_startup, self.sw_fake_hwid, self.sw_notif_master, self.sw_notif_connecting, self.sw_notif_connected, self.sw_notif_disconnected, self.sw_notif_connection_error, self.sw_notif_sub_updated, self.sw_notif_sub_error, self.sw_notif_tray_minimized]:
            if sw is not None:
                sw.apply_theme(theme)

        for btn in (self.btn_lan_copy, self.btn_lan_toggle_pass, self.btn_lan_gen):
            if btn is not None:
                btn.setStyleSheet(theme.get_button_style("outlined"))
        if self.btn_lan_copy is not None:
            ic_copy = icons.icon("copy", accent_hex, 16)
            if ic_copy is not None:
                self.btn_lan_copy.setIcon(ic_copy)
                self.btn_lan_copy.setIconSize(QSize(16, 16))
        if self.btn_lan_gen is not None:
            ic_gen = icons.icon("refresh", accent_hex, 16)
            if ic_gen is not None:
                self.btn_lan_gen.setIcon(ic_gen)
                self.btn_lan_gen.setIconSize(QSize(16, 16))
        if self.btn_lan_qr is not None:
            self.btn_lan_qr.setStyleSheet(theme.get_button_style("tonal"))

        for cb in self.findChildren(QComboBox):
            self._style_combobox(cb, theme)

        if hasattr(self, "routing_view") and self.routing_view:
            self.routing_view.apply_theme(theme)

        if getattr(theme, "preset_key", "") == "dynamic" and hasattr(theme, "get_swatch_quadrant_colors"):
            cols = theme.get_swatch_quadrant_colors()
            if cols and len(cols) >= 4:
                _CACHED_DYNAMIC_SWATCH_COLORS[getattr(theme, "spec", "2021")] = list(cols)

        if not getattr(self, "_swatches", None):
            return

        dyn_colors = (
            theme.get_swatch_quadrant_colors()
            if getattr(theme, "preset_key", "") == "dynamic" and hasattr(theme, "get_swatch_quadrant_colors")
            else self._get_dynamic_swatch_colors(spec=getattr(theme, "spec", None))
        )
        for btn in self._swatches:
            if btn.is_dynamic:
                btn.set_dynamic_colors(dyn_colors)
