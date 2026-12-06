import threading

import pytest
from PySide6.QtCore import QRunnable, QThreadPool
from PySide6.QtWidgets import QWidget

import ui.server_list_panel as panel_mod
from ui.server_list_panel import ServerListPanel
from ui.server_item import ServerItem
from ui.group_header_card import GroupHeaderCard
from utils.theme import M3Theme
from utils.server_model import Server


@pytest.fixture(autouse=True)
def _qapp_available(qapp):
    return qapp


def _srv(name="S", host="1.1.1.1", port=443):
    return Server(name=name, host=host, port=port, protocol="shadowsocks")


# ─── ServerItem animation ─────────────────────────────────────────────

# ─── ServerListPanel async ping ───────────────────────────────────────

class _FakeBatchJob:
    def __init__(self, servers, callback=None, **kwargs):
        self.servers = list(servers)
        self.callback = callback

    def run(self):
        for i in range(len(self.servers)):
            self.callback(i, 50.0 + i)


def test_panel_ping_all_flow_and_hidden_row(qapp, monkeypatch):
    monkeypatch.setattr(panel_mod, "AsyncBatchPingJob", _FakeBatchJob)
    monkeypatch.setattr(QThreadPool.globalInstance(), "start", lambda job: job.run())

    theme = M3Theme()
    panel = ServerListPanel(theme, ping_display_mode=0)
    servers = [_srv("S1"), _srv("S2")]
    panel.refresh(servers)
    panel.show()

    finished = []
    panel.pingFinished.connect(finished.append)
    panel.ping_all("thp", None, servers=servers, group_key="g1")

    assert finished == ["g1"]
    assert "50ms" in panel._server_items[0].ping_label.text()
    assert "51ms" in panel._server_items[1].ping_label.text()
    assert not panel._server_items[0].is_ping_animating()
    assert not panel._ping_pending

    # Non-blocking async check
    monkeypatch.undo()
    started = threading.Event()
    release = threading.Event()

    class _BlockingJob(QRunnable):
        def __init__(self, servers, callback=None, **kwargs):
            super().__init__()
            self._callback = callback

        def run(self):
            started.set()
            assert release.wait(10)

    monkeypatch.setattr(panel_mod, "AsyncBatchPingJob", _BlockingJob)
    panel.ping_all("thp", None, servers=[servers[0]], group_key="g1")
    assert panel._server_items[0].is_ping_animating()
    assert started.wait(10)
    release.set()
    assert QThreadPool.globalInstance().waitForDone(10000)

    # Hidden row ping retention
    panel._apply_ping_result(id(servers[1]), 77.0)
    assert getattr(servers[1], "_last_ping", None) == 77.0


# ─── MainWindow re-entry guards ─────────────────────────────────────────

def _make_window(qapp, monkeypatch, tmp_path):
    from ui.main_window import RoundedWindow
    monkeypatch.setattr("utils.server_manager.get_config_dir", lambda: tmp_path)
    monkeypatch.setattr("utils.subscription_store.get_config_dir", lambda: tmp_path)
    monkeypatch.setattr("utils.platform_utils.get_config_dir", lambda: tmp_path)
    return RoundedWindow()


def test_main_window_reentry_guards(qapp, monkeypatch, tmp_path):
    win = _make_window(qapp, monkeypatch, tmp_path)

    # Ping re-entry guard
    calls = []
    monkeypatch.setattr(win.server_panel, "ping_all", lambda *a, **k: calls.append((a, k)))
    win._group_servers = lambda key: [_srv("S1")]

    win._on_ping_group("g1")
    win._on_ping_group("g1")
    assert len(calls) == 1
    assert calls[0][1].get("group_key") == "g1"

    win._on_group_ping_finished("g1")
    win._on_ping_group("g1")
    assert len(calls) == 2

    # Refresh re-entry guard
    win.subscription_manager.subscriptions.append(
        {"name": "Sub1", "url": "https://example.com/sub", "servers": []})
    updates = []
    monkeypatch.setattr(win.subscription_manager, "update", lambda sub: updates.append(sub))

    win._refresh_subscription("Sub1")
    win._refresh_subscription("Sub1")
    assert len(updates) == 1
    assert win._refreshing_key == "Sub1"

    win._on_sub_updated(True, 0)
    assert win._refreshing_key is None
    win._refresh_subscription("Sub1")
    assert len(updates) == 2


def test_ping_result_matches_by_identity_across_rebind(qapp):
    theme = M3Theme()
    panel = ServerListPanel(theme, ping_display_mode=0)
    s1 = _srv("S1")
    s2 = _srv("S2")
    panel.refresh([s1, s2])
    panel.show()

    # Start ping for s1
    panel.ping_all("thp", None, servers=[s1], group_key="g1")

    # Simulate subscription refresh creating new Server instances for same endpoints
    s1_new = _srv("S1")
    s2_new = _srv("S2")
    assert id(s1_new) != id(s1)
    panel.refresh([s1_new, s2_new])

    # Result arrives referencing the old object's ID
    panel._apply_ping_result(id(s1), 42.0)
    assert "42ms" in panel._server_items[0].ping_label.text()
    assert getattr(s1_new, "_last_ping", None) == 42.0
