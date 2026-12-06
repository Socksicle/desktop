"""Material 3 OTA Update dialog displaying GitHub release Markdown notes."""

from __future__ import annotations

import logging
import os
import sys
import webbrowser
from pathlib import Path

from PySide6.QtCore import Qt, QObject, QRunnable, QThreadPool, Signal
from PySide6.QtWidgets import QApplication, QLabel, QProgressBar

from ui.legal_dialog import _LegalTextEdit
from ui.message_box import ButtonRole, Icon, MessageBox, StandardButton
from utils.font_utils import ui_font
from utils.i18n import tr
from utils.platform_utils import get_app_dir
from utils.updater import (
    ReleaseInfo,
    apply_git_update,
    can_apply_git_update,
    can_apply_windows_delta,
    download_and_stage_delta,
    format_v,
    launch_windows_delta_apply_and_restart,
    normalize_update_channel,
    restart_source_app,
)

log = logging.getLogger(__name__)


class _DeltaDownloadWorker(QObject):
    progress = Signal(int, int)
    finished = Signal(object)
    failed = Signal(str)


class _DeltaDownloadJob(QRunnable):
    def __init__(self, release: ReleaseInfo, signals: _DeltaDownloadWorker):
        super().__init__()
        self._release = release
        self._signals = signals

    def run(self):
        try:
            stage_dir = download_and_stage_delta(
                self._release,
                progress_cb=lambda done, total: self._signals.progress.emit(done, total),
            )
            self._signals.finished.emit(stage_dir)
        except Exception as e:
            log.warning("OTA delta download failed: %s", e)
            self._signals.failed.emit(str(e))


class _GitUpdateJob(QRunnable):
    def __init__(self, channel: str, signals: _DeltaDownloadWorker):
        super().__init__()
        self._channel = channel
        self._signals = signals

    def run(self):
        try:
            apply_git_update(channel=self._channel)
            self._signals.finished.emit(None)
        except Exception as e:
            log.warning("Git OTA update failed: %s", e)
            self._signals.failed.emit(str(e))


