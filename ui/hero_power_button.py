from PySide6.QtWidgets import QWidget
from PySide6.QtCore import Qt, Signal, QPropertyAnimation, QEasingCurve, Property, QRectF, QPointF, QTimer
from PySide6.QtGui import QPainter, QColor, QBrush, QPen


class HeroPowerButton(QWidget):
    """Custom 120 FPS Hero Power Button for Socksicle.
    
    Ported 1-to-1 from mobile HeroPowerButton.kt.
    Features:
    - Upright static orientation
    - Vector Power (I/O) icon in center with smooth color morphing
    - Disconnected: solid accent circle with on_accent power icon
    - Connecting: continuous smooth spinning arcs at 60 FPS while connecting
    - Animated border line: 2 arcs that spin around circumference, transition from
      white to theme accent, and seamlessly join into a solid ring
    - Connected: glowing accent ring, inner soft glow, ambient halo, and accent power icon
    """

    clicked = Signal()

    def __init__(self, parent=None, theme=None):
        super().__init__(parent)
        self.theme = theme
        self._is_connected = False
        self._is_connecting = False
        self._spin_angle = 0.0
        self._m3_phase = 0.0
        self._m3_base_rot = -90.0
        self._settle_start_angle = -90.0
        self._settle_start_sweep = 90.0
        self._disconnect_start_angle = -180.0
        self._progress = 0.0  # 0.0 = Disconnected, 1.0 = Connected

        self._color_accent = QColor("#D0BCFF")
        self._color_on_accent = QColor("#381E72")
        self._color_container = QColor("#354479")
        self._color_on_container = QColor("#DCE1FF")
        self._color_muted = QColor("#938F99")
        self._color_surface = QColor("#1A1624")

        self.setFixedSize(150, 150)
        self.setCursor(Qt.PointingHandCursor)

        self._anim = QPropertyAnimation(self, b"progress")
        self._anim.setDuration(340)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)

        self._spin_timer = QTimer(self)
        self._spin_timer.setTimerType(Qt.PreciseTimer)
        self._spin_timer.setInterval(16)
        self._spin_timer.timeout.connect(self._on_spin_tick)

        if theme:
            self.apply_theme(theme)

    def _on_spin_tick(self):
        # Decreasing angle: Qt arcs run counter-clockwise, so this spins
        # the connecting arc clockwise (to the right).
        self._spin_angle = (self._spin_angle - 4.0) % 360.0
        prev_phase = self._m3_phase
        self._m3_phase = (self._m3_phase + 0.012) % 1.0
        if self._m3_phase < prev_phase:
            # Advance base offset by 245 deg on wrap so the M3 arc stays continuous.
            self._m3_base_rot = (self._m3_base_rot - 245.0) % 360.0
        self.update()

    def _connecting_m3_arc(self) -> tuple[float, float]:
        """Return (start_deg, sweep_deg) for a single M3 stretchy indeterminate arc."""
        t = self._m3_phase
        if t < 0.5:
            k = t * 2.0
            ease = k * k * (3.0 - 2.0 * k)
            head = ease * 245.0
            tail = 0.0
        else:
            k = (t - 0.5) * 2.0
            ease = k * k * (3.0 - 2.0 * k)
            head = 245.0
            tail = ease * 245.0
        sweep_deg = 25.0 + (head - tail)
        start_deg = self._m3_base_rot + self._spin_angle - tail
        return start_deg, sweep_deg

    def _ring_frame(self, progress: float) -> tuple:
        """Rotation and arc length of the single settling arc as it closes to 360 deg."""
        join_frac = min(1.0, max(0.0, (progress - 0.4) / 0.6))
        rot_deg = self._settle_start_angle - join_frac * 90.0
        arc_len = self._settle_start_sweep + (360.0 - self._settle_start_sweep) * join_frac
        return rot_deg, arc_len

    def _disconnect_ring_frame(self, progress: float) -> tuple:
        """Rotation and arc length of the single dissolving arc during turn-off."""
        t = 1.0 - max(0.0, min(1.0, progress))
        rot_deg = self._disconnect_start_angle - t * 90.0
        arc_len = max(40.0, 260.0 - 220.0 * min(1.0, t * 1.2))
        return rot_deg, arc_len

    def get_progress(self) -> float:
        return self._progress

    def set_progress(self, val: float):
        self._progress = max(0.0, min(1.0, float(val)))
        self.update()

    progress = Property(float, get_progress, set_progress)

    def apply_theme(self, theme):
        self.theme = theme
        self._color_accent = QColor(getattr(theme, "primary", "#D0BCFF"))
        self._color_on_accent = QColor(getattr(theme, "on_primary", "#381E72"))
        raw_container = QColor(getattr(theme, "primary_container", "#354479"))
        if getattr(theme, "is_dark", True):
            self._color_container = self._blend_color(raw_container, self._color_accent, 0.18)
        else:
            self._color_container = raw_container
        self._color_on_container = QColor(getattr(theme, "on_primary_container", "#DCE1FF"))
        self._color_muted = QColor(getattr(theme, "outline", "#938F99"))
        self._color_surface = QColor(getattr(theme, "surface", "#1A1624"))
        self.update()

    def is_connected(self) -> bool:
        return self._is_connected

    def is_connecting(self) -> bool:
        return self._is_connecting

    def set_connecting(self, connecting: bool):
        if self._is_connecting == connecting:
            return
        self._is_connecting = connecting
        if connecting:
            self._is_connected = False
            self._anim.stop()
            self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)
            self._anim.setDuration(240)
            self._anim.setStartValue(self._progress)
            self._anim.setEndValue(0.4)
            self._anim.start()
            self._spin_timer.start()
        else:
            start_deg, sweep_deg = self._connecting_m3_arc()
            self._settle_start_angle = start_deg
            self._settle_start_sweep = sweep_deg
            self._spin_timer.stop()
            self.update()

    def set_connected(self, connected: bool, animated: bool = True):
        if self._is_connecting:
            self.set_connecting(False)
        if self._is_connected == connected and not self._anim.state() == QPropertyAnimation.Running:
            return
        self._is_connected = connected
        target = 1.0 if connected else 0.0

        if not animated:
            self._anim.stop()
            self.set_progress(target)
            return

        if not connected:
            self._disconnect_start_angle = self._settle_start_angle - 90.0

        self._anim.stop()
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._anim.setDuration(340 if connected else 320)
        self._anim.setStartValue(self._progress)
        self._anim.setEndValue(target)
        self._anim.start()

    def toggle(self, animated: bool = True):
        self.set_connected(not self._is_connected, animated=animated)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.clicked.emit()
            event.accept()
        else:
            super().mousePressEvent(event)

    def _blend_color(self, c1: QColor, c2: QColor, factor: float) -> QColor:
        f = max(0.0, min(1.0, factor))
        r = int(c1.red() + (c2.red() - c1.red()) * f)
        g = int(c1.green() + (c2.green() - c1.green()) * f)
        b = int(c1.blue() + (c2.blue() - c1.blue()) * f)
        a = int(c1.alpha() + (c2.alpha() - c1.alpha()) * f)
        return QColor(r, g, b, a)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)

        w = float(self.width())
        h = float(self.height())
        if w <= 0 or h <= 0:
            return

        cx = w / 2.0
        cy = h / 2.0
        stroke_width = 4.0
        outer_r = min(cx, cy) - 4.0
        inner_r = outer_r - 11.0
        arc_r = inner_r + 5.5

        p = self._progress

        # 1. Outer soft halo (grows and fades in when connected)
        if p > 0.0:
            halo_alpha = int(p * 52)
            if halo_alpha > 0:
                halo_color = QColor(
                    self._color_accent.red(),
                    self._color_accent.green(),
                    self._color_accent.blue(),
                    min(255, halo_alpha),
                )
                painter.setPen(Qt.NoPen)
                painter.setBrush(QBrush(halo_color))
                halo_r = inner_r + (outer_r - inner_r) * p
                painter.drawEllipse(QPointF(cx, cy), halo_r, halo_r)

        # 2. Inner filled circle: primary (disconnected) -> primary_container (connected)
        inner_fill = self._blend_color(self._color_accent, self._color_container, p)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QBrush(inner_fill))
        painter.drawEllipse(QPointF(cx, cy), inner_r, inner_r)

        # 3. Single stretchy M3 indeterminate arc while connecting / settling
        ring_rect = QRectF(cx - arc_r, cy - arc_r, arc_r * 2.0, arc_r * 2.0)
        if p > 0.0 and (self._is_connecting or p < 0.988):
            if not self._is_connecting and not self._is_connected:
                arc_alpha = int(p * 220)
                rot_deg, arc_len = self._disconnect_ring_frame(p)
            elif self._is_connecting:
                arc_alpha = 235
                rot_deg, arc_len = self._connecting_m3_arc()
            else:
                arc_alpha = int((1.0 - max(0.0, (p - 0.65) / 0.35)) * 235)
                rot_deg, arc_len = self._ring_frame(p)

            if arc_alpha > 2:
                stroke_color = self._blend_color(QColor(255, 255, 255), self._color_accent, p)
                stroke_color.setAlpha(min(255, arc_alpha))
                ring_pen = QPen(stroke_color, stroke_width)
                ring_pen.setCapStyle(Qt.RoundCap)
                painter.setPen(ring_pen)
                painter.setBrush(Qt.NoBrush)
                painter.drawArc(ring_rect, int(rot_deg * 16), int(-arc_len * 16))

        # 4. Draw Center Power Icon (I/O Symbol)
        self._draw_power_icon(painter, cx, cy, inner_r, p)

    def _draw_power_icon(self, painter: QPainter, cx: float, cy: float, radius: float, progress: float):
        icon_stroke = 3.8
        icon_radius = 22.0

        cur_color = self._blend_color(self._color_on_accent, self._color_on_container, progress)
        icon_pen = QPen(cur_color, icon_stroke)
        icon_pen.setCapStyle(Qt.RoundCap)
        painter.setPen(icon_pen)
        painter.setBrush(Qt.NoBrush)

        # Smooth, natural icon scaling
        if self._is_connected and not self._is_connecting:
            # Gentle settling pop on connect: 0.98 -> 1.03 -> 1.0
            t = min(1.0, max(0.0, (progress - 0.4) / 0.6))
            if t < 0.7:
                scale = 0.98 + 0.05 * (t / 0.7)
            else:
                scale = 1.03 - 0.03 * ((t - 0.7) / 0.3)
        elif not self._is_connected and not self._is_connecting and progress < 1.0:
            # Tactile disengage spring on disconnect: 1.0 -> 0.93 -> 1.04 -> 1.0
            t = 1.0 - progress
            if t < 0.35:
                scale = 1.0 - 0.07 * (t / 0.35)
            elif t < 0.75:
                scale = 0.93 + 0.11 * ((t - 0.35) / 0.40)
            else:
                scale = 1.04 - 0.04 * ((t - 0.75) / 0.25)
        else:
            scale = 1.0

        painter.save()
        painter.translate(cx, cy)
        painter.scale(scale, scale)
        painter.translate(-cx, -cy)

        icon_rect = QRectF(cx - icon_radius, cy - icon_radius, icon_radius * 2.0, icon_radius * 2.0)

        # Draw open circular arc (top is open: 300 deg span, starting at -60 deg from 3 o'clock)
        # In Qt, 0 deg is 3 o'clock counter-clockwise.
        # Android drawArc: 0 is 3 o'clock clockwise.
        # In Android: -60 deg clockwise is 60 deg counter-clockwise.
        # Start angle -60 deg in Android = 60 deg in Qt.
        # Sweep angle 300 deg clockwise in Android = -300 deg in Qt.
        painter.drawArc(icon_rect, int(60 * 16), int(-300 * 16))

        # Draw top vertical power bar (I)
        bar_top = cy - icon_radius - 2.0
        bar_bottom = cy - 2.0
        painter.drawLine(QPointF(cx, bar_top), QPointF(cx, bar_bottom))

        painter.restore()
