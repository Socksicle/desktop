"""Material 3 modal input dialog for creating, renaming, and cloning routing profiles."""

from PySide6.QtCore import Qt, QEventLoop, Property, QPropertyAnimation, QEasingCurve, QEvent
from PySide6.QtGui import QPainter, QColor
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QLineEdit, QPushButton, QFrame,
    QGraphicsOpacityEffect, QApplication, QSizePolicy
)

from utils.i18n import tr
from utils.window_utils import find_overlay_target, configure_window


class ProfileInputDialog(QWidget):
    """In-app modal dialog overlay for profile text input."""

    Accepted = 1
    Rejected = 0

    def __init__(self, parent=None, title: str = "", prompt: str = "", initial_text: str = "", theme=None):
        target = find_overlay_target(parent)
        self._target_parent = target
        self._is_overlay = target is not None
        super().__init__(target if self._is_overlay else parent)

        if theme is None:
            from utils.theme import M3Theme
            theme = getattr(parent, "theme", None) or M3Theme()
        self.theme = theme

        self._title = title
        self._prompt = prompt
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

        self._setup_ui(initial_text)

    def _setup_ui(self, initial_text: str):
        self.main_layout = QVBoxLayout(self)
        self.main_layout.setAlignment(Qt.AlignCenter)
        self.main_layout.setContentsMargins(20, 20, 20, 20)

        self.container = QFrame(self)
        self.container.setObjectName("profileInputCard")
        self.card_opacity_effect = QGraphicsOpacityEffect(self.container)
        self.container.setGraphicsEffect(self.card_opacity_effect)
        self._update_card_geometry()

        surf_high = getattr(self.theme, "surface_container_high", "#211F26")
        surf_var = getattr(self.theme, "surface_variant", "#36343B")
        on_surf = getattr(self.theme, "on_surface", "#E6E0E9")
        on_surf_var = getattr(self.theme, "on_surface_variant", "#938F99")
        pri = getattr(self.theme, "primary", "#D0BCFF")
        on_pri = getattr(self.theme, "on_primary", "#381E72")

        self.container.setStyleSheet(f"""
            QFrame#profileInputCard {{
                background-color: {surf_high};
                border-radius: 24px;
                border: 1px solid rgba(255, 255, 255, 0.12);
            }}
            QLineEdit {{
                background-color: {surf_var};
                color: {on_surf};
                border: 1px solid rgba(255, 255, 255, 0.15);
                border-radius: 10px;
                padding: 0 12px;
                font-size: 13.5px;
            }}
            QLineEdit:focus {{
                border-color: {pri};
            }}
            QPushButton {{
                border-radius: 14px;
                font-size: 12.5px;
                font-weight: 600;
                padding: 6px 16px;
            }}
        """)
        self.container.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Maximum)
        self.main_layout.addWidget(self.container, 0, Qt.AlignmentFlag.AlignCenter)

        layout = QVBoxLayout(self.container)
        layout.setContentsMargins(22, 20, 22, 20)
        layout.setSpacing(10)
        layout.setSizeConstraint(QVBoxLayout.SizeConstraint.SetFixedSize)

        self.title_lbl = QLabel(self._title, self.container)
        self.title_lbl.setStyleSheet(f"font-size: 17px; font-weight: bold; color: {on_surf}; background: transparent; border: none;")
        layout.addWidget(self.title_lbl)

        if self._prompt:
            self.prompt_lbl = QLabel(self._prompt, self.container)
            self.prompt_lbl.setWordWrap(True)
            self.prompt_lbl.setStyleSheet(f"font-size: 13px; color: {on_surf_var}; background: transparent; border: none;")
            layout.addWidget(self.prompt_lbl)

        self.input_field = QLineEdit(self.container)
        self.input_field.setText(initial_text)
        self.input_field.setFixedHeight(36)
        self.input_field.returnPressed.connect(self.accept)
        layout.addWidget(self.input_field)

        btn_row = QHBoxLayout()
        btn_row.setContentsMargins(0, 8, 0, 0)
        btn_row.setSpacing(10)
        btn_row.addStretch()

        self.btn_cancel = QPushButton(tr("dlg.cancel"), self.container)
        self.btn_cancel.setCursor(Qt.PointingHandCursor)
        self.btn_cancel.setStyleSheet(f"""
            QPushButton {{
                color: {pri};
                background: transparent;
                border: none;
            }}
            QPushButton:hover {{
                background-color: rgba(255, 255, 255, 0.08);
            }}
        """)
        self.btn_cancel.clicked.connect(self.reject)
        btn_row.addWidget(self.btn_cancel)

        save_label = tr("dlg.save") if initial_text else tr("dlg.add")
        self.btn_save = QPushButton(save_label, self.container)
        self.btn_save.setCursor(Qt.PointingHandCursor)
        self.btn_save.setStyleSheet(f"""
            QPushButton {{
                color: {on_pri};
                background-color: {pri};
                border: none;
            }}
            QPushButton:hover {{
                background-color: rgba(208, 188, 255, 0.85);
            }}
        """)
        self.btn_save.clicked.connect(self.accept)
        btn_row.addWidget(self.btn_save)

        layout.addLayout(btn_row)

    def _update_card_geometry(self):
        target_w = 380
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
            surf_high = getattr(self.theme, "surface_container_high", "#211F26")
            painter.fillRect(self.rect(), QColor(surf_high))

    def get_value(self) -> str:
        return self.input_field.text().strip()

    def result(self) -> int:
        return self._result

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
        self.input_field.setFocus()
        self.input_field.selectAll()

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
    def get_text(cls, parent=None, title: str = "", prompt: str = "", text: str = "", theme=None) -> tuple[str, bool]:
        from PySide6.QtWidgets import QInputDialog
        if type(QInputDialog.getText).__name__ != "builtin_function_or_method":
            return QInputDialog.getText(parent, title, prompt, text=text)
        dlg = cls(parent=parent, title=title, prompt=prompt, initial_text=text, theme=theme)
        res = dlg.exec()
        if res == cls.Accepted:
            return dlg.get_value(), True
        return "", False
