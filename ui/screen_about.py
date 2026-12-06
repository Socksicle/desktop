import functools
import logging
import os
import platform
import re
import subprocess
import sys
import weakref
import webbrowser
from dataclasses import dataclass
from pathlib import Path

from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel,
    QFrame, QPushButton, QLineEdit, QGraphicsBlurEffect
)
from PySide6.QtCore import (
    Qt, QSize, QTimer, Signal, QRectF, QRunnable, QThreadPool,
    QVariantAnimation, QEasingCurve, QAbstractAnimation,
)
from PySide6.QtGui import QFont, QPainter, QPixmap, QColor, QPainterPath, QGuiApplication, QPen, QIcon

from utils.icons import icon as _theme_icon
from utils.i18n import tr
from utils.platform_utils import (
    get_app_dir, get_real_app_version, get_real_device_name, get_socksicle_user_agent,
)
from utils.subscription_store import get_installation_id
from utils.twinsock import VERSION as TWSCORE_VERSION
from utils.updater import (
    GITHUB_RELEASES_URL as _GITHUB_RELEASES_URL,
    ReleaseInfo,
    fetch_latest_release,
    format_v as _format_v,
    is_newer_version as _is_newer_version,
    normalize_update_channel,
)
from .blob_avatar_view import BlobAvatarView
from .elided_label import ElidedLabel
from .legal_dialog import LegalDialog
from .m3_scroll_area import M3ScrollArea
from .update_dialog import UpdateDialog


log = logging.getLogger("about")


@functools.lru_cache(maxsize=8)
def get_real_core_engine(selected_engine: str | None = None) -> str:
    """Detect and return the actual installed proxy core and its version string."""
    from utils.engines.engine_manager import get_engine, EngineType

    try:
        et = EngineType(selected_engine) if (selected_engine and selected_engine != "auto") else EngineType.SINGBOX
    except ValueError:
        et = EngineType.SINGBOX

    try:
        engine = get_engine(et)
        binary = engine.find_binary()
        if binary and binary.is_file():
            flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
            proc = subprocess.run(
                [str(binary), "version"],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                timeout=2,
                creationflags=flags,
                text=True,
                encoding="utf-8",
                errors="replace"
            )
            out = proc.stdout.strip()
            if proc.returncode == 0 and out:
                first_line = out.splitlines()[0].strip()
                if first_line.startswith("sing-box version "):
                    return f"sing-box {first_line[len('sing-box version '):]}"
                if first_line.startswith("Xray "):
                    parts = first_line.split()
                    if len(parts) >= 2:
                        return f"Xray {parts[1]}"
                return first_line
            return et.value
        return f"{et.value} {tr('about.not_installed')}"
    except (OSError, subprocess.SubprocessError, ValueError, RuntimeError) as e:
        log.debug("Core engine probe failed: %s", e)
        return et.value if isinstance(et, EngineType) else "sing-box"


def get_real_os_version() -> str:
    """Retrieve actual operating system name, release, and build number."""
    if sys.platform == "win32":
        try:
            ver = platform.version()
            build = ver.split(".")[-1] if "." in ver else ""
            try:
                build_num = int(build)
            except ValueError:
                build_num = 0
            # Windows 11 starts from build 22000
            os_name = "Windows 11" if build_num >= 22000 else f"Windows {platform.release()}"
            if build_num:
                return f"{os_name} (Build {build_num})"
            return os_name
        except (OSError, AttributeError, ValueError) as e:
            log.debug("Windows OS version probe failed: %s", e)

    elif sys.platform.startswith("linux"):
        # "6.16.5-2-cachyos" -> "6.16.5"; the suffix is distro flavour noise
        kernel_short = platform.release().split("-", 1)[0]
        try:
            os_release = Path("/etc/os-release")
            if os_release.is_file():
                for line in os_release.read_text(encoding="utf-8").splitlines():
                    if line.startswith("PRETTY_NAME="):
                        pretty = line.split("=", 1)[1].strip('"\'')
                        return f"{pretty} (linux {kernel_short})"
        except (OSError, ValueError, UnicodeDecodeError) as e:
            log.debug("Linux OS version probe failed: %s", e)
        return f"Linux {kernel_short}"

    return f"{platform.system()} {platform.release()}"


def get_real_hwid(settings: dict | None = None) -> str:
    """Retrieve personal device TwinSock Key (HWID)."""
    if settings:
        custom_hwid = str(settings.get("hwid_value", "")).strip()
        if custom_hwid:
            return custom_hwid.upper()
        return get_installation_id(settings).upper()
    return get_installation_id({}).upper()


@dataclass
class Contributor:
    nick: str
    role: str
    profile_url: str
    avatar_url: str
    avatar_cache: str


CONTRIBUTORS = [
    Contributor(
        nick="iwtsd",
        role="about.role_lead",
        profile_url="https://github.com/iwtsyddd",
        avatar_url="https://avatars.githubusercontent.com/u/212236894?v=4",
        avatar_cache="avatar_contrib_iwtsd.png",
    ),
    Contributor(
        nick="Peka_r",
        role="about.role_pekar",
        profile_url="https://github.com/itrashxd-dotcom",
        avatar_url="https://avatars.githubusercontent.com/u/242606899?v=4",
        avatar_cache="avatar_contrib_pekar.png",
    ),
]


class _UpdateCheckJob(QRunnable):
    """Fetch latest release metadata from GitHub Releases API off the GUI thread."""

    def __init__(self, screen: "ScreenAbout", channel: str = "stable"):
        super().__init__()
        self._screen_ref = weakref.ref(screen)
        self._channel = normalize_update_channel(channel)

    def run(self):
        screen = self._screen_ref()
        if screen is None:
            return
        try:
            release = fetch_latest_release(channel=self._channel)
            if screen is not None:
                screen.updateReleaseCheckFinished.emit(release, "")
        except RuntimeError:
            pass
        except Exception as e:
            log.debug("GitHub release check failed: %s", e)
            s = self._screen_ref()
            if s is not None:
                try:
                    s.updateReleaseCheckFinished.emit(None, str(e))
                except RuntimeError:
                    pass


class _AvatarFetchJob(QRunnable):
    """Fetch contributor avatar bytes in QThreadPool without holding a strong widget ref."""

    def __init__(self, view: "CircularAvatarView"):
        super().__init__()
        self._view_ref = weakref.ref(view)

    def run(self):
        view = self._view_ref()
        if view is not None:
            view._fetch()


