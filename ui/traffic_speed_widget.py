"""Compact live download/upload traffic speed pill widget."""
from PySide6.QtCore import Qt, QPointF
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QLayout, QSizePolicy, QWidget

from ui.theme_qss import set_role
from utils.clash_traffic import format_speed


class _ArrowIcon(QWidget):
    """Anti-aliased vector arrow icon (up or down)."""

    def __init__(self, direction: str, color: str, parent=None):
        super().__init__(parent)
        self._direction = direction
        self._color = QColor(color)
        self.setFixedSize(12, 12)

    def set_color(self, color: str) -> None:
        self._color = QColor(color)
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        pen = QPen(self._color, 1.75, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
        painter.setPen(pen)

        cx = self.width() / 2.0
        if self._direction == "down":
            painter.drawLine(QPointF(cx, 2.0), QPointF(cx, 9.5))
            head = QPainterPath(QPointF(cx - 3.2, 6.6))
            head.lineTo(QPointF(cx, 10.0))
            head.lineTo(QPointF(cx + 3.2, 6.6))
            painter.drawPath(head)
        else:
            painter.drawLine(QPointF(cx, 10.0), QPointF(cx, 2.5))
            head = QPainterPath(QPointF(cx - 3.2, 5.4))
            head.lineTo(QPointF(cx, 2.0))
            head.lineTo(QPointF(cx + 3.2, 5.4))
            painter.drawPath(head)


class TrafficSpeedWidget(QFrame):
    """Displays live download and upload speeds in a centered, auto-fitting pill."""

    def __init__(self, theme=None, parent=None):
        super().__init__(parent)
        self.theme = theme
        self._setup_ui()
        if theme is not None:
            self.apply_theme(theme)

    def _setup_ui(self):
        set_role(self, "traffic-pill")
        self.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)

        layout = QHBoxLayout(self)
        layout.setSizeConstraint(QLayout.SetFixedSize)
        layout.setContentsMargins(12, 5, 12, 5)
        layout.setSpacing(6)

        primary = getattr(self.theme, "primary", "#D0BCFF")
        variant = getattr(self.theme, "on_surface_variant", "#CAC4D0")

        self.down_icon = _ArrowIcon("down", primary, self)
        layout.addWidget(self.down_icon, 0, Qt.AlignVCenter)

        self.down_label = QLabel(format_speed(0))
        self.down_label.setTextFormat(Qt.PlainText)
        self.down_label.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        set_role(self.down_label, "traffic-speed")
        layout.addWidget(self.down_label, 0, Qt.AlignVCenter)

        self.separator = QFrame()
        self.separator.setFixedWidth(1)
        self.separator.setFixedHeight(12)
        set_role(self.separator, "traffic-sep")
        sep_wrap = QHBoxLayout()
        sep_wrap.setContentsMargins(3, 0, 3, 0)
        sep_wrap.addWidget(self.separator, 0, Qt.AlignVCenter)
        layout.addLayout(sep_wrap)

        self.up_icon = _ArrowIcon("up", variant, self)
        layout.addWidget(self.up_icon, 0, Qt.AlignVCenter)

        self.up_label = QLabel(format_speed(0))
        self.up_label.setTextFormat(Qt.PlainText)
        self.up_label.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        set_role(self.up_label, "traffic-speed")
        layout.addWidget(self.up_label, 0, Qt.AlignVCenter)

    def apply_theme(self, theme) -> None:
        self.theme = theme
        self.down_icon.set_color(getattr(theme, "primary", "#D0BCFF"))
        self.up_icon.set_color(getattr(theme, "on_surface_variant", "#CAC4D0"))

    def set_speed(self, up_bps: int, down_bps: int) -> None:
        self.down_label.setText(format_speed(down_bps))
        self.up_label.setText(format_speed(up_bps))

    def reset(self) -> None:
        zero = format_speed(0)
        self.down_label.setText(zero)
        self.up_label.setText(zero)
