"""Material 3 modal color picker dialog for selecting custom theme seed colors."""

from PySide6.QtCore import Qt, QEventLoop, Property, QPropertyAnimation, QEasingCurve, QEvent, Signal
from PySide6.QtGui import QPainter, QPainterPath, QColor, QLinearGradient, QPen
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QLineEdit, QPushButton, QFrame,
    QGraphicsOpacityEffect, QSizePolicy, QColorDialog
)

from utils.i18n import tr
from utils.window_utils import find_overlay_target, configure_window


class _SVPlane(QWidget):
    """2D Saturation-Value picker plane for HSV color selection."""

    changed = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._hue = 0
        self._sat = 1.0
        self._val = 1.0
        self.setFixedHeight(180)
        self.setCursor(Qt.CrossCursor)

    def set_hsv(self, hue: int, sat: float, val: float):
        self._hue = max(0, min(359, int(hue)))
        self._sat = max(0.0, min(1.0, float(sat)))
        self._val = max(0.0, min(1.0, float(val)))
        self.update()

    def set_hue(self, hue: int):
        self._hue = max(0, min(359, int(hue)))
        self.update()

    def hsv(self) -> tuple[int, float, float]:
        return self._hue, self._sat, self._val

    def _update_from_pos(self, pos):
        w = max(1, self.width() - 1)
        h = max(1, self.height() - 1)
        self._sat = max(0.0, min(1.0, pos.x() / w))
        self._val = max(0.0, min(1.0, 1.0 - (pos.y() / h)))
        self.update()
        self.changed.emit()

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self._update_from_pos(event.position())
            event.accept()

    def mouseMoveEvent(self, event):
        if event.buttons() & Qt.LeftButton:
            self._update_from_pos(event.position())
            event.accept()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = self.rect().adjusted(1, 1, -1, -1)

        clip = QPainterPath()
        clip.addRoundedRect(rect, 14, 14)
        painter.setClipPath(clip)

        pure_hue = QColor.fromHsv(self._hue, 255, 255)
        grad_x = QLinearGradient(rect.left(), 0, rect.right(), 0)
        grad_x.setColorAt(0.0, QColor(255, 255, 255))
        grad_x.setColorAt(1.0, pure_hue)
        painter.fillRect(rect, grad_x)

        grad_y = QLinearGradient(0, rect.top(), 0, rect.bottom())
        grad_y.setColorAt(0.0, QColor(0, 0, 0, 0))
        grad_y.setColorAt(1.0, QColor(0, 0, 0, 255))
        painter.fillRect(rect, grad_y)

        painter.setClipping(False)
        painter.setPen(QPen(QColor(255, 255, 255, 36), 1.0))
        painter.setBrush(Qt.NoBrush)
        painter.drawRoundedRect(rect, 14, 14)

        cx = rect.left() + self._sat * rect.width()
        cy = rect.top() + (1.0 - self._val) * rect.height()
        painter.setPen(QPen(QColor(0, 0, 0, 160), 2.5))
        painter.drawEllipse(int(cx - 7), int(cy - 7), 14, 14)
        painter.setPen(QPen(QColor(255, 255, 255), 2.0))
        painter.drawEllipse(int(cx - 6), int(cy - 6), 12, 12)


