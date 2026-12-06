#!/usr/bin/env python3
"""Application entry point for Socksicle (Windows and Linux).

The shared startup flow lives here; platform-specific behaviour is delegated
to :mod:`utils.startup_utils`, which no-ops on every platform where a
Windows-only feature does not apply.
"""
import argparse
import logging
import os
import sys

from utils.startup_utils import (  # noqa: E402
    acquire_single_instance_lock,
    apply_high_dpi_policy,
    apply_language_from_settings,
    configure_pixmap_cache,
    desktop_file_name,
    find_usable_backend,
    initialize,
    install_native_handlers,
    notify_running_instance,
    setup_single_instance_server,
    show_already_running,
    show_backend_missing,
)
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication, QSystemTrayIcon
from PySide6.QtGui import QIcon

from ui.main_window import RoundedWindow
from utils.platform_utils import elevate_restart, get_app_dir, is_admin, is_windows


def _apply_platform_style(app):
    """Pin Fusion + M3 dark palette on non-Windows; style QToolTip globally."""
    try:
        from utils.theme import M3Theme

        theme = M3Theme()
        app.setStyleSheet(theme.get_tooltip_style())

        if sys.platform == "win32":
            return

        from PySide6.QtGui import QColor, QPalette

        palette = QPalette()
        roles = {
            QPalette.ColorRole.Window: theme.surface,
            QPalette.ColorRole.WindowText: theme.on_surface,
            QPalette.ColorRole.Base: theme.surface_container_highest,
            QPalette.ColorRole.AlternateBase: theme.surface_container,
            QPalette.ColorRole.ToolTipBase: theme.surface_container_highest,
            QPalette.ColorRole.ToolTipText: theme.on_surface,
            QPalette.ColorRole.Text: theme.on_surface,
            QPalette.ColorRole.Button: theme.surface_container_high,
            QPalette.ColorRole.ButtonText: theme.on_surface,
            QPalette.ColorRole.BrightText: theme.error,
            QPalette.ColorRole.Highlight: theme.primary,
            QPalette.ColorRole.HighlightedText: theme.on_primary,
            QPalette.ColorRole.Link: theme.primary,
            QPalette.ColorRole.PlaceholderText: theme.on_surface_variant,
        }
        for group in (QPalette.ColorGroup.Active, QPalette.ColorGroup.Inactive,
                      QPalette.ColorGroup.Disabled):
            for role, color in roles.items():
                palette.setColor(group, role, QColor(color))
        app.setStyle("Fusion")
        app.setPalette(palette)
    except (AttributeError, TypeError, RuntimeError, ValueError) as e:
        logging.getLogger(__name__).debug("Platform style fallback skipped: %s", e)


def parse_args(argv=None):
    """Parse command line arguments for Socksicle."""
    parser = argparse.ArgumentParser(description="Socksicle Proxy Client")
    parser.add_argument(
        "-m", "--minimized",
        action="store_true",
        help="Start application minimized to system tray",
    )
    parser.add_argument(
        "--debug",
        action="store_true",
        help="Run with debug logging and bypass single-instance/core cleanup checks",
    )
    parser.add_argument(
        "--restarted",
        action="store_true",
        help="Internal flag indicating application was restarted with elevation",
    )
    args, _ = parser.parse_known_args(argv if argv is not None else sys.argv[1:])
    return args


def main(argv=None):
    if sys.stdout is None:
        try:
            sys.stdout = open(os.devnull, "w", encoding="utf-8")
        except OSError:
            pass
    if sys.stderr is None:
        try:
            sys.stderr = open(os.devnull, "w", encoding="utf-8")
        except OSError:
            pass
    args = parse_args(argv)
    if args.debug:
        from utils.engines import singbox_config
        singbox_config.set_debug_logs(True)
    initialize()
    apply_high_dpi_policy()

    if is_windows() and not args.restarted and not is_admin():
        try:
            from utils.startup_utils import _read_settings_file
            if bool(_read_settings_file().get("run_as_admin", False)):
                elevate_restart()
        except (OSError, ValueError) as e:
            logging.getLogger("startup").debug("Run-as-admin check skipped: %s", e)

    # Single-instance guard: refuse a second instance before it can race on
    # local port binds, PID markers, or settings.json writes.
    # Bypassed in --debug mode so UI changes can be tested alongside a live VPN.
    if args.debug:
        instance_lock = None
    else:
        lock_timeout_ms = 2000 if getattr(args, "restarted", False) else 0
        instance_lock = acquire_single_instance_lock(timeout_ms=lock_timeout_ms)

    app = QApplication(sys.argv)
    app.setApplicationName("Socksicle")
    app.setDesktopFileName(desktop_file_name())

    if args.debug:
        single_instance_server = None
    else:
        if instance_lock is None:
            if not args.minimized and notify_running_instance():
                logging.getLogger("startup").info("Existing instance notified to activate; exiting.")
                sys.exit(0)
            if args.minimized:
                sys.exit(0)
            apply_language_from_settings()
            show_already_running()
            sys.exit(0)
        app._instance_lock = instance_lock  # holds the lock until process exit
        single_instance_server = setup_single_instance_server(app)

    configure_pixmap_cache()
    _apply_platform_style(app)
    from utils.font_utils import apply_app_font_smoothing
    apply_app_font_smoothing(app)

    icon_path = get_app_dir() / "icon.svg"
    if icon_path.exists():
        try:
            from utils.icons import app_icon
            from utils.theme import M3Theme
            ic = app_icon(M3Theme(), icon_path=icon_path)
            app.setWindowIcon(ic if (ic is not None and not getattr(ic, "isNull", lambda: False)()) else QIcon(str(icon_path)))
        except (ImportError, OSError, RuntimeError, ValueError, TypeError) as e:
            logging.getLogger("startup").debug("Failed to apply themed app icon, falling back: %s", e)
            app.setWindowIcon(QIcon(str(icon_path)))

    if find_usable_backend() is None:
        show_backend_missing()
        sys.exit(1)

    if not args.debug:
        from utils.engines.engine_manager import cleanup_stale_core_processes
        cleanup_stale_core_processes()

    window = RoundedWindow()
    install_native_handlers(app, window)

    if single_instance_server is not None:
        try:
            single_instance_server.activated.connect(window.show_and_activate)
            if single_instance_server.activation_requested:
                window.show_and_activate()
        except Exception as e:
            logging.getLogger("startup").debug("Failed to connect single-instance activation: %s", e)

    if args.minimized:
        if QSystemTrayIcon.isSystemTrayAvailable():
            logging.getLogger("startup").info("Starting minimized to system tray (--minimized)")
        else:
            logging.getLogger("startup").info(
                "System tray is not available; showing main window instead of starting minimized."
            )
            window.show()
    else:
        window.show()

    try:
        sys.exit(app.exec())
    except KeyboardInterrupt:
        logging.getLogger("startup").info("Received KeyboardInterrupt, shutting down...")
        if hasattr(window, "quit_app") and callable(window.quit_app):
            window.quit_app()
        sys.exit(0)


if __name__ == "__main__":
    main()