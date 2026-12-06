"""Material 3 modal overlay dialog for importing routing configurations from file or clipboard."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from PySide6.QtCore import Qt, QEventLoop, Property, QPropertyAnimation, QEasingCurve, QEvent
from PySide6.QtGui import QPainter, QColor
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QLineEdit, QTextEdit,
    QPushButton, QFrame, QGraphicsOpacityEffect, QApplication, QFileDialog,
    QSizePolicy
)

from ui.file_dialog import prepare_file_dialog_theme
from ui.message_box import MessageBox
from utils.i18n import tr
from utils.routing_rules import RoutingConfigError, import_routing_rules, format_routing_error
from utils.routing_profiles import (
    import_profile_payload,
    import_all_profiles_payload,
)
from utils.window_utils import find_overlay_target, configure_window


class RoutingImportDialog(QWidget):
    """In-app modal dialog overlay for importing routing rules and profiles."""

    Accepted = 1
    Rejected = 0

    def __init__(self, parent=None, settings: dict[str, Any] | None = None, theme=None):
        target = find_overlay_target(parent)
        self._target_parent = target
        self._is_overlay = target is not None
        super().__init__(target if self._is_overlay else parent)

        self.settings = settings if settings is not None else {}
        if theme is None:
            from utils.theme import M3Theme
            theme = getattr(parent, "theme", None) or M3Theme()
        self.theme = theme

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

    def _setup_ui(self):
        self.main_layout = QVBoxLayout(self)
        self.main_layout.setAlignment(Qt.AlignCenter)
        self.main_layout.setContentsMargins(20, 20, 20, 20)

        self.container = QFrame(self)
        self.container.setObjectName("importCard")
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
            QFrame#importCard {{ background-color: {surf_high}; border-radius: 24px; border: 1px solid rgba(255, 255, 255, 0.12); }}
            QLineEdit {{ background-color: {surf_var}; color: {on_surf}; border: 1px solid rgba(255, 255, 255, 0.15); border-radius: 10px; padding: 0 10px; font-size: 12.5px; }}
            QLineEdit:focus {{ border-color: {pri}; }}
            QTextEdit {{ background-color: {surf_var}; color: {on_surf}; border: 1px solid rgba(255, 255, 255, 0.15); border-radius: 10px; padding: 8px 10px; font-family: monospace; font-size: 12px; }}
            QTextEdit:focus {{ border-color: {pri}; }}
            QPushButton {{ border-radius: 14px; font-size: 12.5px; font-weight: 600; padding: 6px 14px; }}
        """)
        self.container.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Maximum)
        self.main_layout.addWidget(self.container, 0, Qt.AlignmentFlag.AlignCenter)

        layout = QVBoxLayout(self.container)
        layout.setContentsMargins(22, 20, 22, 20)
        layout.setSpacing(10)
        layout.setSizeConstraint(QVBoxLayout.SizeConstraint.SetFixedSize)

        title_lbl = QLabel(tr("routing.import_btn"), self.container)
        title_lbl.setStyleSheet(f"font-size: 17px; font-weight: bold; color: {on_surf}; background: transparent; border: none;")
        layout.addWidget(title_lbl)

        prompt_lbl = QLabel(tr("routing.import_hint"), self.container)
        prompt_lbl.setStyleSheet(f"font-size: 12.5px; color: {on_surf_var}; background: transparent; border: none;")
        layout.addWidget(prompt_lbl)

        # File path row
        path_row = QHBoxLayout()
        path_row.setSpacing(8)

        self.path_edit = QLineEdit(self.container)
        self.path_edit.setPlaceholderText(tr("routing.import_file_placeholder"))
        self.path_edit.setFixedHeight(34)
        path_row.addWidget(self.path_edit, stretch=1)

        self.btn_browse = QPushButton(tr("routing.browse_file"), self.container)
        self.btn_browse.setFixedHeight(34)
        self.btn_browse.setCursor(Qt.PointingHandCursor)
        self.btn_browse.setStyleSheet(f"""
            QPushButton {{
                background-color: rgba(255, 255, 255, 0.08);
                color: {on_surf};
                border: 1px solid rgba(255, 255, 255, 0.12);
                border-radius: 10px;
                padding: 0 12px;
            }}
            QPushButton:hover {{
                background-color: rgba(255, 255, 255, 0.14);
            }}
        """)
        self.btn_browse.clicked.connect(self._on_browse)
        path_row.addWidget(self.btn_browse)
        layout.addLayout(path_row)

        # Or paste JSON directly
        paste_header = QHBoxLayout()
        lbl_or = QLabel(tr("routing.import_or_paste"), self.container)
        lbl_or.setStyleSheet(f"font-size: 12px; font-weight: 600; color: {on_surf_var}; background: transparent; border: none;")
        paste_header.addWidget(lbl_or)
        paste_header.addStretch()

        self.btn_paste = QPushButton(tr("routing.paste_clipboard"), self.container)
        self.btn_paste.setCursor(Qt.PointingHandCursor)
        self.btn_paste.setStyleSheet(f"""
            QPushButton {{
                color: {pri};
                background: transparent;
                border: none;
                font-size: 11.5px;
                font-weight: 600;
                padding: 2px 6px;
            }}
            QPushButton:hover {{
                text-decoration: underline;
            }}
        """)
        self.btn_paste.clicked.connect(self._on_paste_clipboard)
        paste_header.addWidget(self.btn_paste)
        layout.addLayout(paste_header)

        self.text_edit = QTextEdit(self.container)
        self.text_edit.setPlaceholderText("{\n  \"schema\": \"socksicle-routing-profile\",\n  ...\n}")
        self.text_edit.setFixedHeight(110)
        layout.addWidget(self.text_edit)

        # Bottom buttons
        btn_row = QHBoxLayout()
        btn_row.setContentsMargins(0, 6, 0, 0)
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

        self.btn_import = QPushButton(tr("routing.import_btn"), self.container)
        self.btn_import.setCursor(Qt.PointingHandCursor)
        self.btn_import.setStyleSheet(f"""
            QPushButton {{
                color: {on_pri};
                background-color: {pri};
                border: none;
            }}
            QPushButton:hover {{
                background-color: rgba(208, 188, 255, 0.85);
            }}
        """)
        self.btn_import.clicked.connect(self._on_import)
        btn_row.addWidget(self.btn_import)

        layout.addLayout(btn_row)

    def _update_card_geometry(self):
        target_w = 400
        if self._is_overlay and self._target_parent:
            pw = self._target_parent.width()
            target_w = min(target_w, max(280, pw - 40)) if pw > 0 else target_w
        self.container.setFixedWidth(target_w)
        self.container.adjustSize()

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

    def _on_browse(self):
        prepare_file_dialog_theme(self.theme)
        file_str, _ = QFileDialog.getOpenFileName(
            self,
            tr("routing.import_btn"),
            "",
            "JSON (*.json);;All files (*.*)",
        )
        if file_str:
            self.path_edit.setText(file_str)

    def _on_paste_clipboard(self):
        cb = QApplication.clipboard()
        if cb:
            txt = cb.text().strip()
            if txt:
                self.text_edit.setPlainText(txt)

    def _on_import(self):
        content = self.text_edit.toPlainText().strip()
        if not content:
            file_path_str = self.path_edit.text().strip()
            if not file_path_str:
                MessageBox.warning(self, tr("routing.import_btn"), tr("routing.import_empty_error"))
                return
            path = Path(file_path_str)
            if not path.is_file():
                MessageBox.warning(self, tr("routing.import_btn"), tr("routing.err_file_not_found").format(path=path))
                return
            try:
                content = path.read_text(encoding="utf-8")
            except OSError as e:
                MessageBox.warning(self, tr("routing.import_btn"), str(e))
                return

        try:
            raw = json.loads(content)
            if isinstance(raw, dict) and (raw.get("schema") == "socksicle-routing-bundle" or "profiles" in raw):
                import_all_profiles_payload(raw, settings=self.settings, merge=True)
            elif isinstance(raw, dict) and (raw.get("schema") == "socksicle-routing-profile" or "name" in raw):
                import_profile_payload(raw, settings=self.settings, make_active=True)
            elif isinstance(raw, (dict, list)):
                from utils.routing_rules import import_routing_payload
                from utils.routing_profiles import MAIN_SECTION_NAME, ensure_routing_profiles, sync_all_routing_rules
                rules = import_routing_payload(raw)
                ensure_routing_profiles(self.settings)
                self.settings["routing_profiles"][MAIN_SECTION_NAME] = [r.to_dict() for r in rules]
                sync_all_routing_rules(self.settings)
            else:
                raise ValueError(tr("routing.err_unsupported_format"))

            self.accept()
            parent_widget = self._target_parent or self.parent()
            MessageBox.success(parent_widget, tr("routing.import_btn"), tr("routing.import_success"))
        except (RoutingConfigError, ValueError, json.JSONDecodeError, OSError) as e:
            MessageBox.warning(self, tr("routing.import_btn"), format_routing_error(e))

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
        self.path_edit.setFocus()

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
    def import_rules(cls, parent=None, settings: dict[str, Any] | None = None, theme=None) -> bool:
        dlg = cls(parent=parent, settings=settings, theme=theme)
        return dlg.exec() == cls.Accepted
