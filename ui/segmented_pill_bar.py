"""Material 3 Segmented Pill Bar with fluid sliding indicator."""

from PySide6.QtCore import Qt, Signal, Property, QPropertyAnimation, QRectF
from PySide6.QtGui import QPainter, QColor, QBrush, QPen, QFont, QFontMetricsF
from PySide6.QtWidgets import QWidget

from ui.anim_utils import fluid_easing


class SegmentedPillBar(QWidget):
    """Segmented pill bar with an animated sliding indicator and M3 styling."""

    currentChanged = Signal(int)

    BASE_TEXT_SIZE = 12.0
    MIN_TEXT_SIZE = 9.5
    PAD_H = 3.5
    PAD_V = 3.5

    def __init__(self, labels: list[str], theme=None, parent=None):
        super().__init__(parent)
        self.labels = list(labels)
        self.theme = theme

        self._current_index = 0
        self._indicator_x = self.PAD_H + 1.0
        self._text_size = self.BASE_TEXT_SIZE

        self._color_bg = QColor(255, 255, 255, 12)
        self._color_border = QColor(255, 255, 255, 18)
        self._color_indicator = QColor("#D0BCFF")
        self._color_active_text = QColor("#381E72")
        self._color_inactive_text = QColor("#938F99")

        self.setFixedHeight(34)
        self.setCursor(Qt.PointingHandCursor)

        self._anim = QPropertyAnimation(self, b"indicator_x")
        self._anim.setDuration(220)
        self._anim.setEasingCurve(fluid_easing())

        if theme:
            self.apply_theme(theme)
        self._snap_indicator()

    def get_indicator_x(self) -> float:
        return self._indicator_x

    def set_indicator_x(self, val: float):
        self._indicator_x = float(val)
        self.update()

    indicator_x = Property(float, get_indicator_x, set_indicator_x)

    def apply_theme(self, theme):
        self.theme = theme
        if not theme:
            return

        accent_hex = getattr(theme, "primary", "#D0BCFF")
        on_accent_hex = getattr(theme, "on_primary", "#381E72")
        surface_elevated_hex = getattr(
            theme, "surface_container_high",
            getattr(theme, "surface_container", "#211913")
        )
        muted_hex = getattr(theme, "outline", "#938F99")

        self._color_indicator = QColor(accent_hex)
        self._color_active_text = QColor(on_accent_hex)
        self._color_bg = QColor(surface_elevated_hex)

        muted = QColor(muted_hex)
        self._color_border = QColor(muted.red(), muted.green(), muted.blue(), 38)
        self._color_inactive_text = muted
        self.update()

    def current_index(self) -> int:
        return self._current_index

    def set_current_index(self, index: int, animated: bool = True):
        index = max(0, min(len(self.labels) - 1, int(index)))
        if index == self._current_index:
            return

        self._current_index = index
        target_x = self._calc_tab_x(index)

        self._anim.stop()
        if animated and self.isVisible():
            self._anim.setStartValue(self._indicator_x)
            self._anim.setEndValue(target_x)
            self._anim.start()
        else:
            self.set_indicator_x(target_x)

        self.currentChanged.emit(index)

    def _get_tab_width(self) -> float:
        usable = self.width() - (self.PAD_H * 2.0)
        return usable / len(self.labels) if len(self.labels) > 0 else 0.0

    def _calc_tab_x(self, index: int) -> float:
        tw = self._get_tab_width()
        return self.PAD_H + (index * tw) + 1.0

    def _snap_indicator(self):
        self._anim.stop()
        self.set_indicator_x(self._calc_tab_x(self._current_index))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        width_changed = event.oldSize().width() != event.size().width()
        if width_changed:
            self._fit_labels_to_tabs()
            if self._anim.state() == QPropertyAnimation.Running:
                self._anim.setEndValue(self._calc_tab_x(self._current_index))
            else:
                self._snap_indicator()
        elif self._anim.state() != QPropertyAnimation.Running:
            self._snap_indicator()

    def _fit_labels_to_tabs(self):
        tw = self._get_tab_width()
        if tw <= 0:
            return
        probe_size = 20
        probe = QFont(self.font())
        probe.setBold(True)
        probe.setPixelSize(probe_size)
        metrics = QFontMetricsF(probe)
        widest = 0.0
        for label in self.labels:
            widest = max(widest, metrics.horizontalAdvance(label))
        size = self.BASE_TEXT_SIZE
        avail = max(10.0, tw - 12.0)
        if widest > 0 and widest * (size / probe_size) > avail:
            size = probe_size * avail / widest
        size = max(self.MIN_TEXT_SIZE, min(self.BASE_TEXT_SIZE, size))
        if abs(size - self._text_size) > 0.05:
            self._text_size = size
            self.update()

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            x = event.position().x()
            tw = self._get_tab_width()
            if tw > 0:
                idx = int((x - self.PAD_H) / tw)
                idx = max(0, min(len(self.labels) - 1, idx))
                self.set_current_index(idx, animated=True)
            event.accept()
        else:
            super().mousePressEvent(event)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setRenderHint(QPainter.TextAntialiasing)

        w = float(self.width())
        h = float(self.height())
        if w <= 0 or h <= 0:
            return

        radius = h / 2.0

        painter.setPen(QPen(self._color_border, 1.0))
        painter.setBrush(QBrush(self._color_bg))
        painter.drawRoundedRect(QRectF(0.5, 0.5, w - 1.0, h - 1.0), radius, radius)

        tw = self._get_tab_width()
        ind_h = max(18.0, h - (self.PAD_V * 2.0))
        ind_w = max(18.0, tw - 2.0)
        ind_r = ind_h / 2.0

        painter.setPen(Qt.NoPen)
        painter.setBrush(QBrush(self._color_indicator))
        painter.drawRoundedRect(QRectF(self._indicator_x, self.PAD_V, ind_w, ind_h), ind_r, ind_r)

        font = QFont(self.font())
        font.setPixelSize(int(round(self._text_size)))
        for i, text in enumerate(self.labels):
            tab_x = self.PAD_H + (i * tw)
            tab_rect = QRectF(tab_x, 0, tw, h)

            is_active = (i == self._current_index)
            font.setBold(is_active)
            painter.setFont(font)
            painter.setPen(self._color_active_text if is_active else self._color_inactive_text)
            painter.drawText(tab_rect, Qt.AlignCenter, text)
