"""SVG icon set for the PC client, converted from the Android drawables.

White paint is stored as ``currentColor`` so icons can be tinted to the
active theme at runtime. Only UI-chrome icons live here: server country
flags stay emoji.
"""

from collections import OrderedDict
import logging
import os
from pathlib import Path
import re

from PySide6.QtCore import QByteArray, QSize, QRectF, Qt
from PySide6.QtGui import QIcon, QPixmap, QColor, QPainter
from PySide6.QtSvg import QSvgRenderer

from utils.platform_utils import get_app_dir, get_config_dir

log = logging.getLogger(__name__)

_ICONS_DIR = get_app_dir() / "assets" / "icons"

# Rendered tinted pixmaps are tiny (a 20px icon is ~6 KB @2x) and the app
# shows only a handful of distinct icon/color/size combos, so 64 entries
# (~0.5 MB worst case) is plenty. Stale accent colors are dropped on theme
# switch via clear_cache() instead of lingering until eviction.
_PIXMAP_CACHE_MAX = 64
_pixmap_cache: OrderedDict[tuple[str, str, int], QPixmap] = OrderedDict()
_app_icon_cache: dict[tuple[str, str], QIcon] = {}





def _tinted_svg(name: str, color_hex: str) -> bytes | None:
    try:
        raw = (_ICONS_DIR / f"{name}.svg").read_bytes()
    except OSError as e:
        log.warning("Icon '%s' not found: %s", name, e)
        return None
    try:
        return raw.replace(b"currentColor", color_hex.encode("ascii"))
    except Exception as e:
        log.warning("Failed to tint icon '%s': %s", name, e)
        return None


def pixmap(name: str, color_hex: str, size: int) -> QPixmap | None:
    """Render ``name`` in ``color_hex`` at ``size`` px (with @2x for HiDPI)."""
    key = (name, color_hex, size)
    if key in _pixmap_cache:
        cached = _pixmap_cache[key]
        if cached is not None and not cached.isNull():
            _pixmap_cache.move_to_end(key)
            return cached
        else:
            del _pixmap_cache[key]

    data = _tinted_svg(name, color_hex)
    if data is None:
        return None
    try:
        renderer = QSvgRenderer(QByteArray(data))
        if not renderer.isValid():
            log.warning("Invalid SVG icon '%s'", name)
            return None
        pm = QPixmap(size * 2, size * 2)
        pm.fill(Qt.transparent)
        painter = None
        try:
            from PySide6.QtGui import QPainter

            painter = QPainter(pm)
            renderer.render(painter, QRectF(0, 0, size * 2, size * 2))
        finally:
            if painter is not None:
                painter.end()
        if pm.isNull():
            return None
        pm.setDevicePixelRatio(2.0)
        if len(_pixmap_cache) >= _PIXMAP_CACHE_MAX:
            _pixmap_cache.popitem(last=False)
        _pixmap_cache[key] = pm
        return pm
    except Exception as e:
        log.warning("Failed to render icon '%s': %s", name, e)
        return None


def icon(name: str, color_hex: str, size: int = 20) -> QIcon | None:
    """Build a QIcon for a QPushButton/QAction (1x + @2x pixmaps)."""
    pm = pixmap(name, color_hex, size)
    if pm is None or pm.isNull():
        return None
    try:
        # The pixmap carries devicePixelRatio 2.0, so QIcon stays crisp on
        # HiDPI while Qt downscales it on 1x screens.
        result = QIcon()
        result.addPixmap(pm, QIcon.Normal, QIcon.Off)
        return result
    except Exception as e:
        log.warning("Failed to build QIcon '%s': %s", name, e)
        return None


def set_button_icon(button, name: str, color_hex: str, size: int,
                    fallback_text: str = "") -> None:
    """Put a tinted SVG on a QPushButton, or ``fallback_text`` if missing."""
    try:
        ic = icon(name, color_hex, size)
        if ic is not None and not ic.isNull():
            button.setIcon(ic)
            button.setIconSize(QSize(size, size))
            button.setText("")
            return
    except Exception as e:
        log.warning("set_button_icon('%s') failed: %s", name, e)
    button.setText(fallback_text)


def set_label_icon(label, name: str, color_hex: str, size: int,
                   fallback_text: str = "") -> None:
    """Put a tinted SVG pixmap on a QLabel, or ``fallback_text`` if missing."""
    try:
        pm = pixmap(name, color_hex, size)
        if pm is not None and not pm.isNull():
            label.setPixmap(pm)
            label.setText("")
            return
    except Exception as e:
        log.warning("set_label_icon('%s') failed: %s", name, e)
    label.setPixmap(QPixmap())
    label.setText(fallback_text)


def svg_file(name: str, color_hex: str) -> str | None:
    """Path to ``name`` tinted with ``color_hex``, as a real cached file.

    Qt stylesheets can only reference SVGs by file path (no data URIs), so
    tinted variants used by ``::down-arrow`` and similar subcontrols are
    written to the user config dir once and reused.
    """
    key = f"{name}_{color_hex.lstrip('#')}"
    try:
        out_dir = get_config_dir() / "icon_cache"
        out_dir.mkdir(parents=True, exist_ok=True)
        path = out_dir / f"{key}.svg"
        if not path.is_file():
            data = _tinted_svg(name, color_hex)
            if data is None:
                return None
            tmp = path.with_name(f"{key}_{os.getpid()}.part")
            tmp.write_bytes(data)
            os.replace(tmp, path)
        return path.as_posix()
    except OSError as e:
        log.warning("Failed to cache tinted SVG '%s': %s", key, e)
        return None


