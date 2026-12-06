from PySide6.QtWidgets import (
    QApplication, QDialog, QFrame, QHBoxLayout, QLabel, QPushButton, QVBoxLayout,
)
from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QColor, QImage, QPainter, QPixmap

from utils.window_utils import configure_window, find_overlay_target
from utils.i18n import tr


def _qr_image(data: str) -> QImage:
    """Render QR modules directly to QImage, without Pillow's ImageQt bridge."""
    import qrcode

    qr = qrcode.QRCode(border=4, error_correction=qrcode.constants.ERROR_CORRECT_M)
    qr.add_data(data)
    qr.make(fit=True)
    matrix = qr.get_matrix()
    size = len(matrix)
    image = QImage(size, size, QImage.Format.Format_Grayscale8)
    image.fill(255)
    for y, row in enumerate(matrix):
        for x, dark in enumerate(row):
            if dark:
                image.setPixel(x, y, 0)
    return image


def _build_qr_overlay_dialog(theme, parent):
    """Create the modal/overlay dialog shell and inner card container."""
    target = find_overlay_target(parent)
    is_overlay = target is not None

    class _QrOverlayDialog(QDialog):
        def paintEvent(self, event):
            if is_overlay:
                painter = QPainter(self)
                painter.setRenderHint(QPainter.RenderHint.Antialiasing)
                painter.setBrush(QColor(0, 0, 0, 140))
                painter.setPen(Qt.NoPen)
                painter.drawRoundedRect(self.rect(), 32, 32)
            else:
                super().paintEvent(event)

        def mousePressEvent(self, event):
            if is_overlay and event.button() == Qt.LeftButton:
                if hasattr(self, "_card") and not self._card.geometry().contains(event.position().toPoint()):
                    self.reject()
                    event.accept()
                    return
            super().mousePressEvent(event)

    d = _QrOverlayDialog(target if is_overlay else parent)
    if is_overlay:
        d.setWindowFlags(Qt.Widget)
        d.setAttribute(Qt.WA_TranslucentBackground, True)
        d.setGeometry(target.rect())
    else:
        d.setWindowFlags(Qt.Dialog)
        configure_window(d)

    container = QFrame(d)
    d._card = container
    container.setStyleSheet(f"""
        QFrame {{
            background-color: {theme.surface_container_high};
            border-radius: 28px;
            border: 1px solid rgba(255, 255, 255, 0.12);
            outline: none;
        }}
    """)
    lay = QVBoxLayout(container)
    lay.setContentsMargins(24, 24, 24, 24)

    d_lay = QVBoxLayout(d)
    if is_overlay:
        d_lay.setAlignment(Qt.AlignCenter)
        d_lay.setContentsMargins(16, 16, 16, 16)
    else:
        d_lay.setContentsMargins(12, 12, 12, 12)
    d_lay.addWidget(container)
    return d, lay


def show_server_qr_dialog(server, theme, parent):
    """Display a centered modal / overlay QR code dialog for a server."""
    if not server:
        return

    img = _qr_image(server.key)
    d, lay = _build_qr_overlay_dialog(theme, parent)

    title = QLabel(server.name if server else tr("item.qr_title"))
    title.setStyleSheet(f"color: {theme.on_surface}; font-weight: bold; font-size: 16px; margin-bottom: 8px; border: none;")
    title.setAlignment(Qt.AlignCenter)
    lay.addWidget(title)

    lbl = QLabel()
    lbl.setPixmap(QPixmap.fromImage(img).scaled(260, 260, Qt.KeepAspectRatio, Qt.FastTransformation))
    lbl.setAlignment(Qt.AlignCenter)
    lay.addWidget(lbl)

    close_btn = QPushButton(tr("dlg.close"))
    close_btn.setFocusPolicy(Qt.NoFocus)
    close_btn.setStyleSheet(theme.get_button_style("tonal"))
    close_btn.clicked.connect(d.accept)
    lay.addWidget(close_btn)

    d.exec()


def show_lan_qr_dialog(
    uri: str,
    address_text: str,
    theme,
    parent,
    auth_enabled: bool = False,
):
    """Display a QR code dialog for importing the LAN SOCKS5 proxy on another device."""
    if not uri:
        return

    img = _qr_image(uri)
    d, lay = _build_qr_overlay_dialog(theme, parent)

    title = QLabel(tr("lan.qr_title"))
    title.setStyleSheet(f"color: {theme.on_surface}; font-weight: bold; font-size: 16px; margin-bottom: 4px; border: none;")
    title.setAlignment(Qt.AlignCenter)
    lay.addWidget(title)

    sub = QLabel(tr("lan.qr_sub_auth") if auth_enabled else tr("lan.qr_sub"))
    sub.setStyleSheet(f"color: {theme.on_surface_variant}; font-size: 12px; margin-bottom: 10px; border: none;")
    sub.setAlignment(Qt.AlignCenter)
    sub.setWordWrap(True)
    lay.addWidget(sub)

    lbl = QLabel()
    lbl.setPixmap(QPixmap.fromImage(img).scaled(240, 240, Qt.KeepAspectRatio, Qt.FastTransformation))
    lbl.setAlignment(Qt.AlignCenter)
    lay.addWidget(lbl)

    addr_lbl = QLabel(address_text)
    addr_lbl.setStyleSheet(
        f"color: {theme.primary}; font-family: Consolas, monospace; font-size: 13px; "
        f"font-weight: bold; margin-top: 8px; margin-bottom: 8px; border: none;"
    )
    addr_lbl.setAlignment(Qt.AlignCenter)
    addr_lbl.setTextInteractionFlags(Qt.TextSelectableByMouse)
    lay.addWidget(addr_lbl)

    btn_row = QHBoxLayout()
    btn_row.setSpacing(8)

    copy_btn = QPushButton(tr("lan.copy_uri"))
    copy_btn.setFocusPolicy(Qt.NoFocus)
    copy_btn.setStyleSheet(theme.get_button_style("outlined"))

    def _copy_uri():
        cb = QApplication.clipboard()
        if cb is not None:
            cb.setText(uri)
        copy_btn.setText(tr("lan.copied"))
        QTimer.singleShot(1500, lambda: copy_btn.setText(tr("lan.copy_uri")))

    copy_btn.clicked.connect(_copy_uri)
    btn_row.addWidget(copy_btn)

    close_btn = QPushButton(tr("dlg.close"))
    close_btn.setFocusPolicy(Qt.NoFocus)
    close_btn.setStyleSheet(theme.get_button_style("tonal"))
    close_btn.clicked.connect(d.accept)
    btn_row.addWidget(close_btn)

    lay.addLayout(btn_row)
    d.exec()
