"""Asynchronous icon extraction for programs and websites with squircle rendering.

All program and site icons are rendered as rounded squares (squircles) with
antialiased clipping, smooth scaling, and theme-adaptive backgrounds.
Favicons are fetched asynchronously in the background and cached on disk.
"""

import hashlib
import logging
import os
import sys
import urllib.request
from pathlib import Path
from typing import Any, Callable

from PySide6.QtCore import QObject, Qt, QThreadPool, QRunnable, Signal, QRectF, Slot
from PySide6.QtGui import (
    QPainter, QPixmap, QIcon, QPainterPath, QColor, QFont, QPen, QBrush, QImage
)
from PySide6.QtWidgets import QWidget, QFileIconProvider

from utils.platform_utils import get_config_dir
from utils.routing_rules import ACTION_BLOCK, ACTION_PROXY
from utils.subscription_fetch import require_public_url, open_safe_request, read_limited_body

log = logging.getLogger(__name__)

MAX_FAVICON_BYTES = 512 * 1024
_MEMORY_ICON_CACHE: dict[str, QPixmap] = {}
_INSTALLED_APPS_CACHE: list[dict] | None = None


def get_favicon_cache_dir() -> Path:
    """Return directory for cached favicons, resolving get_config_dir dynamically."""
    return get_config_dir() / "favicons"


def __getattr__(name: str):
    if name == "_FAVICON_CACHE_DIR":
        return get_favicon_cache_dir()
    raise AttributeError(f"module '{__name__}' has no attribute '{name}'")


def render_squircle_pixmap(
    source: QPixmap | QIcon | None = None,
    size: int = 40,
    radius: int | None = None,
    bg_color: str | QColor | None = None,
    border_color: str | QColor | None = None,
    fallback_text: str | None = None,
    padding: int = 5,
    fg_color: str | QColor | None = None,
) -> QPixmap:
    """Render an icon or text inside a smooth rounded square (squircle)."""
    if radius is None:
        radius = max(4, size // 4)

    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.transparent)

    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.Antialiasing, True)
    painter.setRenderHint(QPainter.SmoothPixmapTransform, True)

    rect = QRectF(0.0, 0.0, float(size), float(size))
    path = QPainterPath()
    path.addRoundedRect(rect, float(radius), float(radius))

    # 1. Background fill
    bg = QColor(bg_color) if bg_color else QColor(36, 34, 40)
    painter.fillPath(path, QBrush(bg))

    # 2. Icon or text clipping
    painter.save()
    painter.setClipPath(path)

    drawn = False
    source_pixmap = None
    if isinstance(source, QPixmap) and not source.isNull():
        source_pixmap = source
    elif isinstance(source, QIcon) and not source.isNull():
        source_pixmap = source.pixmap(size, size)

    if source_pixmap and not source_pixmap.isNull():
        content_size = max(10, size - 2 * padding)
        scaled = source_pixmap.scaled(
            content_size,
            content_size,
            Qt.KeepAspectRatio,
            Qt.SmoothTransformation,
        )
        x = (size - scaled.width()) / 2.0
        y = (size - scaled.height()) / 2.0
        painter.drawPixmap(round(x), round(y), scaled)
        drawn = True

    if not drawn and fallback_text:
        font = painter.font()
        font.setPixelSize(int(size * 0.42))
        font.setBold(True)
        painter.setFont(font)
        painter.setPen(QColor(fg_color) if fg_color else QColor(230, 224, 233))
        painter.drawText(rect, Qt.AlignCenter, fallback_text[:2].upper())

    painter.restore()

    # 3. Outer border only if explicitly provided
    if border_color:
        pen = QPen(QColor(border_color), 1.0)
        pen.setCosmetic(True)
        painter.setPen(pen)
        painter.setBrush(Qt.NoBrush)
        painter.drawPath(path)

    painter.end()
    return pixmap


