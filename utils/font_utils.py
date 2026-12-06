"""Font management and UI font helpers for Socksicle."""
import logging
from PySide6.QtGui import QFont

log = logging.getLogger("font_utils")


UI_FONT_FAMILIES = ["Google Sans", "Segoe UI", "Noto Sans", "Liberation Sans", "Arial"]


def ui_font(point_size: int | None = None, weight: QFont.Weight | int | None = None) -> QFont:
    """Return a QFont configured with the UI family stack and antialiasing."""
    font = QFont()
    font.setFamilies(UI_FONT_FAMILIES)
    if point_size is not None:
        font.setPointSize(point_size)
    if weight is not None:
        font.setWeight(QFont.Weight(weight) if isinstance(weight, int) else weight)
    font.setStyleStrategy(
        QFont.StyleStrategy(
            QFont.StyleStrategy.PreferAntialias | QFont.StyleStrategy.PreferQuality
        )
    )
    font.setHintingPreference(QFont.HintingPreference.PreferNoHinting)
    return font


def apply_app_font_smoothing(app) -> None:
    """Apply the Google Sans UI font stack and antialiased rendering globally."""
    if app is None or not hasattr(app, "font") or not hasattr(app, "setFont"):
        return
    try:
        font = QFont(app.font())
        font.setFamilies(UI_FONT_FAMILIES)
        font.setStyleStrategy(
            QFont.StyleStrategy(
                QFont.StyleStrategy.PreferAntialias | QFont.StyleStrategy.PreferQuality
            )
        )
        font.setHintingPreference(QFont.HintingPreference.PreferNoHinting)
        app.setFont(font)
    except (AttributeError, TypeError, RuntimeError) as e:
        log.debug("Could not apply font smoothing: %s", e)