class _HueBar(QWidget):
    """Horizontal rainbow hue slider (0..359)."""

    hueChanged = Signal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._hue = 0
        self.setFixedHeight(20)
        self.setCursor(Qt.PointingHandCursor)

    def set_hue(self, hue: int):
        self._hue = max(0, min(359, int(hue)))
        self.update()

    def _update_from_pos(self, pos):
        w = max(1, self.width() - 16)
        ratio = max(0.0, min(1.0, (pos.x() - 8) / w))
        new_hue = int(round(ratio * 359))
        if new_hue != self._hue:
            self._hue = new_hue
            self.update()
            self.hueChanged.emit(self._hue)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self._update_from_pos(event.position())
            event.accept()

    def mouseMoveEvent(self, event):
        if event.buttons() & Qt.LeftButton:
            self._update_from_pos(event.position())
            event.accept()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        bar_rect = self.rect().adjusted(8, 4, -8, -4)

        grad = QLinearGradient(bar_rect.left(), 0, bar_rect.right(), 0)
        stops = (
            (0.0, "#FF0000"),
            (1.0 / 6.0, "#FFFF00"),
            (2.0 / 6.0, "#00FF00"),
            (3.0 / 6.0, "#00FFFF"),
            (4.0 / 6.0, "#0000FF"),
            (5.0 / 6.0, "#FF00FF"),
            (1.0, "#FF0000"),
        )
        for pos, color in stops:
            grad.setColorAt(pos, QColor(color))

        painter.setPen(Qt.NoPen)
        painter.setBrush(grad)
        painter.drawRoundedRect(bar_rect, 6, 6)

        cx = bar_rect.left() + (self._hue / 359.0) * bar_rect.width()
        cy = self.height() / 2.0
        thumb_color = QColor.fromHsv(self._hue, 255, 255)
        painter.setPen(QPen(QColor(255, 255, 255), 2.5))
        painter.setBrush(thumb_color)
        painter.drawEllipse(int(cx - 8), int(cy - 8), 16, 16)