class SquircleIconWidget(QWidget):
    def __init__(self, size: int = 40, radius: int | None = None, parent=None):
        super().__init__(parent)
        self._size = size
        self._radius = radius or max(4, size // 4)
        self._pixmap: QPixmap | None = None
        self.setFixedSize(self._size, self._size)

    def set_pixmap(self, pixmap: QPixmap):
        self._pixmap = pixmap
        self.update()

    def set_icon(self, source=None, fallback_text=None, bg_color=None, border_color=None, fg_color=None):
        self._pixmap = render_squircle_pixmap(
            source, self._size, self._radius, bg_color, border_color, fallback_text, fg_color=fg_color
        )
        self.update()

    def paintEvent(self, event):
        if self._pixmap:
            painter = QPainter(self)
            painter.setRenderHint(QPainter.Antialiasing, True)
            path = QPainterPath()
            path.addRoundedRect(QRectF(0.0, 0.0, float(self._size), float(self._size)), float(self._radius), float(self._radius))
            painter.setClipPath(path)
            painter.drawPixmap(0, 0, self._pixmap)


class _WorkerSignals(QObject):
    success = Signal(str, bytes)
    failure = Signal(str)


class _FaviconFetchWorker(QRunnable):
    def __init__(
        self,
        domain: str,
        cache_file: Path,
        on_success: Callable[[str, bytes], None] | None = None,
    ):
        super().__init__()
        self.domain = domain
        self.cache_file = cache_file
        self.on_success = on_success
        self.signals = _WorkerSignals()

    def run(self):
        url = f"https://{self.domain}/favicon.ico"
        headers = {"User-Agent": "Mozilla/5.0 Socksicle/1.0"}
        try:
            require_public_url(url)
            req = urllib.request.Request(url, headers=headers)
            with open_safe_request(req, timeout=2.5) as resp:
                status = getattr(resp, "status", getattr(resp, "code", 200))
                if status == 200:
                    data = read_limited_body(resp, max_bytes=MAX_FAVICON_BYTES, timeout=2.5)
                    if len(data) >= 64:
                        img = QImage()
                        if img.loadFromData(data) and not img.isNull():
                            self.cache_file.parent.mkdir(parents=True, exist_ok=True)
                            self.cache_file.write_bytes(data)
                            if self.on_success:
                                self.on_success(self.domain, data)
                            try:
                                self.signals.success.emit(self.domain, data)
                            except RuntimeError:
                                pass
                            return
        except Exception as e:
            log.debug("Favicon fetch failed for %s from %s: %s", self.domain, url, e)

        try:
            self.signals.failure.emit(self.domain)
        except RuntimeError:
            pass


class FaviconResolver(QObject):
    """Asynchronous favicon manager with disk and memory cache."""

    faviconReady = Signal(str, QPixmap)

    _instance = None

    @classmethod
    def instance(cls) -> "FaviconResolver":
        if cls._instance is None:
            cls._instance = cls()
        return cls._instance

    def __init__(self):
        super().__init__()
        self._pending: set[str] = set()
        self._pending_requests: dict[str, list[tuple[int, Any, Any, str, int | None]]] = {}
        self._active_signals: set[QObject] = set()

    def clear_cache(self):
        """Clear memory cache and pending requests (useful for tests)."""
        _MEMORY_ICON_CACHE.clear()
        self._pending.clear()
        self._pending_requests.clear()
        self._active_signals.clear()

    @Slot(str, bytes)
    def _on_fetch_success(self, domain: str, data: bytes):
        requests = self._pending_requests.pop(domain, [])
        self._pending.discard(domain)
        pm = QPixmap()
        if pm.loadFromData(data) and not pm.isNull():
            for size, bg_color, border_color, mem_key, radius in requests:
                sq = render_squircle_pixmap(pm, size=size, radius=radius, bg_color=bg_color, border_color=border_color)
                _MEMORY_ICON_CACHE[mem_key] = sq
                self.faviconReady.emit(domain, sq)

    @Slot(str)
    def _on_fetch_failure(self, domain: str):
        self._pending_requests.pop(domain, None)
        self._pending.discard(domain)

    def get_favicon(
        self,
        domain: str,
        size: int = 40,
        bg_color=None,
        border_color=None,
        rule_action: str | None = None,
        action: str | None = None,
        radius: int | None = None,
        fg_color=None,
    ) -> QPixmap:
        """Return squircle favicon immediately (cached or fallback) and fetch async if allowed."""
        effective_action = action if action is not None else rule_action
        clean = (domain or "").strip().lower()
        if clean.startswith("*."):
            clean = clean[2:]
        if "://" in clean:
            clean = clean.split("://", 1)[1]
        clean = clean.split("/", 1)[0].split("?", 1)[0].split("#", 1)[0].split(":", 1)[0].strip()

        mem_key = f"favicon:{clean}:{size}:{radius}:{bg_color}:{border_color}:{fg_color}"
        if mem_key in _MEMORY_ICON_CACHE:
            return _MEMORY_ICON_CACHE[mem_key]

        # Check disk cache
        safe_name = "".join(c if (c.isalnum() or c in ".-_") else "_" for c in clean)[:64].strip("._")
        if not safe_name:
            safe_name = "domain"
        h = hashlib.md5(clean.encode("utf-8")).hexdigest()[:12]
        cache_file = get_favicon_cache_dir() / f"{safe_name}_{h}.png"

        if cache_file.exists():
            pm = QPixmap(str(cache_file))
            if not pm.isNull():
                sq = render_squircle_pixmap(pm, size=size, radius=radius, bg_color=bg_color, border_color=border_color)
                _MEMORY_ICON_CACHE[mem_key] = sq
                return sq

        # Generate fallback squircle with initial letter
        fallback_letter = clean[0].upper() if clean else "🌐"
        fallback_pixmap = render_squircle_pixmap(
            source=None,
            size=size,
            radius=radius,
            bg_color=bg_color,
            border_color=border_color,
            fallback_text=fallback_letter,
            fg_color=fg_color,
        )

        # Do not perform unproxied or direct network requests for blocked or proxied rules
        if effective_action in (ACTION_BLOCK, ACTION_PROXY):
            return fallback_pixmap

        # Trigger async fetch if not already in progress
        if clean and "." in clean:
            if clean in self._pending:
                self._pending_requests.setdefault(clean, []).append((size, bg_color, border_color, mem_key, radius))
                return fallback_pixmap

            self._pending.add(clean)
            self._pending_requests[clean] = [(size, bg_color, border_color, mem_key, radius)]

            worker = _FaviconFetchWorker(clean, cache_file)
            signals = worker.signals
            self._active_signals.add(signals)

            def _cleanup(*_args):
                self._active_signals.discard(signals)

            signals.success.connect(self._on_fetch_success)
            signals.failure.connect(self._on_fetch_failure)
            signals.success.connect(_cleanup)
            signals.failure.connect(_cleanup)

            QThreadPool.globalInstance().start(worker)

        return fallback_pixmap


def get_installed_applications() -> list[dict]:
    """Scan and return installed desktop applications with their executable names and icons."""
    global _INSTALLED_APPS_CACHE
    if _INSTALLED_APPS_CACHE is not None:
        return _INSTALLED_APPS_CACHE

    apps: list[dict] = []
    seen_procs: set[str] = set()

    if sys.platform.startswith("linux"):
        desktop_dirs = [
            Path("/usr/share/applications"),
            Path("/usr/local/share/applications"),
            Path.home() / ".local/share/applications",
        ]
        for d in desktop_dirs:
            if not d.exists():
                continue
            for f in d.glob("*.desktop"):
                try:
                    name, exec_name, icon_name = _parse_desktop_file(f)
                    if not name or not exec_name:
                        continue
                    proc_key = exec_name.lower()
                    if proc_key in seen_procs:
                        continue
                    seen_procs.add(proc_key)

                    qicon = _resolve_linux_icon(icon_name)
                    apps.append({
                        "name": name,
                        "process": exec_name,
                        "icon": qicon,
                        "icon_name": icon_name,
                        "desktop_file": str(f),
                    })
                except Exception as e:
                    log.debug("Skipping invalid desktop file %s: %s", f, e)

    elif sys.platform.startswith("win"):
        # Scan Start Menu
        provider = QFileIconProvider()
        start_dirs = [
            Path(os.environ.get("APPDATA", "")) / "Microsoft/Windows/Start Menu/Programs",
            Path(os.environ.get("PROGRAMDATA", "")) / "Microsoft/Windows/Start Menu/Programs",
        ]
        for d in start_dirs:
            if not d.exists():
                continue
            for lnk in d.rglob("*.lnk"):
                try:
                    name = lnk.stem
                    proc_name = f"{name}.exe"
                    proc_key = proc_name.lower()
                    if proc_key in seen_procs:
                        continue
                    seen_procs.add(proc_key)
                    icon = provider.icon(QFileIconProvider.File)
                    apps.append({
                        "name": name,
                        "process": proc_name,
                        "icon": icon,
                        "icon_name": "",
                        "desktop_file": str(lnk),
                    })
                except Exception as e:
                    log.debug("Error scanning shortcut %s: %s", lnk, e)

    # Sort alphabetically by application name
    apps.sort(key=lambda a: a["name"].lower())
    _INSTALLED_APPS_CACHE = apps
    return apps


def _parse_desktop_file(path: Path) -> tuple[str, str, str]:
    name, exec_cmd, icon = "", "", ""
    is_app, no_display, in_entry = False, False, False
    try:
        lines = path.read_text(encoding="utf-8", errors="ignore").splitlines()
    except OSError:
        return "", "", ""

    for line in lines:
        line = line.strip()
        if line == "[Desktop Entry]":
            in_entry = True
            continue
        elif line.startswith("[") and in_entry:
            break
        if not in_entry or "=" not in line:
            continue

        k, v = [x.strip() for x in line.split("=", 1)]
        if k == "Type" and v == "Application":
            is_app = True
        elif k == "NoDisplay" and v.lower() == "true":
            no_display = True
        elif k == "Name" and not name:
            name = v
        elif k == "Exec" and not exec_cmd:
            cmd = v.split()[0] if v.split() else ""
            exec_cmd = Path(cmd).name
        elif k == "Icon" and not icon:
            icon = v

    return (name, exec_cmd, icon) if (is_app and not no_display) else ("", "", "")


def _resolve_linux_icon(icon_name: str) -> QIcon | None:
    if not icon_name:
        return None
    if os.path.isabs(icon_name) and os.path.exists(icon_name):
        return QIcon(icon_name)

    theme_icon = QIcon.fromTheme(icon_name)
    if not theme_icon.isNull():
        return theme_icon

    for ext in (".png", ".svg", ".xpm"):
        candidate = Path("/usr/share/pixmaps") / f"{icon_name}{ext}"
        if candidate.exists():
            return QIcon(str(candidate))
    return None


def resolve_process_icon(process_name: str, size: int = 40, bg_color=None, border_color=None) -> QPixmap:
    """Return a squircle icon for a given process or app name."""
    clean_proc = (process_name or "").strip().lower()
    if clean_proc.endswith(".exe"):
        clean_proc = clean_proc[:-4]

    mem_key = f"app:{clean_proc}:{size}:{bg_color}"
    if mem_key in _MEMORY_ICON_CACHE:
        return _MEMORY_ICON_CACHE[mem_key]

    # Look up in installed apps
    apps = get_installed_applications()
    matched_icon = None
    matched_name = clean_proc

    for a in apps:
        app_proc = a["process"].lower()
        if app_proc.endswith(".exe"):
            app_proc = app_proc[:-4]
        if clean_proc == app_proc or clean_proc == a["name"].lower():
            matched_icon = a.get("icon")
            matched_name = a["name"]
            break

    if matched_icon and not matched_icon.isNull():
        sq = render_squircle_pixmap(matched_icon, size=size, bg_color=bg_color, border_color=border_color)
    else:
        # Fallback to letter
        letter = matched_name[0].upper() if matched_name else "📦"
        sq = render_squircle_pixmap(None, size=size, bg_color=bg_color, border_color=border_color, fallback_text=letter)

    _MEMORY_ICON_CACHE[mem_key] = sq
    return sq
