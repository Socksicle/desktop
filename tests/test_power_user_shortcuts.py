"""Unit tests for Power-User UX shortcuts (Ctrl+F, Ctrl+X, Ctrl+V, Ctrl+R)."""
from unittest import mock
import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QLineEdit, QTextEdit
from PySide6.QtGui import QKeySequence

from ui.main_window import RoundedWindow
from utils.server_model import Server, ProxyProtocol


def test_shortcuts_registered_on_main_window(main_win):
    """Verify all 4 power-user shortcuts are initialized with proper key sequences."""
    assert hasattr(main_win, "_shortcut_search")
    assert main_win._shortcut_search.key() == QKeySequence("Ctrl+F")

    assert hasattr(main_win, "_shortcut_toggle")
    assert main_win._shortcut_toggle.key() == QKeySequence("Ctrl+X")

    assert hasattr(main_win, "_shortcut_import")
    assert main_win._shortcut_import.key() == QKeySequence("Ctrl+V")

    assert hasattr(main_win, "_shortcut_refresh")
    assert main_win._shortcut_refresh.key() == QKeySequence("Ctrl+R")


def test_ctrl_f_search_toggle_and_focus(main_win):
    """Ctrl+F opens search; if open but unfocused, re-focuses and selects all; if focused, closes."""
    main_win.taskbar.set_search_open(False, animated=False)
    assert not main_win.taskbar.is_search_open()

    # 1. Trigger when closed -> opens
    main_win._toggle_search_bar()
    assert main_win.taskbar.is_search_open()

    # 2. Trigger when open but search_input is not focused -> focuses and selects all
    main_win.taskbar.capsule.search_input.clearFocus()
    main_win.taskbar.capsule.search_input.setText("test query")
    main_win._toggle_search_bar()
    assert main_win.taskbar.is_search_open()
    assert (QApplication.focusWidget() or main_win.focusWidget()) == main_win.taskbar.capsule.search_input

    # 3. Trigger when open and focused -> closes
    main_win._toggle_search_bar()
    assert not main_win.taskbar.is_search_open()


def test_ctrl_x_connection_toggle(main_win):
    """Ctrl+X toggles connection state when focus is outside text editors."""
    toggle_calls = []
    main_win.toggle_connection = lambda: toggle_calls.append(True)

    # Blur any active text field
    main_win.clearFocus()
    main_win._on_toggle_connection_shortcut()
    assert len(toggle_calls) == 1


def test_ctrl_x_inside_line_edit_performs_cut_without_toggle(main_win):
    """Ctrl+X inside an editable QLineEdit cuts text and suppresses connection toggle."""
    toggle_calls = []
    main_win.toggle_connection = lambda: toggle_calls.append(True)

    edit = QLineEdit(main_win)
    edit.setText("SecretPassword")
    edit.setFocus()
    edit.selectAll()

    main_win._on_toggle_connection_shortcut()

    assert len(toggle_calls) == 0
    assert edit.text() == ""
    clipboard = QApplication.clipboard()
    if clipboard:
        assert clipboard.text() == "SecretPassword"


def test_ctrl_v_inside_line_edit_performs_paste_without_import(main_win):
    """Ctrl+V inside an editable QLineEdit pastes text and suppresses auto-import."""
    import_calls = []
    main_win.auto_import_from_clipboard = lambda: import_calls.append(True)

    clipboard = QApplication.clipboard()
    if clipboard:
        clipboard.setText("PastedValue")

    edit = QLineEdit(main_win)
    edit.clear()
    edit.setFocus()

    main_win._on_auto_import_shortcut()

    assert len(import_calls) == 0
    assert edit.text() == "PastedValue"


def test_ctrl_v_auto_import_valid_server(main_win):
    """Ctrl+V with valid ss:// link in clipboard imports server and updates list."""
    valid_link = "ss://YWVzLTI1Ni1nY206c2VjcmV0QDE5Mi4xNjguMS4xMDA6ODQ0Mw#PowerUserNode"
    clipboard = QApplication.clipboard()
    if clipboard:
        clipboard.setText(valid_link)

    main_win.clearFocus()

    notified = []
    main_win.notification_manager.notify = lambda *args: notified.append(args)

    initial_count = len(main_win.server_manager.manual_servers)
    success = main_win.auto_import_from_clipboard()

    assert success is True
    assert len(main_win.server_manager.manual_servers) == initial_count + 1
    assert any(s.name == "PowerUserNode" for s in main_win.server_manager.manual_servers)
    assert len(notified) == 1


def test_ctrl_v_auto_import_empty_clipboard(main_win):
    """Ctrl+V with empty clipboard shows warning and returns False."""
    clipboard = QApplication.clipboard()
    if clipboard:
        clipboard.setText("")

    main_win.clearFocus()
    warnings = []
    with mock.patch("ui.main_window.MessageBox.warning", lambda *args, **kwargs: warnings.append(args)):
        success = main_win.auto_import_from_clipboard()

    assert success is False
    assert len(warnings) == 1


def test_ctrl_v_switches_to_main_tab_when_on_settings(main_win):
    """If user is on Settings tab, Ctrl+V switches to Home tab (tab 0)."""
    main_win.taskbar.select_tab(1, animated=False)
    assert main_win.screen_stack.currentIndex() == 1

    with mock.patch.object(main_win, "auto_import_from_clipboard") as mock_import:
        main_win.clearFocus()
        main_win._on_auto_import_shortcut()
        assert main_win.screen_stack.currentIndex() == 0
        mock_import.assert_called_once()


def test_ctrl_r_refreshes_selected_subscription(main_win):
    """Ctrl+R refreshes the subscription of the currently selected server."""
    refresh_calls = []
    main_win._refresh_subscription = lambda key: refresh_calls.append(key)

    # Select Sub A which belongs to "TestSub"
    servers = main_win._current_servers()
    sub_a_idx = next(i for i, s in enumerate(servers) if s.name == "Sub A")
    main_win._on_server_selected(sub_a_idx)

    main_win.clearFocus()
    main_win._on_refresh_subscription_shortcut()

    assert refresh_calls == ["TestSub"]


def test_ctrl_r_when_no_subscriptions(main_win):
    """Ctrl+R when no subscriptions exist dispatches error notification."""
    main_win.subscription_manager.subscriptions = []
    notified = []
    main_win.notification_manager.notify = lambda *args: notified.append(args)

    main_win.clearFocus()
    main_win._on_refresh_subscription_shortcut()

    assert len(notified) == 1
    from ui.notification import NotificationType
    assert notified[0][0] == NotificationType.SUB_ERROR


def test_ctrl_r_suppressed_when_focus_in_line_edit(main_win):
    """Ctrl+R is suppressed while user is actively typing in a text field."""
    refresh_calls = []
    main_win.refresh_active_subscription = lambda: refresh_calls.append(True)

    edit = QLineEdit(main_win)
    edit.setFocus()

    main_win._on_refresh_subscription_shortcut()
    assert len(refresh_calls) == 0