class CircularAvatarView(QWidget):
    """52x52 circular avatar with initial-letter placeholder and async disk-cached image loader."""
    avatarLoaded = Signal(bytes)

    def __init__(self, initial_letter: str, avatar_url: str, cache_filename: str, parent=None):
        super().__init__(parent)
        self.initial_letter = initial_letter.upper()
        self.avatar_url = avatar_url
        self.cache_filename = cache_filename
        self._pixmap = None
        self._fetching = False
        self._accent_color = QColor("#D0BCFF")
        self._on_accent_color = QColor("#381E72")
        self.setFixedSize(52, 52)
        self.avatarLoaded.connect(self._on_avatar_loaded)
        self._load_avatar()

    def set_palette(self, accent_hex: str, on_accent_hex: str):
        self._accent_color = QColor(accent_hex)
        self._on_accent_color = QColor(on_accent_hex)
        self.update()

    def has_image(self) -> bool:
        return self._pixmap is not None and not self._pixmap.isNull()

    def _on_avatar_loaded(self, data: bytes):
        try:
            pm = QPixmap()
            if not data or not pm.loadFromData(data):
                log.warning("Contributor avatar: cannot decode image (%d bytes) from %s",
                            len(data) if data else 0, self.avatar_url)
                return
            cache_file = self._cache_file()
            if cache_file:
                try:
                    cache_file.write_bytes(data)
                except OSError:
                    pass
            self._pixmap = self._circular_crop(pm)
            self.update()
        finally:
            self._fetching = False

    def _cache_file(self):
        from utils.platform_utils import get_config_dir
        try:
            cache_dir = get_config_dir() / "avatars"
            cache_dir.mkdir(parents=True, exist_ok=True)
            return cache_dir / self.cache_filename
        except OSError:
            return None

    def _load_avatar(self):
        cache_file = self._cache_file()
        if cache_file and cache_file.is_file():
            pm = QPixmap(str(cache_file))
            if not pm.isNull():
                self._pixmap = self._circular_crop(pm)

        if os.environ.get("PYTEST_CURRENT_TEST"):
            return
        self.reload()

    def reload(self):
        """(Re)fetch the avatar when no image is shown yet. Safe to call often."""
        if self.has_image() or self._fetching or not self.avatar_url:
            return
        if os.environ.get("PYTEST_CURRENT_TEST"):
            return
        self._fetching = True
        QThreadPool.globalInstance().start(_AvatarFetchJob(self))

    def _fetch(self):
        try:
            import urllib.request
            req = urllib.request.Request(
                self.avatar_url,
                headers={"User-Agent": get_socksicle_user_agent()}
            )
            with urllib.request.urlopen(req, timeout=10) as resp:
                data = resp.read()
            self.avatarLoaded.emit(bytes(data))
        except RuntimeError:
            # Widget destroyed while download was in flight.
            pass
        except Exception as e:
            self._fetching = False
            log.warning("Contributor avatar download failed (%s): %s", self.avatar_url, e)

    @staticmethod
    def _circular_crop(src: QPixmap, size: int = 52, dpr: float = 2.0) -> QPixmap:
        px_size = max(size, int(round(size * max(2.0, dpr))))
        scaled = src.scaled(px_size, px_size, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
        out = QPixmap(px_size, px_size)
        out.fill(Qt.transparent)
        painter = QPainter(out)
        painter.setRenderHint(QPainter.Antialiasing, True)
        painter.setRenderHint(QPainter.SmoothPixmapTransform, True)
        path = QPainterPath()
        path.addEllipse(0, 0, px_size, px_size)
        painter.setClipPath(path)
        x = (px_size - scaled.width()) // 2
        y = (px_size - scaled.height()) // 2
        painter.drawPixmap(x, y, scaled)
        painter.end()
        out.setDevicePixelRatio(px_size / float(size))
        return out

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        painter.setRenderHint(QPainter.SmoothPixmapTransform, True)

        path = QPainterPath()
        path.addEllipse(0, 0, 52, 52)
        painter.fillPath(path, self._accent_color)

        if self._pixmap and not self._pixmap.isNull():
            painter.setClipPath(path)
            painter.drawPixmap(QRectF(0, 0, 52, 52), self._pixmap, QRectF(self._pixmap.rect()))
        else:
            painter.setPen(self._on_accent_color)
            from utils.font_utils import ui_font
            font = ui_font(18, QFont.Bold)
            painter.setFont(font)
            painter.drawText(QRectF(0, 0, 52, 52), Qt.AlignCenter, self.initial_letter)


def _make_line_pixmap(kind: str, color_hex: str, size: int = 20) -> QPixmap:
    """Render a crisp @2x linear vector icon using QPainter."""
    pm = QPixmap(size * 2, size * 2)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    scale = (size * 2) / 24.0
    p.translate(size, size)
    p.scale(scale, scale)
    pen = QPen(QColor(color_hex), 1.8, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.NoBrush)

    if kind == "device":
        p.drawRoundedRect(QRectF(-9, -7, 18, 12), 2, 2)
        p.drawLine(-4, 9, 4, 9)
        p.drawLine(0, 5, 0, 9)
    elif kind == "core":
        p.drawRoundedRect(QRectF(-5, -5, 10, 10), 1.5, 1.5)
        for d in (-2, 2):
            p.drawLine(d, -9, d, -5)
            p.drawLine(d, 5, d, 9)
            p.drawLine(-9, d, -5, d)
            p.drawLine(5, d, 9, d)
    elif kind == "twscore":
        poly = QPainterPath()
        poly.moveTo(0, -9)
        poly.lineTo(8, -4.5)
        poly.lineTo(8, 4.5)
        poly.lineTo(0, 9)
        poly.lineTo(-8, 4.5)
        poly.lineTo(-8, -4.5)
        poly.closeSubpath()
        p.drawPath(poly)
        p.drawLine(-8, -4.5, 0, 0)
        p.drawLine(8, -4.5, 0, 0)
        p.drawLine(0, 0, 0, 9)
    elif kind == "os":
        for rx, ry in ((-8, -8), (1, -8), (-8, 1), (1, 1)):
            p.drawRoundedRect(QRectF(rx, ry, 7, 7), 1.2, 1.2)
    elif kind == "lock":
        p.drawRoundedRect(QRectF(-7, -2, 14, 10), 2.5, 2.5)
        arc = QPainterPath()
        arc.moveTo(-4, -2)
        arc.lineTo(-4, -5)
        arc.arcTo(QRectF(-4, -9, 8, 8), 180, -180)
        arc.lineTo(4, -2)
        p.drawPath(arc)
    elif kind in ("eye", "eye_off"):
        eye = QPainterPath()
        eye.moveTo(-9, 0)
        eye.quadTo(0, -8, 9, 0)
        eye.quadTo(0, 8, -9, 0)
        p.drawPath(eye)
        p.drawEllipse(QRectF(-2.4, -2.4, 4.8, 4.8))
        if kind == "eye_off":
            p.drawLine(-8, 8, 8, -8)
    elif kind == "check":
        path = QPainterPath()
        path.moveTo(-7, 0.5)
        path.lineTo(-2, 5.5)
        path.lineTo(7, -5)
        p.drawPath(path)

    p.end()
    pm.setDevicePixelRatio(2.0)
    return pm


def _rgba_css(hex_color: str, alpha: float) -> str:
    c = QColor(hex_color)
    return f"rgba({c.red()}, {c.green()}, {c.blue()}, {alpha:.2f})"


def _lerp_color(c1: QColor, c2: QColor, t: float) -> QColor:
    t = max(0.0, min(1.0, float(t)))
    return QColor(
        round(c1.red() + (c2.red() - c1.red()) * t),
        round(c1.green() + (c2.green() - c1.green()) * t),
        round(c1.blue() + (c2.blue() - c1.blue()) * t),
        round(c1.alpha() + (c2.alpha() - c1.alpha()) * t),
    )


class _HwidField(QLineEdit):
    """Read-only TwinSock key field that blurs and reveals itself on click."""

    blurChanged = Signal(bool)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setReadOnly(True)
        self._blur = None
        self.set_blurred(True)

    def is_blurred(self) -> bool:
        return self._blur is not None

    def set_blurred(self, blurred: bool):
        if blurred == self.is_blurred():
            return
        if blurred:
            self._blur = QGraphicsBlurEffect(self)
            self._blur.setBlurRadius(8)
            self.setGraphicsEffect(self._blur)
            self.setCursor(Qt.PointingHandCursor)
        else:
            self.setGraphicsEffect(None)
            self._blur = None
            self.setCursor(Qt.IBeamCursor)
        self.blurChanged.emit(blurred)

    def mousePressEvent(self, event):
        self.set_blurred(not self.is_blurred())
        super().mousePressEvent(event)


class _MorphCopyButton(QPushButton):
    """QPainter-rendered M3 Expressive button with smooth shape morphing (no per-frame QSS)."""

    def __init__(
        self,
        text: str = "",
        *,
        normal_radius: float = 20.0,
        copied_radius: float = 11.0,
        pad_x: int = 20,
        pad_y: int = 8,
        font_size: int = 14,
        icon_size: int = 16,
        fixed_height: int | None = None,
        parent=None,
    ):
        super().__init__(text, parent)
        self._normal_radius = normal_radius
        self._copied_radius = copied_radius
        self._pad_x = pad_x
        self._pad_y = pad_y
        self._font_size = font_size
        self._icon_sz = icon_size
        if fixed_height is not None:
            self.setFixedHeight(fixed_height)

        self._morph = 0.0
        self._hovered = False
        self._pressed = False
        self._loading = False
        self._pinned = False
        self._spin_angle = -90.0
        self._m3_phase = 0.0
        self._m3_base_rot = -90.0

        self._normal_bg = QColor("#B7C4FF")
        self._copied_bg = QColor("#9FAEEB")
        self._normal_fg = QColor("#1E2D61")
        self._copied_fg = QColor("#1E2D61")
        self._normal_border = QColor(0, 0, 0, 0)
        self._copied_border = QColor(0, 0, 0, 0)

        self._anim = QVariantAnimation(self)
        self._anim.valueChanged.connect(self._on_anim_val)
        self._anim.finished.connect(self._on_anim_done)

        self._spin_timer = QTimer(self)
        self._spin_timer.setTimerType(Qt.PreciseTimer)
        self._spin_timer.setInterval(16)
        self._spin_timer.timeout.connect(self._on_spin_tick)

        self._revert_timer = QTimer(self)
        self._revert_timer.setSingleShot(True)
        self._revert_timer.timeout.connect(self._start_revert)

        self._rest_text_fn = lambda: ""
        self._rest_icon_fn = QIcon

    def _on_spin_tick(self):
        self._spin_angle = (self._spin_angle - 4.0) % 360.0
        prev_phase = self._m3_phase
        self._m3_phase = (self._m3_phase + 0.012) % 1.0
        if self._m3_phase < prev_phase:
            self._m3_base_rot = (self._m3_base_rot - 245.0) % 360.0
        self.update()

    def _loading_m3_arc(self) -> tuple[float, float]:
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
        return self._m3_base_rot + self._spin_angle - tail, 25.0 + (head - tail)

    def set_loading(self, loading: bool, text: str | None = None):
        self._loading = bool(loading)
        if self._loading:
            self._revert_timer.stop()
            self._anim.stop()
            self._pinned = False
            self._morph = 0.0
            self.setIcon(QIcon())
            if text is not None:
                self.setText(text)
            self._spin_timer.start()
        else:
            self._spin_timer.stop()
        self.updateGeometry()
        self.update()

    def set_pinned_morph(self, pinned: bool, text: str | None = None):
        self._pinned = bool(pinned)
        self._loading = False
        self._spin_timer.stop()
        self._revert_timer.stop()
        if text is not None:
            self.setText(text)
        self.setIcon(QIcon())
        self.updateGeometry()
        self._anim.stop()
        self._anim.setDirection(
            QAbstractAnimation.Direction.Forward if pinned else QAbstractAnimation.Direction.Backward
        )
        self._anim.setStartValue(0.0)
        self._anim.setEndValue(1.0)
        self._anim.setDuration(240)
        self._anim.setEasingCurve(QEasingCurve.Type.OutBack if pinned else QEasingCurve.Type.OutCubic)
        self._anim.start()

    def configure_palette(
        self,
        *,
        normal_bg: QColor,
        copied_bg: QColor,
        normal_fg: QColor,
        copied_fg: QColor,
        normal_border: QColor | None = None,
        copied_border: QColor | None = None,
    ):
        self._normal_bg = QColor(normal_bg)
        self._copied_bg = QColor(copied_bg)
        self._normal_fg = QColor(normal_fg)
        self._copied_fg = QColor(copied_fg)
        self._normal_border = QColor(normal_border) if normal_border else QColor(0, 0, 0, 0)
        self._copied_border = QColor(copied_border) if copied_border else QColor(0, 0, 0, 0)
        self.update()

    def trigger_copied(self, copied_text: str, copied_icon: QIcon, rest_text_fn, rest_icon_fn):
        self._rest_text_fn = rest_text_fn
        self._rest_icon_fn = rest_icon_fn
        self.setText(copied_text)
        self.setIcon(copied_icon)
        self.updateGeometry()

        self._revert_timer.stop()
        self._anim.stop()
        self._anim.setDirection(QAbstractAnimation.Direction.Forward)
        self._anim.setStartValue(self._morph)
        self._anim.setEndValue(1.0)
        self._anim.setDuration(260)
        self._anim.setEasingCurve(QEasingCurve.Type.OutBack)
        self._anim.start()
        self._revert_timer.start(1600)

    def is_reverting_or_copied(self) -> bool:
        return self._loading or self._pinned or self._revert_timer.isActive() or self._morph > 0.0

    def _start_revert(self):
        self._anim.stop()
        self._anim.setDirection(QAbstractAnimation.Direction.Backward)
        self._anim.setStartValue(0.0)
        self._anim.setEndValue(1.0)
        self._anim.setDuration(220)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._anim.start()

    def _on_anim_val(self, val):
        self._morph = float(val)
        self.update()

    def _on_anim_done(self):
        if self._anim.direction() == QAbstractAnimation.Direction.Backward and not self._pinned and not self._loading:
            self._morph = 0.0
            self.setText(self._rest_text_fn())
            self.setIcon(self._rest_icon_fn())
            self.updateGeometry()
            self.update()

    def enterEvent(self, event):
        self._hovered = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event):
        self._hovered = False
        self._pressed = False
        self.update()
        super().leaveEvent(event)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self._pressed = True
            self.update()
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event):
        self._pressed = False
        self.update()
        super().mouseReleaseEvent(event)

    def sizeHint(self) -> QSize:
        f = QFont(self.font())
        f.setPixelSize(self._font_size)
        f.setWeight(QFont.Weight.DemiBold)
        fm = self.fontMetrics() if not self._font_size else __import__("PySide6.QtGui", fromlist=["QFontMetrics"]).QFontMetrics(f)
        text_w = fm.horizontalAdvance(self.text())
        has_leading = self._loading or not self.icon().isNull()
        icon_w = (self._icon_sz + 6) if has_leading else 0
        w = text_w + icon_w + self._pad_x * 2
        h = self.minimumHeight() if self.minimumHeight() > 0 else (fm.height() + self._pad_y * 2)
        return QSize(max(44, w), max(30, h))

    def minimumSizeHint(self) -> QSize:
        return self.sizeHint()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)

        t = self._morph
        bg = _lerp_color(self._normal_bg, self._copied_bg, t)
        fg = _lerp_color(self._normal_fg, self._copied_fg, t)
        bd = _lerp_color(self._normal_border, self._copied_border, t)

        if self._pressed:
            bg = _lerp_color(bg, fg, 0.14) if bg.alpha() > 0 else QColor(fg.red(), fg.green(), fg.blue(), 30)
        elif self._hovered:
            bg = _lerp_color(bg, fg, 0.08) if bg.alpha() > 0 else QColor(fg.red(), fg.green(), fg.blue(), 18)

        radius = max(4.0, self._normal_radius + (self._copied_radius - self._normal_radius) * max(0.0, min(1.2, t)))
        rect = QRectF(0.5, 0.5, self.width() - 1.0, self.height() - 1.0)
        if bd.alpha() > 0:
            p.setPen(QPen(bd, 1.0))
        else:
            p.setPen(Qt.NoPen)
        p.setBrush(bg)
        p.drawRoundedRect(rect, radius, radius)

        f = QFont(self.font())
        f.setPixelSize(self._font_size)
        f.setWeight(QFont.Weight.DemiBold)
        p.setFont(f)
        p.setPen(fg)

        fm = p.fontMetrics()
        text = self.text()
        text_w = fm.horizontalAdvance(text)
        has_icon = not self.icon().isNull()
        has_leading = self._loading or has_icon
        gap = 6 if (has_leading and text) else 0
        total_w = (self._icon_sz if has_leading else 0) + gap + text_w
        x = (self.width() - total_w) / 2.0

        if self._loading:
            iy = (self.height() - self._icon_sz) / 2.0
            arc_rect = QRectF(x + 1.0, iy + 1.0, self._icon_sz - 2.0, self._icon_sz - 2.0)
            arc_pen = QPen(fg, 2.0)
            arc_pen.setCapStyle(Qt.RoundCap)
            p.setPen(arc_pen)
            p.setBrush(Qt.NoBrush)
            start_deg, sweep_deg = self._loading_m3_arc()
            p.drawArc(arc_rect, int(start_deg * 16), int(-sweep_deg * 16))
            x += self._icon_sz + gap
        elif has_icon:
            iy = round((self.height() - self._icon_sz) / 2.0)
            self.icon().paint(p, int(round(x)), iy, self._icon_sz, self._icon_sz)
            x += self._icon_sz + gap

        if text:
            p.drawText(QRectF(x, 0, text_w + 4, self.height()), Qt.AlignVCenter | Qt.AlignLeft, text)