def _tint_app_icon_svg(svg_text: str, primary_hex: str, container_hex: str) -> str:
    """Tint the 2-facet application icon SVG with active accent and container colors."""
    if re.search(r"(?i)#6750a4", svg_text):
        out = re.sub(r"(?i)#6750a4", primary_hex, svg_text)
        return re.sub(r"(?i)#4b3fa3", container_hex, out)
    if re.search(r"(?i)#352c83", svg_text):
        out = re.sub(r"(?i)#4b3fa3", primary_hex, svg_text)
        return re.sub(r"(?i)#352c83", container_hex, out)

    colors: list[str] = []
    for m in re.finditer(r"""(?:fill|stroke)\s*=\s*["'](#(?:[0-9a-fA-F]{3,8}))["']""", svg_text):
        c = m.group(1).lower()
        if c not in colors and c != "none":
            colors.append(c)
    out = svg_text
    if len(colors) >= 1:
        out = re.sub(re.escape(colors[0]), primary_hex, out, flags=re.IGNORECASE)
    if len(colors) >= 2:
        out = re.sub(re.escape(colors[1]), container_hex, out, flags=re.IGNORECASE)
    return out


def app_icon(theme=None, icon_path: Path | str | None = None) -> QIcon:
    """Build a multi-resolution themed QIcon tinted with the active accent color."""
    if theme is not None and hasattr(theme, "primary"):
        primary_hex = getattr(theme, "primary", "#D0BCFF")
        container_hex = getattr(theme, "primary_container", None)
    elif isinstance(theme, str) and theme.startswith("#"):
        primary_hex = theme
        container_hex = None
    elif isinstance(theme, str):
        from utils.theme import M3Theme
        t = M3Theme(preset_key=theme)
        primary_hex = getattr(t, "primary", "#D0BCFF")
        container_hex = getattr(t, "primary_container", None)
    else:
        primary_hex = "#D0BCFF"
        container_hex = "#4F378B"

    if not container_hex:
        c = QColor(primary_hex)
        container_hex = c.darker(140).name() if c.isValid() else "#4F378B"

    cache_key = (primary_hex.lower(), container_hex.lower())
    if cache_key in _app_icon_cache:
        cached = _app_icon_cache[cache_key]
        if not cached.isNull():
            return cached

    path = Path(icon_path) if icon_path else (get_app_dir() / "icon.svg")
    if not path.is_file():
        path = Path("icon.svg")
    if not path.is_file():
        return QIcon()

    from PySide6.QtGui import QGuiApplication
    if QGuiApplication.instance() is None:
        return QIcon(str(path))

    try:
        raw_text = path.read_text(encoding="utf-8")
        tinted_text = _tint_app_icon_svg(raw_text, primary_hex, container_hex)
        renderer = QSvgRenderer(QByteArray(tinted_text.encode("utf-8")))
        if not renderer.isValid():
            return QIcon(str(path))

        result = QIcon()
        for size in (16, 24, 32, 48, 64, 128, 256):
            pm = QPixmap(size, size)
            pm.fill(Qt.transparent)
            painter = QPainter(pm)
            try:
                renderer.render(painter, QRectF(0, 0, size, size))
            finally:
                painter.end()
            if not pm.isNull():
                result.addPixmap(pm)

        if not result.isNull():
            _app_icon_cache[cache_key] = result
        return result
    except Exception as e:
        log.warning("Failed to render themed app icon: %s", e)
        return QIcon(str(path))


def clear_cache() -> None:
    """Drop rendered pixmaps (theme switch, tests)."""
    _pixmap_cache.clear()
    _app_icon_cache.clear()


SUB_ICON_NAMES: tuple[str, ...] = (
    "sub_public",
    "sub_bolt",
    "sub_rocket_launch",
    "sub_shield",
    "sub_cloud",
    "sub_dns",
    "sub_lock",
    "sub_star",
    "sub_explore",
    "sub_diamond",
    "sub_satellite_alt",
    "sub_vpn_key",
    "sub_hub",
    "sub_speed",
    "sub_language",
)

_LEGACY_EMOJI_TO_ICON: dict[str, str] = {
    "🌐": "sub_public",
    "🌍": "sub_language",
    "🌎": "sub_language",
    "🌏": "sub_language",
    "⚡": "sub_bolt",
    "🚀": "sub_rocket_launch",
    "🛸": "sub_rocket_launch",
    "🛡": "sub_shield",
    "☁": "sub_cloud",
    "🖥": "sub_dns",
    "🔒": "sub_lock",
    "🕶": "sub_lock",
    "⭐": "sub_star",
    "🌟": "sub_star",
    "💫": "sub_star",
    "✨": "sub_star",
    "🧭": "sub_explore",
    "💎": "sub_diamond",
    "🔮": "sub_diamond",
    "🛰": "sub_satellite_alt",
    "🔑": "sub_vpn_key",
    "🔥": "sub_hub",
    "💥": "sub_hub",
    "🎯": "sub_speed",
}


def resolve_group_icon(raw: str | None, default: str = "sub_public") -> str:
    """Map a stored subscription/group icon (SVG name or legacy emoji) to an SVG icon name."""
    if not isinstance(raw, str):
        return default
    cleaned = raw.strip().replace("\ufe0f", "")
    if not cleaned:
        return default
    if cleaned in SUB_ICON_NAMES:
        return cleaned
    return _LEGACY_EMOJI_TO_ICON.get(cleaned, default)
