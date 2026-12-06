"""Top window chrome: application title and window close button only."""
import logging
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QFrame, QPushButton
)
from PySide6.QtCore import Qt, Signal
from utils.i18n import tr
from utils.icons import set_button_icon
from ui.theme_qss import set_role
from ui.tun_toggle_bar import TunToggleBar

log = logging.getLogger(__name__)


class HeaderBar(QWidget):
    """Top window chrome: application title and window close button only."""
    closeRequested = Signal()
    tunToggled = Signal(bool)

    def __init__(self, theme, parent=None):
        super().__init__(parent)
        self.theme = theme
        self._icon_widgets: list = []
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self._setup_ui()
        self.apply_theme(theme)

    def _setup_ui(self):
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        self.row = QFrame()
        self.row.setObjectName("headerRow")
        set_role(self.row, "header-row")
        outer.addWidget(self.row)

        header = QHBoxLayout(self.row)
        header.setContentsMargins(20, 12, 20, 12)
        header.setSpacing(6)

        self.title_label = QLabel("Socksicle")
        self.title_label.setFocusPolicy(Qt.NoFocus)
        set_role(self.title_label, "header-title")
        header.addWidget(self.title_label, 1)

        self.tun_bar = TunToggleBar(theme=self.theme)
        self.tun_bar.toggled.connect(self.tunToggled.emit)
        self.tun_bar.setToolTip(tr("set.tun"))
        header.addWidget(self.tun_bar, 0, Qt.AlignVCenter)

        self.close_btn = QPushButton()
        self.close_btn.setFixedSize(38, 38)
        self.close_btn.setFocusPolicy(Qt.NoFocus)
        self.close_btn.setCursor(Qt.PointingHandCursor)
        self.close_btn.setToolTip(tr("header.close_tooltip"))
        set_role(self.close_btn, "header-close-btn")
        self._icon_widgets.append((self.close_btn, "close", 18, "text", "✕"))
        self.close_btn.clicked.connect(self.closeRequested.emit)
        header.addWidget(self.close_btn)

    def _refresh_icons(self):
        """Re-tint close icon for active theme."""
        colors = {
            "text": getattr(self.theme, "on_surface", "#E6E0E9"),
            "muted": getattr(self.theme, "outline", "#938F99"),
            "accent": getattr(self.theme, "primary", "#D0BCFF"),
        }
        for widget, name, px, role, fallback in self._icon_widgets:
            color = colors.get(role, colors["text"])
            set_button_icon(widget, name, color, px, fallback)

    def set_title(self, title: str):
        self.title_label.setText(title)

    def set_tun_mode(self, on: bool, animate: bool = True):
        """Sync the TUN badge state without emitting tunToggled."""
        self.tun_bar.set_checked(bool(on), animated=animate)

    def set_actions_visible(self, visible: bool):
        pass

    def retranslate_ui(self):
        self.tun_bar.setToolTip(tr("set.tun"))
        self.close_btn.setToolTip(tr("header.close_tooltip"))

    def apply_theme_fast(self, theme):
        self.theme = theme

    def apply_theme(self, theme):
        self.theme = theme
        self.tun_bar.apply_theme(theme)
        self._refresh_icons()