class UpdateDialog(MessageBox):
    """Material 3 dialog for viewing release Markdown notes and applying OTA updates."""

    def __init__(self, release: ReleaseInfo, current_version: str, channel: str = "stable", theme=None, parent=None):
        self.release = release
        self.current_version = current_version
        self.channel = normalize_update_channel(channel)
        self._delta_supported = can_apply_windows_delta(release)
        self._git_supported = not self._delta_supported and can_apply_git_update()
        self._downloading = False
        self._worker_signals: _DeltaDownloadWorker | None = None

        new_tag = format_v(release.tag_name)
        cur_tag = format_v(current_version)
        notes_md = (release.body or "").strip() or tr("update.no_notes")

        super().__init__(
            parent=parent,
            icon=Icon.Information,
            title=tr("update.title").format(tag=new_tag),
            text=tr("update.version_line").format(current=cur_tag, latest=new_tag),
            buttons=StandardButton.NoButton,
            theme=theme,
        )

        # Replace basic informative view with _LegalTextEdit so links open in browser
        old_txt = self.txt_informative
        idx = self.card_layout.indexOf(old_txt)
        self.txt_informative = _LegalTextEdit(notes_md, self.card)
        self.txt_informative.setObjectName("msgBoxInformative")
        if idx >= 0:
            self.card_layout.replaceWidget(old_txt, self.txt_informative)
        else:
            self.card_layout.addWidget(self.txt_informative)
        old_txt.deleteLater()

        self.txt_informative.setMaximumHeight(16777215)
        self.card_layout.setStretchFactor(self.txt_informative, 1)
        self.txt_informative.setFont(ui_font(10))
        self.txt_informative.setReadOnly(True)
        self.txt_informative.setTextInteractionFlags(Qt.TextSelectableByMouse | Qt.LinksAccessibleByMouse)
        self.txt_informative.setMarkdown(notes_md)
        self.txt_informative.setVisible(True)

        self.lbl_status = QLabel("", self.card)
        self.lbl_status.setObjectName("updateStatusLabel")
        self.lbl_status.setWordWrap(True)
        self.lbl_status.setVisible(False)

        self.progress_bar = QProgressBar(self.card)
        self.progress_bar.setObjectName("updateProgressBar")
        self.progress_bar.setTextVisible(False)
        self.progress_bar.setFixedHeight(6)
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setVisible(False)

        btn_idx = self.card_layout.indexOf(self.btn_layout)
        insert_at = btn_idx if btn_idx >= 0 else self.card_layout.count()
        self.card_layout.insertWidget(insert_at, self.lbl_status)
        self.card_layout.insertWidget(insert_at + 1, self.progress_bar)

        self._btn_later = self.addButton(tr("update.btn_later"), ButtonRole.RejectRole)
        action_label = tr("update.btn_install") if (self._delta_supported or self._git_supported) else tr("update.btn_download")
        self._btn_update = self.addButton(action_label, ButtonRole.AcceptRole)
        self.setDefaultButton(self._btn_update)

        if self._is_overlay:
            self._update_card_geometry()
        else:
            self.setMinimumSize(440, 420)
            self.setMaximumSize(850, 950)
            self.resize(540, 620)

        self._style_update_view(self.theme)

    def _update_geometry(self):
        self._update_card_geometry()

    def _update_card_geometry(self):
        if self._is_overlay:
            if self._target_parent:
                pw = self._target_parent.width()
                ph = self._target_parent.height()
                target_w = max(360, min(pw - 32, 700))
                target_h = max(380, min(ph - 40, 760))
                self.card.setFixedSize(target_w, target_h)
            else:
                self.card.setFixedSize(480, 560)
        else:
            self.setMinimumSize(440, 420)
            self.setMaximumSize(850, 950)

    def _style_update_view(self, theme):
        if not theme:
            return
        surface_low = getattr(theme, "surface_container_lowest", "#0F0D13")
        surface_high = getattr(theme, "surface_container_highest", "#36343B")
        text_hex = getattr(theme, "on_surface", "#E6E0E9")
        variant_hex = getattr(theme, "on_surface_variant", "#CAC4D0")
        accent_hex = getattr(theme, "primary", "#D0BCFF")
        on_accent_hex = getattr(theme, "on_primary", "#381E72")

        self.txt_informative.document().setDefaultStyleSheet(
            f"a {{ color: {accent_hex}; text-decoration: none; }} "
            f"h1, h2, h3 {{ color: {accent_hex}; }} "
            f"code {{ background-color: {surface_high}; padding: 1px 4px; border-radius: 4px; }}"
        )
        self.txt_informative.setStyleSheet(f"""
            QTextEdit#msgBoxInformative {{
                background-color: {surface_low};
                color: {text_hex};
                border: 1px solid rgba(255, 255, 255, 0.08);
                border-radius: 16px;
                padding: 14px 18px;
                selection-background-color: {accent_hex};
                selection-color: {on_accent_hex};
            }}
            QTextEdit#msgBoxInformative QScrollBar:vertical {{
                background: transparent;
                width: 6px;
                margin: 6px 2px 6px 0;
            }}
            QTextEdit#msgBoxInformative QScrollBar::handle:vertical {{
                background: rgba(255, 255, 255, 0.2);
                border-radius: 3px;
                min-height: 24px;
            }}
            QTextEdit#msgBoxInformative QScrollBar::handle:vertical:hover {{
                background: rgba(255, 255, 255, 0.35);
            }}
            QTextEdit#msgBoxInformative QScrollBar::add-line:vertical,
            QTextEdit#msgBoxInformative QScrollBar::sub-line:vertical {{
                height: 0px;
            }}
            QTextEdit#msgBoxInformative QScrollBar::add-page:vertical,
            QTextEdit#msgBoxInformative QScrollBar::sub-page:vertical {{
                background: transparent;
            }}
        """)
        if hasattr(self, "lbl_status"):
            self.lbl_status.setStyleSheet(f"color: {variant_hex}; font-size: 12px;")
        if hasattr(self, "progress_bar"):
            self.progress_bar.setStyleSheet(f"""
                QProgressBar#updateProgressBar {{
                    background-color: {surface_high};
                    border: none;
                    border-radius: 3px;
                }}
                QProgressBar#updateProgressBar::chunk {{
                    background-color: {accent_hex};
                    border-radius: 3px;
                }}
            """)

    def apply_theme(self, theme):
        super().apply_theme(theme)
        self._style_update_view(theme)

    def _on_button_clicked(self, btn):
        if btn is self._btn_update:
            if not (self._delta_supported or self._git_supported):
                webbrowser.open(self.release.html_url)
                super()._on_button_clicked(btn)
                return
            if not self._downloading:
                if self._delta_supported:
                    self._start_delta_update()
                else:
                    self._start_git_update()
            return
        if self._downloading:
            return
        super()._on_button_clicked(btn)

    def _on_close_clicked(self):
        if self._downloading:
            return
        super()._on_close_clicked()

    def _start_git_update(self):
        self._downloading = True
        self._btn_update.setEnabled(False)
        self._btn_later.setEnabled(False)
        self.btn_close_x.setEnabled(False)
        self.lbl_status.setText(tr("update.verifying"))
        self.lbl_status.setVisible(True)
        self.progress_bar.setRange(0, 0)
        self.progress_bar.setVisible(True)

        signals = _DeltaDownloadWorker()
        signals.finished.connect(self._on_download_finished)
        signals.failed.connect(self._on_download_failed)
        self._worker_signals = signals

        if not os.environ.get("PYTEST_CURRENT_TEST"):
            QThreadPool.globalInstance().start(_GitUpdateJob(self.channel, signals))

    def _start_delta_update(self):
        self._downloading = True
        self._btn_update.setEnabled(False)
        self._btn_later.setEnabled(False)
        self.btn_close_x.setEnabled(False)
        self.lbl_status.setText(tr("update.downloading").format(pct=0))
        self.lbl_status.setVisible(True)
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.progress_bar.setVisible(True)

        signals = _DeltaDownloadWorker()
        signals.progress.connect(self._on_download_progress)
        signals.finished.connect(self._on_download_finished)
        signals.failed.connect(self._on_download_failed)
        self._worker_signals = signals

        if not os.environ.get("PYTEST_CURRENT_TEST"):
            QThreadPool.globalInstance().start(_DeltaDownloadJob(self.release, signals))

    def _on_download_progress(self, downloaded: int, total: int):
        if total > 0:
            pct = max(0, min(100, int(downloaded * 100 / total)))
            self.progress_bar.setRange(0, 100)
            self.progress_bar.setValue(pct)
            self.lbl_status.setText(tr("update.downloading").format(pct=pct))
        else:
            self.progress_bar.setRange(0, 0)
            self.lbl_status.setText(tr("update.verifying"))

    def _on_download_finished(self, stage_dir: Path | None):
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(100)
        self.lbl_status.setText(tr("update.applying"))
        try:
            if stage_dir is None:
                restart_source_app(app_dir=get_app_dir())
            else:
                launch_windows_delta_apply_and_restart(
                    stage_dir=stage_dir,
                    app_dir=get_app_dir(),
                    exe_path=Path(sys.executable),
                )
        except Exception as e:
            self._on_download_failed(str(e))
            return

        app = QApplication.instance()
        if app is not None:
            app.quit()

    def _on_download_failed(self, error: str):
        self._downloading = False
        self._btn_update.setEnabled(True)
        self._btn_later.setEnabled(True)
        self.btn_close_x.setEnabled(True)
        self.progress_bar.setVisible(False)
        self.lbl_status.setText(tr("update.failed").format(error=error))
