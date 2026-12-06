"""Tests for Clash API traffic monitor and live traffic speed widget."""
import socket
import threading
from unittest.mock import patch

from PySide6.QtWidgets import QApplication

from ui.screen_main import ScreenMain
from ui.traffic_speed_widget import TrafficSpeedWidget
from utils.clash_traffic import ClashTrafficMonitor, format_speed
from utils.engines.singbox_engine import SingBoxEngine
from utils.theme import M3Theme


def _app():
    return QApplication.instance() or QApplication([])


def test_format_speed_units():
    assert format_speed(-50) == "0 B/s"
    assert format_speed(0) == "0 B/s"
    assert format_speed(512) == "512 B/s"
    assert format_speed(1024) == "1.0 KB/s"
    assert format_speed(1536) == "1.5 KB/s"
    assert format_speed(2 * 1024 * 1024) == "2.0 MB/s"
    assert format_speed(1.5 * 1024 * 1024 * 1024) == "1.50 GB/s"


def test_clash_traffic_monitor_streams_and_stops():
    lines = [
        b'{"up": 1024, "down": 20480}\n',
        b"\n",
        b"not-json\n",
        b'{"up": 500, "down": 1000}\n',
        b"",
    ]

    class FakeResp:
        status = 200

        def __init__(self):
            self._idx = 0

        def readline(self):
            if self._idx < len(lines):
                item = lines[self._idx]
                self._idx += 1
                return item
            return b""

    captured_headers = {}

    class FakeConn:
        def __init__(self, host, port, timeout=None):
            self.host = host
            self.port = port
            self.closed = False

        def request(self, method, path, headers=None):
            captured_headers["method"] = method
            captured_headers["path"] = path
            captured_headers["headers"] = dict(headers or {})

        def getresponse(self):
            return FakeResp()

        def close(self):
            self.closed = True

    samples = []
    done = threading.Event()

    def on_traffic(up, down):
        samples.append((up, down))
        if len(samples) >= 2:
            done.set()

    with patch("utils.clash_traffic.http.client.HTTPConnection", FakeConn):
        mon = ClashTrafficMonitor(9095, "sec123", on_traffic)
        mon.start()
        assert done.wait(timeout=2.0)
        mon.stop()

    assert samples == [(1024, 20480), (500, 1000)]
    assert captured_headers["method"] == "GET"
    assert captured_headers["path"] == "/traffic"
    assert captured_headers["headers"]["Authorization"] == "Bearer sec123"


def test_clash_traffic_monitor_handles_timeout_then_data():
    state = {"calls": 0}

    class FakeResp:
        status = 200

        def readline(self):
            state["calls"] += 1
            if state["calls"] == 1:
                raise socket.timeout("timed out")
            if state["calls"] == 2:
                return b'{"up": 42, "down": 84}\n'
            return b""

    class FakeConn:
        def __init__(self, host, port, timeout=None):
            pass

        def request(self, method, path, headers=None):
            pass

        def getresponse(self):
            return FakeResp()

        def close(self):
            pass

    samples = []
    done = threading.Event()

    def on_traffic(up, down):
        samples.append((up, down))
        done.set()

    with patch("utils.clash_traffic.http.client.HTTPConnection", FakeConn):
        mon = ClashTrafficMonitor(9095, None, on_traffic)
        mon.start()
        assert done.wait(timeout=2.0)
        mon.stop()

    assert samples == [(42, 84)]


def test_clash_traffic_monitor_handles_closed_fp_attribute_error():
    class FakeResp:
        status = 200

        def readline(self):
            raise AttributeError("'NoneType' object has no attribute 'readline'")

    class FakeConn:
        def __init__(self, host, port, timeout=None):
            pass

        def request(self, method, path, headers=None):
            pass

        def getresponse(self):
            return FakeResp()

        def close(self):
            pass

    samples = []
    with patch("utils.clash_traffic.http.client.HTTPConnection", FakeConn):
        mon = ClashTrafficMonitor(9095, None, lambda u, d: samples.append((u, d)))
        mon.start()
        mon._thread.join(timeout=2.0)
        assert not mon._thread.is_alive()

    assert samples == []


def test_traffic_speed_widget_updates_and_resets():
    _app()
    widget = TrafficSpeedWidget()
    assert widget.down_label.text() == "0 B/s"
    assert widget.up_label.text() == "0 B/s"

    widget.set_speed(2048, 3 * 1024 * 1024)
    assert widget.down_label.text() == "3.0 MB/s"
    assert widget.up_label.text() == "2.0 KB/s"

    widget.reset()
    assert widget.down_label.text() == "0 B/s"
    assert widget.up_label.text() == "0 B/s"


def test_screen_main_traffic_widget_visibility_and_position():
    _app()
    screen = ScreenMain(theme=M3Theme(preset_key="lavender"))
    assert not screen.traffic_widget.isVisibleTo(screen)

    # Verify widget sits below status_wrapper in _hero_layout
    hero_items = [screen._hero_layout.itemAt(i).widget() for i in range(screen._hero_layout.count())]
    btn_idx = hero_items.index(screen.hero_btn)
    traffic_idx = hero_items.index(screen.traffic_widget)
    status_idx = hero_items.index(screen.status_label.parentWidget())
    assert btn_idx < status_idx < traffic_idx

    screen.set_status("Connected", True)
    assert screen.traffic_widget.isVisibleTo(screen)

    screen.update_traffic_speed(1536, 10240)
    assert screen.traffic_widget.up_label.text() == "1.5 KB/s"
    assert screen.traffic_widget.down_label.text() == "10.0 KB/s"

    screen.set_status("Disconnected", False)
    assert not screen.traffic_widget.isVisibleTo(screen)
    assert screen.traffic_widget.up_label.text() == "0 B/s"
    assert screen.traffic_widget.down_label.text() == "0 B/s"


def test_screen_main_traffic_widget_setting_toggle():
    _app()
    screen = ScreenMain(theme=M3Theme(preset_key="lavender"))
    screen.set_show_traffic_speed(False)
    screen.set_status("Connected", True)
    assert not screen.traffic_widget.isVisibleTo(screen)

    screen.set_show_traffic_speed(True)
    assert screen.traffic_widget.isVisibleTo(screen)

    screen.set_show_traffic_speed(False)
    assert not screen.traffic_widget.isVisibleTo(screen)


def test_singbox_engine_get_clash_api_info():
    engine = SingBoxEngine()
    assert engine.get_clash_api_info() is None
    engine._api_port = 19095
    engine._api_secret = "abc"
    assert engine.get_clash_api_info() == (19095, "abc")
    engine.teardown()
    assert engine.get_clash_api_info() is None