class _AccentCard(QFrame):
    """Antialiased filled M3 card (primary_container) unaffected by parent QSS."""

    def __init__(self, radius: float = 24.0, parent=None):
        super().__init__(parent)
        self._radius = radius
        self._bg_color = QColor("#354479")

    def set_bg_color(self, color: str | QColor):
        self._bg_color = QColor(color) if isinstance(color, str) else color
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        p.setBrush(self._bg_color)
        p.drawRoundedRect(QRectF(self.rect()), self._radius, self._radius)


class ScreenAbout(QWidget):
    """Full-page Material 3 About view."""

    devUnlocked = Signal()
    showLogsRequested = Signal()
    updateCheckFinished = Signal(str, str, str)
    updateReleaseCheckFinished = Signal(object, str)

    def __init__(self, theme, settings: dict | None = None, parent=None):
        super().__init__(parent)
        self.theme = theme
        self.settings = settings or {}
        self._hwid_tap_count = 0
        self._app_version = ""
        self._update_tag = ""
        self._update_url = ""
        self._pending_release: ReleaseInfo | None = None
        self._last_checked_channel = ""
        self._checking_updates = False
        self._info_icons: list[tuple[QLabel, str]] = []
        self._contrib_avatars = []
        self._contrib_git_buttons = []

        self.updateCheckFinished.connect(self._on_update_check_finished)
        self.updateReleaseCheckFinished.connect(self._on_release_check_finished)

        self._setup_ui()
        self.refresh_data()
        self.apply_theme(theme)

    def retranslate_ui(self):
        root_layout = self.layout()
        if root_layout is not None and hasattr(self, "scroll_area") and self.scroll_area is not None:
            root_layout.removeWidget(self.scroll_area)
            self.scroll_area.hide()
            self.scroll_area.deleteLater()
        self._info_icons = []
        self._contrib_avatars = []
        self._contrib_git_buttons = []
        self._setup_ui()
        self.refresh_data()
        self.apply_theme(self.theme)

    def _setup_ui(self):
        root_layout = self.layout()
        if root_layout is None:
            root_layout = QVBoxLayout(self)
            root_layout.setContentsMargins(0, 0, 0, 0)
            root_layout.setSpacing(0)

        self.scroll_area = M3ScrollArea(self, invert_scroll=self.settings.get("invert_scroll", False))

        content = QWidget()
        content.setObjectName("aboutContent")
        layout = QVBoxLayout(content)
        layout.setContentsMargins(16, 12, 16, 115)
        layout.setSpacing(14)

        hero_layout = QVBoxLayout()
        hero_layout.setSpacing(8)
        hero_layout.setContentsMargins(0, 6, 0, 10)

        self.avatar = BlobAvatarView(parent=self, theme=self.theme)
        hero_layout.addWidget(self.avatar, 0, Qt.AlignCenter)

        self.title_label = QLabel("Socksicle")
        self.title_label.setObjectName("aboutAppTitle")
        self.title_label.setAlignment(Qt.AlignCenter)
        self.title_label.setStyleSheet("font-size: 26px; font-weight: bold; background: transparent;")
        hero_layout.addWidget(self.title_label, 0, Qt.AlignCenter)

        self.version_btn = _MorphCopyButton(
            normal_radius=10.0,
            copied_radius=16.0,
            pad_x=14,
            pad_y=6,
            font_size=13,
            icon_size=15,
        )
        self.version_btn.setObjectName("aboutVersionBtn")
        self.version_btn.setCursor(Qt.PointingHandCursor)
        self.version_btn.setToolTip(tr("about.copy_version_tip"))
        self.version_btn.clicked.connect(self._on_version_clicked)
        self.version_label = self.version_btn
        hero_layout.addWidget(self.version_btn, 0, Qt.AlignCenter)

        layout.addLayout(hero_layout)

        self.card_info = QFrame()
        self.card_info.setObjectName("aboutCard")
        ci_layout = QVBoxLayout(self.card_info)
        ci_layout.setContentsMargins(18, 12, 18, 12)
        ci_layout.setSpacing(0)

        self.val_device_name = self._add_info_row(ci_layout, tr("about.device"), "", "device")
        self._add_divider(ci_layout, left_inset=32)

        self.val_core_engine = self._add_info_row(ci_layout, tr("about.engine"), "", "core")
        self._add_divider(ci_layout, left_inset=32)

        self.val_twscore = self._add_info_row(ci_layout, tr("about.twscore"), TWSCORE_VERSION, "twscore")
        self._add_divider(ci_layout, left_inset=32)

        self.val_os_ver = self._add_info_row(ci_layout, tr("about.os"), "", "os")

        layout.addWidget(self.card_info)

        self.card_hwid = _AccentCard(radius=24.0)
        self.card_hwid.setObjectName("aboutHwidCard")
        ch_layout = QVBoxLayout(self.card_hwid)
        ch_layout.setContentsMargins(18, 16, 18, 16)
        ch_layout.setSpacing(8)

        hwid_title_row = QHBoxLayout()
        hwid_title_row.setSpacing(8)
        self._hwid_lock_icon = QLabel()
        self._hwid_lock_icon.setFixedSize(18, 18)
        self._hwid_lock_icon.setStyleSheet("background: transparent;")
        hwid_title_row.addWidget(self._hwid_lock_icon)

        lbl_hwid_title = QLabel(tr("about.hwid_title"))
        lbl_hwid_title.setObjectName("aboutHwidTitle")
        lbl_hwid_title.setStyleSheet("font-size: 16px; font-weight: bold; background: transparent;")
        lbl_hwid_title.setCursor(Qt.PointingHandCursor)
        hwid_title_row.addWidget(lbl_hwid_title, 1)
        ch_layout.addLayout(hwid_title_row)

        lbl_hwid_hint = QLabel(tr("about.hwid_hint"))
        lbl_hwid_hint.setObjectName("aboutHwidHint")
        lbl_hwid_hint.setWordWrap(True)
        lbl_hwid_hint.setMinimumWidth(0)
        lbl_hwid_hint.setStyleSheet("font-size: 12px; margin-bottom: 4px; background: transparent;")
        ch_layout.addWidget(lbl_hwid_hint)

        hwid_row = QHBoxLayout()
        hwid_row.setSpacing(10)

        self.hwid_field = QFrame()
        self.hwid_field.setObjectName("hwidField")
        self.hwid_field.setMinimumWidth(0)
        self.hwid_field.setFixedHeight(42)
        hwid_field_layout = QHBoxLayout(self.hwid_field)
        hwid_field_layout.setContentsMargins(14, 0, 8, 0)
        hwid_field_layout.setSpacing(6)

        self.edit_hwid = _HwidField()
        self.edit_hwid.setObjectName("editHwid")
        self.edit_hwid.setMinimumWidth(0)
        from utils.font_utils import ui_font
        self.edit_hwid.setFont(ui_font(11, QFont.Bold))
        hwid_field_layout.addWidget(self.edit_hwid, 1)

        self.btn_toggle_hwid = QPushButton()
        self.btn_toggle_hwid.setObjectName("btnToggleHwid")
        self.btn_toggle_hwid.setFixedSize(28, 28)
        self.btn_toggle_hwid.setCursor(Qt.PointingHandCursor)
        self.btn_toggle_hwid.setToolTip(tr("about.toggle_hwid_tip"))
        self.btn_toggle_hwid.clicked.connect(lambda: self.edit_hwid.set_blurred(not self.edit_hwid.is_blurred()))
        self.edit_hwid.blurChanged.connect(lambda _: self._update_hwid_eye_icon())
        hwid_field_layout.addWidget(self.btn_toggle_hwid)

        hwid_row.addWidget(self.hwid_field, 1)

        self.btn_copy_hwid = _MorphCopyButton(
            tr("about.copy"),
            normal_radius=20.0,
            copied_radius=11.0,
            pad_x=15,
            pad_y=0,
            font_size=13,
            icon_size=15,
            fixed_height=40,
        )
        self.btn_copy_hwid.setObjectName("btnCopyHwid")
        self.btn_copy_hwid.setCursor(Qt.PointingHandCursor)
        self.btn_copy_hwid.clicked.connect(self._copy_hwid)
        hwid_row.addWidget(self.btn_copy_hwid)

        ch_layout.addLayout(hwid_row)
        layout.addWidget(self.card_hwid)

        lbl_hwid_title.mousePressEvent = self._on_hwid_card_clicked

        self.card_links = QFrame()
        self.card_links.setObjectName("aboutCard")
        cl_layout = QVBoxLayout(self.card_links)
        cl_layout.setContentsMargins(16, 14, 14, 14)
        cl_layout.setSpacing(12)

        issues_row = QHBoxLayout()
        issues_row.setSpacing(12)

        self._issues_icon = QLabel()
        self._issues_icon.setFixedSize(22, 22)
        self._issues_icon.setStyleSheet("background: transparent;")
        issues_row.addWidget(self._issues_icon, 0, Qt.AlignVCenter)

        issues_texts = QVBoxLayout()
        issues_texts.setSpacing(2)
        lbl_issues_title = QLabel(tr("about.issues_title"))
        lbl_issues_title.setObjectName("communityTitle")
        lbl_issues_title.setMinimumWidth(0)
        lbl_issues_title.setStyleSheet("font-size: 15px; font-weight: bold; background: transparent;")
        issues_texts.addWidget(lbl_issues_title)

        lbl_issues_sub = QLabel(tr("about.issues_sub"))
        lbl_issues_sub.setObjectName("communitySub")
        lbl_issues_sub.setWordWrap(True)
        lbl_issues_sub.setMinimumWidth(0)
        lbl_issues_sub.setStyleSheet("font-size: 12px; background: transparent;")
        issues_texts.addWidget(lbl_issues_sub)
        issues_row.addLayout(issues_texts, 1)

        self.btn_open_logs = QPushButton(tr("about.logs"))
        self.btn_open_logs.setObjectName("btnOpenLogs")
        self.btn_open_logs.setCursor(Qt.PointingHandCursor)
        self.btn_open_logs.clicked.connect(self.showLogsRequested.emit)
        issues_row.addWidget(self.btn_open_logs, 0, Qt.AlignVCenter)

        cl_layout.addLayout(issues_row)
        self._add_divider(cl_layout)

        social_row = QHBoxLayout()
        social_row.setSpacing(14)
        social_row.setAlignment(Qt.AlignCenter)

        self.btn_gh = QPushButton()
        self.btn_gh.setObjectName("btnSocial")
        self.btn_gh.setFixedSize(44, 44)
        self.btn_gh.setToolTip("GitHub: Socksicle")
        self.btn_gh.setCursor(Qt.PointingHandCursor)
        self.btn_gh.clicked.connect(lambda: webbrowser.open("https://github.com/socksicle/"))
        social_row.addWidget(self.btn_gh)

        self.btn_tg = QPushButton()
        self.btn_tg.setObjectName("btnSocial")
        self.btn_tg.setFixedSize(44, 44)
        self.btn_tg.setToolTip("Telegram: @iwtsddev")
        self.btn_tg.setCursor(Qt.PointingHandCursor)
        self.btn_tg.clicked.connect(lambda: webbrowser.open("https://t.me/iwtsddev"))
        social_row.addWidget(self.btn_tg)

        self.btn_dc = QPushButton()
        self.btn_dc.setObjectName("btnSocial")
        self.btn_dc.setFixedSize(44, 44)
        self.btn_dc.setToolTip("Discord: iwtsyddd")
        self.btn_dc.setCursor(Qt.PointingHandCursor)
        self.btn_dc.clicked.connect(lambda: webbrowser.open("https://discord.com/users/745163148369068033"))
        social_row.addWidget(self.btn_dc)

        cl_layout.addLayout(social_row)
        layout.addWidget(self.card_links)

        self.card_legal = QFrame()
        self.card_legal.setObjectName("aboutCard")
        cle_layout = QVBoxLayout(self.card_legal)
        cle_layout.setContentsMargins(18, 16, 18, 16)
        cle_layout.setSpacing(0)

        lbl_legal_title = QLabel(tr("about.legal_title"))
        lbl_legal_title.setObjectName("legalSectionTitle")
        lbl_legal_title.setStyleSheet("font-size: 16px; font-weight: bold; margin-bottom: 4px;")
        cle_layout.addWidget(lbl_legal_title)

        self.btn_licenses = self._add_legal_row(cle_layout, tr("about.legal_licenses"), "licenses")
        self._add_divider(cle_layout)
        self.btn_privacy = self._add_legal_row(cle_layout, tr("about.legal_privacy"), "privacy")
        self._add_divider(cle_layout)
        self.btn_terms = self._add_legal_row(cle_layout, tr("about.legal_terms"), "terms")

        layout.addWidget(self.card_legal)

        self.card_contrib = QFrame()
        self.card_contrib.setObjectName("aboutCard")
        cc_layout = QVBoxLayout(self.card_contrib)
        cc_layout.setContentsMargins(18, 16, 18, 16)
        cc_layout.setSpacing(14)

        lbl_contrib = QLabel(tr("about.contrib_title"))
        lbl_contrib.setObjectName("contribSectionTitle")
        lbl_contrib.setStyleSheet("font-size: 16px; font-weight: bold;")
        cc_layout.addWidget(lbl_contrib)

        for contrib in CONTRIBUTORS:
            row_layout = QHBoxLayout()
            row_layout.setSpacing(12)

            avatar = CircularAvatarView(
                initial_letter=contrib.nick[:1],
                avatar_url=contrib.avatar_url,
                cache_filename=contrib.avatar_cache,
                parent=self
            )
            self._contrib_avatars.append(avatar)
            row_layout.addWidget(avatar)

            texts = QVBoxLayout()
            texts.setSpacing(2)
            lbl_name = QLabel(contrib.nick)
            lbl_name.setStyleSheet("font-size: 15px; font-weight: bold; background: transparent;")
            lbl_role = QLabel(tr(contrib.role))
            lbl_role.setObjectName("contribRole")
            lbl_role.setStyleSheet("font-size: 12.5px; background: transparent;")
            texts.addWidget(lbl_name)
            texts.addWidget(lbl_role)
            row_layout.addLayout(texts, 1)

            btn_git = QPushButton()
            btn_git.setObjectName("btnContribGit")
            btn_git.setFixedSize(40, 40)
            btn_git.setCursor(Qt.PointingHandCursor)
            btn_git.setToolTip(f"GitHub: {contrib.nick}")
            btn_git.clicked.connect(lambda _, url=contrib.profile_url: webbrowser.open(url))
            self._contrib_git_buttons.append(btn_git)
            row_layout.addWidget(btn_git)

            cc_layout.addLayout(row_layout)

        layout.addWidget(self.card_contrib)

        self.scroll_area.setWidget(content)
        root_layout.addWidget(self.scroll_area)

    def refresh_data(self):
        """Dynamically fetch and update real system, core, version, and HWID information."""
        self.hwid_value = get_real_hwid(self.settings)
        self.edit_hwid.setText(self.hwid_value)
        self._app_version = get_real_app_version()
        if not self.version_btn.is_reverting_or_copied():
            self.version_btn.setText(_format_v(self._app_version))
            self.version_btn.updateGeometry()
        self.val_device_name.setText(get_real_device_name())
        self.val_core_engine.setText(get_real_core_engine(self.settings.get("engine") if self.settings else None))
        self.val_twscore.setText(TWSCORE_VERSION)
        self.val_os_ver.setText(get_real_os_version())
        for av in self._contrib_avatars:
            av.reload()

    def hideEvent(self, event):
        self.edit_hwid.set_blurred(True)
        super().hideEvent(event)

    def _add_info_row(self, layout: QVBoxLayout, label: str, val: str, icon_kind: str = "") -> QLabel:
        row = QHBoxLayout()
        row.setContentsMargins(0, 11, 0, 11)
        row.setSpacing(12)
        if icon_kind:
            ic_lbl = QLabel()
            ic_lbl.setFixedSize(20, 20)
            ic_lbl.setStyleSheet("background: transparent;")
            self._info_icons.append((ic_lbl, icon_kind))
            row.addWidget(ic_lbl, 0, Qt.AlignVCenter)
        l = QLabel(label)
        l.setMinimumWidth(0)
        l.setStyleSheet("font-size: 13.5px; font-weight: 600; background: transparent;")
        v = ElidedLabel(val)
        v.setObjectName("aboutMutedVal")
        v.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        v.setStyleSheet("font-size: 13px; background: transparent;")
        row.addWidget(l, 0)
        row.addWidget(v, 1)
        layout.addLayout(row)
        return v

    def _add_divider(self, layout: QVBoxLayout, left_inset: int = 0):
        div = QFrame()
        div.setFixedHeight(1)
        div.setStyleSheet("background-color: rgba(147, 143, 153, 0.16); border: none;")
        if left_inset > 0:
            wrap = QHBoxLayout()
            wrap.setContentsMargins(left_inset, 0, 0, 0)
            wrap.setSpacing(0)
            wrap.addWidget(div)
            layout.addLayout(wrap)
        else:
            layout.addWidget(div)

    def _add_legal_row(self, layout: QVBoxLayout, label: str, doc_name: str) -> QPushButton:
        btn = QPushButton(label)
        btn.setObjectName("btnLegalRow")
        btn.setFixedHeight(40)
        btn.setCursor(Qt.PointingHandCursor)
        btn.clicked.connect(lambda: self._open_legal_doc(label, doc_name))
        layout.addWidget(btn)
        return btn

    def _open_legal_doc(self, title: str, doc_name: str):
        dialog = LegalDialog(title=title, doc_name=doc_name, theme=self.theme, parent=self)
        dialog.exec()

    def _copied_label_text(self) -> str:
        return tr("about.copied").replace("✓", "").strip()

    def _open_update_dialog(self, release: ReleaseInfo):
        cur_ver = self._app_version or get_real_app_version()
        channel = normalize_update_channel(self.settings.get("update_channel", "stable"))
        dialog = UpdateDialog(
            release=release,
            current_version=cur_ver,
            channel=channel,
            theme=self.theme,
            parent=self,
        )
        dialog.exec()

    def _on_version_clicked(self):
        if self._checking_updates:
            return
        channel = normalize_update_channel(self.settings.get("update_channel", "stable"))
        if self._last_checked_channel and self._last_checked_channel != channel:
            self._pending_release = None
            self._update_url = ""
            self._update_tag = ""
            self.version_btn.set_pinned_morph(False, _format_v(self._app_version or get_real_app_version()))
        if self._pending_release is not None:
            self._open_update_dialog(self._pending_release)
            return
        if self._update_url:
            webbrowser.open(self._update_url)
            return
        self._last_checked_channel = channel
        self._checking_updates = True
        self.version_btn.set_loading(True, tr("about.checking_updates"))
        if not os.environ.get("PYTEST_CURRENT_TEST"):
            QThreadPool.globalInstance().start(_UpdateCheckJob(self, channel=channel))

    def _on_release_check_finished(self, release: ReleaseInfo | None, err: str):
        if release is None:
            self._on_update_check_finished("", "", err)
            return
        self._on_update_check_finished(release.tag_name, release.html_url, err, release=release)

    def _on_update_check_finished(self, tag: str, html_url: str, err: str, release: ReleaseInfo | None = None):
        self._checking_updates = False
        self.version_btn.set_loading(False)
        cur_ver = self._app_version or get_real_app_version()
        cur_v = _format_v(cur_ver)

        if tag and _is_newer_version(cur_ver, tag):
            self._update_tag = _format_v(tag)
            self._update_url = html_url or f"{_GITHUB_RELEASES_URL}latest"
            self.version_btn.setToolTip(tr("about.open_update_tip").format(tag=self._update_tag))
            self.version_btn.set_pinned_morph(True, f"{cur_v} → {self._update_tag}")
            if release is not None:
                self._pending_release = release
                self._open_update_dialog(release)
            return

        on_sec_c = getattr(self.theme, "on_secondary_container", "#DBE2F9")
        if err or not tag:
            self.version_btn.trigger_copied(
                copied_text=tr("about.update_error"),
                copied_icon=QIcon(),
                rest_text_fn=lambda: _format_v(self._app_version or get_real_app_version()),
                rest_icon_fn=QIcon,
            )
        else:
            self.version_btn.trigger_copied(
                copied_text=tr("about.up_to_date"),
                copied_icon=QIcon(_make_line_pixmap("check", on_sec_c, 15)),
                rest_text_fn=lambda: _format_v(self._app_version or get_real_app_version()),
                rest_icon_fn=QIcon,
            )

    def _copy_hwid(self):
        clipboard = QGuiApplication.clipboard()
        clipboard.setText(self.hwid_value)
        on_accent_hex = getattr(self.theme, "on_primary", "#381E72")
        self.btn_copy_hwid.trigger_copied(
            copied_text=self._copied_label_text(),
            copied_icon=QIcon(_make_line_pixmap("check", on_accent_hex, 16)),
            rest_text_fn=lambda: tr("about.copy"),
            rest_icon_fn=lambda: _theme_icon("copy", on_accent_hex, 16) or QIcon(),
        )

    def _update_hwid_eye_icon(self):
        on_pc = getattr(self.theme, "on_primary_container", "#DCE1FF")
        kind = "eye" if self.edit_hwid.is_blurred() else "eye_off"
        self.btn_toggle_hwid.setIcon(QIcon(_make_line_pixmap(kind, on_pc, 18)))
        self.btn_toggle_hwid.setIconSize(QSize(18, 18))

    def _on_hwid_card_clicked(self, event):
        self._hwid_tap_count += 1
        if self._hwid_tap_count >= 5:
            self._hwid_tap_count = 0
            self.devUnlocked.emit()

    def apply_theme(self, theme):
        self.theme = theme
        accent_hex = getattr(theme, "primary", "#D0BCFF")
        on_accent_hex = getattr(theme, "on_primary", "#381E72")
        primary_container = getattr(theme, "primary_container", "#354479")
        on_primary_container = getattr(theme, "on_primary_container", "#DCE1FF")
        surface_hex = getattr(theme, "surface_container", getattr(theme, "surface", "#1A1624"))
        surface_high = getattr(theme, "surface_container_high", "#241F32")
        text_hex = getattr(theme, "on_surface", "#E6E0E9")
        muted_hex = getattr(theme, "on_surface_variant", getattr(theme, "outline", "#938F99"))
        outline_hex = getattr(theme, "outline", "#938F99")
        outline_variant = getattr(theme, "outline_variant", "#44464F")
        is_dark = getattr(theme, "is_dark", True)
        hwid_field_bg = _rgba_css(on_accent_hex, 0.75) if is_dark else "rgba(255, 255, 255, 0.72)"
        hwid_field_border = _rgba_css(accent_hex, 0.16) if is_dark else "rgba(0, 0, 0, 0.08)"
        hwid_card_border = _rgba_css(accent_hex, 0.22)
        outlined_border = "rgba(147, 143, 153, 0.22)" if is_dark else "rgba(100, 96, 108, 0.22)"
        version_border = "rgba(147, 143, 153, 0.28)" if is_dark else "rgba(100, 96, 108, 0.28)"

        self.setStyleSheet(f"""
            QWidget#aboutContent {{
                background: transparent;
            }}
            QFrame#aboutCard {{
                background-color: {surface_hex};
                border-radius: 22px;
                border: 1px solid rgba(147, 143, 153, 0.14);
            }}
            QFrame#aboutHwidCard {{
                background: transparent;
                border: none;
            }}
            QFrame#aboutOutlinedCard {{
                background-color: transparent;
                border-radius: 20px;
                border: 1px solid {outlined_border};
            }}
            QLabel {{
                color: {text_hex};
            }}
            QLabel#aboutAppTitle {{
                color: {text_hex};
            }}
            QPushButton#aboutVersionBtn {{
                background-color: transparent;
                color: {muted_hex};
                border: 1px solid {version_border};
                border-radius: 10px;
                padding: 5px 14px;
                font-size: 13px;
                font-weight: 600;
                outline: none;
            }}
            QPushButton#aboutVersionBtn:hover {{
                background-color: {surface_high};
                color: {text_hex};
                border-color: {outline_hex};
            }}
            QPushButton#aboutVersionBtn:pressed {{
                background-color: {primary_container};
                color: {on_primary_container};
                border-color: {accent_hex};
            }}
            QLabel#aboutMutedVal, QLabel#communitySub, QLabel#contribRole {{
                color: {muted_hex};
            }}
            QLabel#aboutHwidTitle {{
                color: {on_primary_container};
            }}
            QLabel#aboutHwidHint {{
                color: {on_primary_container};
            }}
            QLabel#communityTitle {{
                color: {text_hex};
            }}
            QLabel#legalSectionTitle, QLabel#contribSectionTitle {{
                color: {accent_hex};
            }}
            QLineEdit#editHwid {{
                background: transparent;
                color: {on_primary_container};
                border: none;
                padding: 0;
            }}
            QFrame#hwidField {{
                background-color: {hwid_field_bg};
                border: 1px solid {hwid_field_border};
                border-radius: 12px;
            }}
            QPushButton#btnToggleHwid {{
                background: transparent;
                border: none;
                border-radius: 14px;
            }}
            QPushButton#btnToggleHwid:hover {{
                background-color: rgba(255, 255, 255, 0.12);
            }}
            QPushButton#btnSocial {{
                background-color: {surface_high};
                border: none;
                border-radius: 12px;
            }}
            QPushButton#btnSocial:hover {{
                background-color: rgba(255, 255, 255, 0.08);
            }}
            QPushButton#btnLegalRow {{
                background-color: transparent;
                color: {text_hex};
                font-size: 14px;
                font-weight: bold;
                text-align: left;
                padding: 0 4px;
                border: none;
            }}
            QPushButton#btnLegalRow:hover {{
                color: {accent_hex};
            }}
            QPushButton#btnContribGit {{
                background-color: transparent;
                border: none;
                border-radius: 20px;
            }}
            QPushButton#btnContribGit:hover {{
                background-color: rgba(255, 255, 255, 0.08);
            }}
        """)

        self.scroll_area.apply_theme(theme)
        self.avatar.apply_theme(theme)
        self.card_hwid.set_bg_color(primary_container)

        self.version_btn.configure_palette(
            normal_bg=QColor(0, 0, 0, 0),
            copied_bg=QColor(primary_container),
            normal_fg=QColor(muted_hex),
            copied_fg=QColor(on_primary_container),
            normal_border=QColor(147, 143, 153, 72) if is_dark else QColor(100, 96, 108, 72),
            copied_border=QColor(0, 0, 0, 0),
        )

        accent_q = QColor(accent_hex)
        on_accent_q = QColor(on_accent_hex)
        self.btn_copy_hwid.configure_palette(
            normal_bg=accent_q,
            copied_bg=_lerp_color(accent_q, on_accent_q, 0.12),
            normal_fg=on_accent_q,
            copied_fg=on_accent_q,
        )
        if (ic_copy := _theme_icon("copy", on_accent_hex, 16)) is not None:
            self.btn_copy_hwid.setIcon(ic_copy)
            self.btn_copy_hwid.setIconSize(QSize(16, 16))
        self.btn_open_logs.setStyleSheet(theme.get_button_style("text"))

        for ic_lbl, kind in self._info_icons:
            ic_lbl.setPixmap(_make_line_pixmap(kind, muted_hex, 20))

        self._hwid_lock_icon.setPixmap(_make_line_pixmap("lock", on_primary_container, 18))
        self._update_hwid_eye_icon()

        if (ic_help := _theme_icon("msg_help", muted_hex, 20)) is not None:
            self._issues_icon.setPixmap(ic_help.pixmap(QSize(20, 20)))

        for btn, name in ((self.btn_gh, "github"), (self.btn_tg, "telegram"), (self.btn_dc, "discord")):
            if (ic := _theme_icon(name, accent_hex, 22)) is not None:
                btn.setIcon(ic)
                btn.setIconSize(QSize(22, 22))

        for av in self._contrib_avatars:
            av.set_palette(accent_hex, on_accent_hex)

        for btn in self._contrib_git_buttons:
            if (ic := _theme_icon("github", accent_hex, 22)) is not None:
                btn.setIcon(ic)
                btn.setIconSize(QSize(22, 22))
