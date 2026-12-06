"""Centralized QSS stylesheet builder and widget role helpers.

Replaces scattered per-widget ``setStyleSheet(f"...")`` calls with dynamic
``role`` properties styled from a single theme-aware QSS pass.
"""
from PySide6.QtWidgets import QWidget


def set_role(widget: QWidget, role: str, *, repolish: bool = False) -> None:
    """Assign a QSS ``role`` property to *widget* and optionally repolish."""
    if widget.property("role") == role:
        return
    widget.setProperty("role", role)
    if repolish:
        style = widget.style()
        if style is not None:
            style.unpolish(widget)
            style.polish(widget)


def build_app_stylesheet(theme) -> str:
    """Build the centralized QSS stylesheet for *theme*."""
    surface = getattr(theme, "surface", "#141218")
    surface_container = getattr(
        theme, "surface_container", getattr(theme, "surface_container_high", "#1D1B20")
    )
    surface_high = getattr(theme, "surface_container_high", "#241F32")
    on_surface = getattr(theme, "on_surface", "#E6E0E9")
    on_surface_variant = getattr(theme, "on_surface_variant", "#CAC4D0")
    outline = getattr(theme, "outline", "#938F99")
    primary = getattr(theme, "primary", "#D0BCFF")
    warning = getattr(theme, "warning", "#FFC107")
    error = getattr(theme, "error", "#F2B8B5")

    return f"""
QWidget {{
    font-family: "Google Sans", "Segoe UI", "Noto Sans", "Liberation Sans", sans-serif;
}}

QFrame#rootContainer {{
    background-color: {surface};
    border-radius: 32px;
    border: none;
    outline: none;
}}

[role="transparent-box"] {{
    background: transparent;
    border: none;
}}

QFrame[role="header-row"] {{
    background-color: {surface};
    border-top-left-radius: 32px;
    border-top-right-radius: 32px;
    border: none;
}}

QLabel[role="header-title"] {{
    color: {on_surface};
    font-size: 24px;
    font-weight: bold;
    background: transparent;
    border: none;
    outline: none;
}}

QPushButton[role="header-close-btn"] {{
    color: {on_surface};
    background: {surface_container};
    border-radius: 19px;
    border: none;
    font-size: 13px;
    font-weight: bold;
    outline: none;
}}
QPushButton[role="header-close-btn"]:hover {{
    background: rgba(255, 80, 80, 0.25);
    color: #FF8A80;
    border: none;
}}

QLabel[role="status-idle"] {{
    color: {outline};
    font-size: 20px;
    font-weight: bold;
    background: transparent;
}}
QLabel[role="status-ok"] {{
    color: {primary};
    font-size: 20px;
    font-weight: bold;
    background: transparent;
}}
QLabel[role="status-error"] {{
    color: {error};
    font-size: 20px;
    font-weight: bold;
    background: transparent;
}}
QLabel[role="status-hint"] {{
    color: {outline};
    font-size: 12px;
    background: transparent;
}}

QFrame[role="telemetry-card"] {{
    background-color: {surface_container};
    border-radius: 20px;
    border: 1px solid rgba(255, 255, 255, 0.07);
}}
QFrame[role="telemetry-separator"] {{
    background-color: rgba(255, 255, 255, 0.082);
    border: none;
}}
QLabel[role="telemetry-label"] {{
    color: {outline};
    font-size: 9.5px;
    font-weight: bold;
    letter-spacing: 0.8px;
    background: transparent;
}}
QLabel[role="telemetry-value"] {{
    color: {on_surface};
    font-size: 14.5px;
    font-weight: bold;
    background: transparent;
}}
QLabel[role="telemetry-sub"] {{
    color: {on_surface_variant};
    font-size: 11.5px;
    background: transparent;
}}
QFrame[role="telemetry-chip"] {{
    background-color: {surface_high};
    border-radius: 10px;
    border: none;
}}
QLabel[role="telemetry-chip-icon"] {{
    font-size: 11px;
    background: transparent;
}}
QLabel[role="telemetry-chip-time"] {{
    color: {primary};
    font-size: 12px;
    font-weight: bold;
    font-family: monospace;
    background: transparent;
}}

QFrame[role="traffic-pill"] {{
    background-color: {surface_container};
    border-radius: 12px;
    border: 1px solid rgba(255, 255, 255, 0.07);
}}
QFrame[role="traffic-sep"] {{
    background-color: rgba(255, 255, 255, 0.12);
    border: none;
}}
QLabel[role="traffic-speed"] {{
    color: {on_surface};
    font-size: 12px;
    font-weight: 600;
    background: transparent;
}}

QFrame[role="active-server-card"] {{
    background-color: {surface_container};
    border-radius: 20px;
    border: 1px solid rgba(255, 255, 255, 0.125);
}}
QFrame[role="active-server-card"]:hover {{
    background-color: {surface_high};
    border: 1px solid rgba(255, 255, 255, 0.2);
}}
QLabel[role="active-server-flag"] {{
    font-size: 20px;
    background: transparent;
    padding-bottom: 2px;
}}
QLabel[role="active-server-kicker"] {{
    color: {primary};
    font-size: 10px;
    font-weight: bold;
    letter-spacing: 0.8px;
    background: transparent;
}}
QLabel[role="active-server-name"] {{
    color: {on_surface};
    font-size: 14.5px;
    font-weight: bold;
    background: transparent;
}}
QLabel[role="active-server-host"] {{
    color: {outline};
    font-size: 11px;
    background: transparent;
}}
QLabel[role="active-server-proto"] {{
    background-color: {surface_high};
    color: {on_surface_variant};
    font-size: 10px;
    font-weight: bold;
    padding: 3px 7px;
    border-radius: 10px;
    border: 1px solid rgba(255, 255, 255, 0.086);
}}
QLabel[role="ping-idle"] {{
    font-size: 12px;
    font-weight: bold;
    color: {on_surface_variant};
    background: transparent;
}}
QLabel[role="ping-good"] {{
    font-size: 12px;
    font-weight: bold;
    color: {primary};
    background: transparent;
}}
QLabel[role="ping-warn"] {{
    font-size: 12px;
    font-weight: bold;
    color: {warning};
    background: transparent;
}}
QLabel[role="ping-bad"] {{
    font-size: 12px;
    font-weight: bold;
    color: {error};
    background: transparent;
}}
"""
