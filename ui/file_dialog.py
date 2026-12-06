"""Material 3 theme styling and helpers for QFileDialog."""

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QApplication

from utils.theme import M3Theme


def get_file_dialog_style(theme) -> str:
    """Generate complete dark Material 3 stylesheet for QFileDialog and its children."""
    surf = getattr(theme, "surface", "#141218")
    surf_high = getattr(theme, "surface_container_high", "#211F26")
    surf_higher = getattr(theme, "surface_container_highest", "#2B2930")
    on_surf = getattr(theme, "on_surface", "#E6E0E9")
    on_surf_var = getattr(theme, "on_surface_variant", "#938F99")
    pri = getattr(theme, "primary", "#D0BCFF")
    return f"""
        QFileDialog, QFileDialog QWidget {{
            background-color: {surf};
            color: {on_surf};
        }}
        QFileDialog QAbstractItemView, QFileDialog QListView, QFileDialog QTreeView {{
            background-color: {surf_high};
            color: {on_surf};
            border: 1px solid rgba(255, 255, 255, 0.12);
            border-radius: 8px;
            selection-background-color: rgba(208, 188, 255, 0.25);
            selection-color: #FFFFFF;
            outline: none;
        }}
        QFileDialog QHeaderView::section {{
            background-color: {surf_higher};
            color: {on_surf};
            padding: 4px 8px;
            border: none;
            border-right: 1px solid rgba(255, 255, 255, 0.08);
            font-weight: 600;
        }}
        QFileDialog QLineEdit, QFileDialog QComboBox {{
            background-color: {surf_higher};
            color: {on_surf};
            border: 1px solid rgba(255, 255, 255, 0.15);
            border-radius: 6px;
            padding: 4px 8px;
        }}
        QFileDialog QLineEdit:focus, QFileDialog QComboBox:focus {{
            border-color: {pri};
        }}
        QFileDialog QComboBox QAbstractItemView {{
            background-color: {surf_high};
            color: {on_surf};
            selection-background-color: rgba(208, 188, 255, 0.25);
        }}
        QFileDialog QPushButton {{
            background-color: rgba(208, 188, 255, 0.15);
            color: {pri};
            border: 1px solid rgba(208, 188, 255, 0.3);
            border-radius: 8px;
            padding: 6px 16px;
            font-weight: 600;
            min-width: 64px;
        }}
        QFileDialog QPushButton:hover {{
            background-color: rgba(208, 188, 255, 0.25);
        }}
        QFileDialog QToolButton {{
            background-color: transparent;
            color: {on_surf};
            border: none;
            border-radius: 4px;
            padding: 4px;
        }}
        QFileDialog QToolButton:hover {{
            background-color: rgba(255, 255, 255, 0.08);
        }}
        QFileDialog QLabel {{
            color: {on_surf_var};
            background: transparent;
        }}
        QFileDialog QScrollBar:vertical {{
            background: transparent;
            width: 8px;
        }}
        QFileDialog QScrollBar::handle:vertical {{
            background: rgba(255, 255, 255, 0.2);
            border-radius: 4px;
            min-height: 20px;
        }}
    """


def prepare_file_dialog_theme(theme=None):
    """Apply dark palette and stylesheet for QFileDialog to QApplication."""
    app = QApplication.instance()
    if not app:
        return
    if theme is None:
        try:
            theme = M3Theme()
        except (ImportError, OSError, RuntimeError, ValueError):
            return
    surf = getattr(theme, "surface", "#141218")
    surf_high = getattr(theme, "surface_container_high", "#211F26")
    surf_higher = getattr(theme, "surface_container_highest", "#2B2930")
    on_surf = getattr(theme, "on_surface", "#E6E0E9")
    pri = getattr(theme, "primary", "#D0BCFF")

    pal = app.palette()
    pal.setColor(QPalette.Window, QColor(surf))
    pal.setColor(QPalette.WindowText, QColor(on_surf))
    pal.setColor(QPalette.Base, QColor(surf_high))
    pal.setColor(QPalette.AlternateBase, QColor(surf_higher))
    pal.setColor(QPalette.Text, QColor(on_surf))
    pal.setColor(QPalette.Button, QColor(surf_higher))
    pal.setColor(QPalette.ButtonText, QColor(on_surf))
    pal.setColor(QPalette.Highlight, QColor(pri))
    app.setPalette(pal)

    cur_css = app.styleSheet() or ""
    fd_style = get_file_dialog_style(theme)
    if "QFileDialog" not in cur_css:
        app.setStyleSheet(f"{cur_css}\n{fd_style}")