class ColorPickerDialog(QWidget):
    """In-app Material 3 modal dialog for choosing a custom accent color."""

    Accepted = 1
    Rejected = 0

    def __init__(self, initial_color: QColor | None = None, parent=None, title: str = "", theme=None):
        target = find_overlay_target(parent)
        self._target_parent = target
        self._is_overlay = target is not None
        super().__init__(target if self._is_overlay else parent)

        if theme is None:
            from utils.theme import M3Theme
            theme = getattr(parent, "theme", None) or M3Theme()
        self.theme = theme

        self._title = title or tr("opt.theme.custom")
        self._color = QColor(initial_color) if (initial_color and initial_color.isValid()) else QColor("#D0BCFF")
        self._result = self.Rejected
        self._loop: QEventLoop | None = None
        self._dialog_progress = 0.0
        self._is_finishing = False

        if self._is_overlay:
            self.setWindowFlags(Qt.Widget)
            self.setAttribute(Qt.WA_TranslucentBackground, True)
            if self._target_parent:
                self.setGeometry(self._target_parent.rect())
                self._target_parent.installEventFilter(self)
        else:
            self.setWindowFlags(Qt.Dialog)
            self.setAttribute(Qt.WA_TranslucentBackground, False)
            configure_window(self)

        self._anim = QPropertyAnimation(self, b"dialog_progress")
        self._anim.setDuration(180)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)

        self._setup_ui()
        self._set_color(self._color, sync_hex=True)

    def _setup_ui(self):
        self.main_layout = QVBoxLayout(self)
        self.main_layout.setAlignment(Qt.AlignCenter)
        self.main_layout.setContentsMargins(20, 20, 20, 20)

        self.container = QFrame(self)
        self.container.setObjectName("colorPickerCard")
        self.card_opacity_effect = QGraphicsOpacityEffect(self.container)
        self.container.setGraphicsEffect(self.card_opacity_effect)
        self._update_card_geometry()

        surf_high = getattr(self.theme, "surface_container_high", "#2B2930")
        surf_var = getattr(self.theme, "surface_container_highest", "#36343B")
        on_surf = getattr(self.theme, "on_surface", "#E6E0E9")
        pri = getattr(self.theme, "primary", "#D0BCFF")
        outline_var = getattr(self.theme, "outline_variant", "#49454F")

        self.container.setStyleSheet(f"""
            QFrame#colorPickerCard {{
                background-color: {surf_high};
                border-radius: 24px;
                border: 1px solid {outline_var};
            }}
            QLineEdit {{
                background-color: {surf_var};
                color: {on_surf};
                border: 1px solid {outline_var};
                border-radius: 12px;
                padding: 0 12px;
                font-size: 13.5px;
                font-family: monospace;
            }}
            QLineEdit:focus {{
                border-color: {pri};
            }}
        """)
        self.container.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Maximum)
        self.main_layout.addWidget(self.container, 0, Qt.AlignmentFlag.AlignCenter)

        layout = QVBoxLayout(self.container)
        layout.setContentsMargins(22, 20, 22, 20)
        layout.setSpacing(14)
        layout.setSizeConstraint(QVBoxLayout.SizeConstraint.SetFixedSize)

        self.title_lbl = QLabel(self._title, self.container)
        self.title_lbl.setStyleSheet(
            f"font-size: 17px; font-weight: bold; color: {on_surf}; background: transparent; border: none;"
        )
        layout.addWidget(self.title_lbl)

        self.sv_plane = _SVPlane(self.container)
        self.sv_plane.changed.connect(self._on_sv_changed)
        layout.addWidget(self.sv_plane)

        self.hue_bar = _HueBar(self.container)
        self.hue_bar.hueChanged.connect(self._on_hue_changed)
        layout.addWidget(self.hue_bar)

        hex_row = QHBoxLayout()
        hex_row.setSpacing(10)

        self.preview_swatch = QFrame(self.container)
        self.preview_swatch.setFixedSize(40, 40)
        hex_row.addWidget(self.preview_swatch)

        self.hex_input = QLineEdit(self.container)
        self.hex_input.setFixedHeight(40)
        self.hex_input.setMaxLength(7)
        self.hex_input.setPlaceholderText("#RRGGBB")
        self.hex_input.textEdited.connect(self._on_hex_edited)
        self.hex_input.returnPressed.connect(self.accept)
        hex_row.addWidget(self.hex_input, 1)

        layout.addLayout(hex_row)

        btn_row = QHBoxLayout()
        btn_row.setContentsMargins(0, 4, 0, 0)
        btn_row.setSpacing(10)
        btn_row.addStretch()

        self.btn_cancel = QPushButton(tr("dlg.cancel"), self.container)
        self.btn_cancel.setCursor(Qt.PointingHandCursor)
        self.btn_cancel.setStyleSheet(self.theme.get_button_style("text"))
        self.btn_cancel.clicked.connect(self.reject)
        btn_row.addWidget(self.btn_cancel)

        self.btn_save = QPushButton(tr("dlg.save"), self.container)
        self.btn_save.setCursor(Qt.PointingHandCursor)
        self.btn_save.setStyleSheet(self.theme.get_button_style("filled"))
        self.btn_save.clicked.connect(self.accept)
        btn_row.addWidget(self.btn_save)

        layout.addLayout(btn_row)

    def _set_color(self, color: QColor, sync_hex: bool = True):
        self._color = QColor(color)
        h = max(0, color.hsvHue())
        s = color.hsvSaturationF()
        v = color.valueF()
        self.hue_bar.set_hue(h)
        self.sv_plane.set_hsv(h, s, v)
        self._update_preview(sync_hex=sync_hex)

    def _update_preview(self, sync_hex: bool = True):
        outline_var = getattr(self.theme, "outline_variant", "#49454F")
        self.preview_swatch.setStyleSheet(
            f"background-color: {self._color.name()}; border-radius: 12px; border: 1px solid {outline_var};"
        )
        if sync_hex:
            self.hex_input.setText(self._color.name().upper())

    def _on_hue_changed(self, hue: int):
        self.sv_plane.set_hue(hue)
        h, s, v = self.sv_plane.hsv()
        self._color = QColor.fromHsvF(h / 360.0, s, v)
        self._update_preview(sync_hex=True)

    def _on_sv_changed(self):
        h, s, v = self.sv_plane.hsv()
        self._color = QColor.fromHsvF(h / 360.0, s, v)
        self._update_preview(sync_hex=True)

    def _on_hex_edited(self, text: str):
        raw = text.strip()
        if not raw.startswith("#"):
            raw = f"#{raw}"
        if len(raw) == 7:
            cand = QColor(raw)
            if cand.isValid():
                self._set_color(cand, sync_hex=False)

    def _update_card_geometry(self):
        target_w = 360
        if self._is_overlay and self._target_parent:
            pw = self._target_parent.width()
            target_w = min(target_w, max(260, pw - 40)) if pw > 0 else target_w
        self.container.setFixedWidth(target_w)

    def get_dialog_progress(self) -> float:
        return self._dialog_progress

    def set_dialog_progress(self, val: float):
        self._dialog_progress = max(0.0, min(1.0, float(val)))
        if hasattr(self, "card_opacity_effect"):
            self.card_opacity_effect.setOpacity(self._dialog_progress)
        self.update()

    dialog_progress = Property(float, get_dialog_progress, set_dialog_progress)

    def eventFilter(self, watched, event):
        target = getattr(self, "_target_parent", None)
        if self._is_overlay and target is not None and watched == target and event.type() in (QEvent.Type.Resize, QEvent.Type.Move):
            self.setGeometry(target.rect())
            self._update_card_geometry()
        return super().eventFilter(watched, event)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton and self._is_overlay:
            if not self.container.geometry().contains(event.position().toPoint()):
                self.reject()
                event.accept()
                return
        super().mousePressEvent(event)

    def keyPressEvent(self, event):
        if event.key() == Qt.Key_Escape:
            self.reject()
            event.accept()
            return
        super().keyPressEvent(event)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        if self._is_overlay:
            alpha = int(140 * self._dialog_progress)
            if alpha > 0:
                painter.setBrush(QColor(0, 0, 0, alpha))
                painter.setPen(Qt.NoPen)
                painter.drawRoundedRect(self.rect(), 32, 32)
        else:
            surf_high = getattr(self.theme, "surface_container_high", "#2B2930")
            painter.fillRect(self.rect(), QColor(surf_high))

    def selected_color(self) -> QColor:
        return QColor(self._color)

    def accept(self):
        self._result = self.Accepted
        self._finish()

    def reject(self):
        self._result = self.Rejected
        self._finish()

    def _finish(self, animate: bool = True):
        if getattr(self, "_is_finishing", False):
            return
        self._is_finishing = True

        def _cleanup():
            if self._is_overlay and self._target_parent:
                try:
                    self._target_parent.removeEventFilter(self)
                except (RuntimeError, AttributeError):
                    pass
            self.hide()
            if self._loop and self._loop.isRunning():
                self._loop.quit()

        if animate and self.isVisible() and self._dialog_progress > 0.05:
            self._anim.stop()
            self._anim.setDuration(140)
            self._anim.setEasingCurve(QEasingCurve.Type.InCubic)
            self._anim.setStartValue(self._dialog_progress)
            self._anim.setEndValue(0.0)
            self._anim.finished.connect(_cleanup)
            self._anim.start()
        else:
            _cleanup()

    def exec(self) -> int:
        if self._is_overlay and self._target_parent:
            self.setGeometry(self._target_parent.rect())
            self._update_card_geometry()
        self.set_dialog_progress(0.0)
        self.show()
        self.raise_()

        self._anim.stop()
        self._anim.setDuration(180)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._anim.setStartValue(0.0)
        self._anim.setEndValue(1.0)
        self._anim.start()

        self._loop = QEventLoop()
        self._loop.exec()
        return self._result

    @classmethod
    def get_color(cls, initial: QColor | None = None, parent=None, title: str = "", theme=None) -> QColor:
        if type(QColorDialog.getColor).__name__ != "builtin_function_or_method":
            return QColorDialog.getColor(initial, parent, title)
        dlg = cls(initial_color=initial, parent=parent, title=title, theme=theme)
        if dlg.exec() == cls.Accepted:
            return dlg.selected_color()
        return QColor()
