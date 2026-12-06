import pytest
from unittest.mock import patch, MagicMock
from PySide6.QtGui import QPixmap, QColor
from PySide6.QtCore import Qt

from utils.routing_rules import (
    RoutingRule,
    RULE_TYPE_APP,
    RULE_TYPE_DOMAIN,
    RULE_TYPE_IP,
    ACTION_DIRECT,
    ACTION_PROXY,
    ACTION_BLOCK,
    validate_rule_value,
    clean_rule_value,
    load_routing_rules,
    save_routing_rules,
    build_singbox_rules,
    build_xray_rules,
    RoutingConfigError,
    export_routing_payload,
    export_routing_rules,
    import_routing_payload,
    import_routing_rules,
)
from utils.icon_resolver import (
    render_squircle_pixmap,
    resolve_process_icon,
    FaviconResolver,
    SquircleIconWidget,
)
from utils.engines.singbox_config import _generate_config
from utils.server_model import Server, ProxyProtocol


@pytest.fixture(autouse=True)
def _qapp_available(qapp):
    return qapp


def test_routing_rule_model():
    rule = RoutingRule(
        id="test-1",
        target_type=RULE_TYPE_APP,
        value="telegram-desktop",
        name="Telegram",
        action=ACTION_PROXY,
        enabled=True,
    )
    d = rule.to_dict()
    assert d["id"] == "test-1"
    assert d["target_type"] == "app"
    assert d["value"] == "telegram-desktop"
    assert d["name"] == "Telegram"
    assert d["action"] == "proxy"
    assert d["enabled"] is True

    restored = RoutingRule.from_dict(d)
    assert restored.id == rule.id
    assert restored.value == rule.value
    assert restored.action == rule.action


def test_validate_rule_value():
    # App
    assert validate_rule_value(RULE_TYPE_APP, "chrome.exe")[0] is True
    assert validate_rule_value(RULE_TYPE_APP, "")[0] is False

    # Domain
    assert validate_rule_value(RULE_TYPE_DOMAIN, "youtube.com")[0] is True
    assert validate_rule_value(RULE_TYPE_DOMAIN, "https://sub.domain.org/path")[0] is True
    assert validate_rule_value(RULE_TYPE_DOMAIN, "invalid_no_dot")[0] is False

    # IP
    assert validate_rule_value(RULE_TYPE_IP, "1.1.1.1")[0] is True
    assert validate_rule_value(RULE_TYPE_IP, "10.0.0.0/8")[0] is True
    assert validate_rule_value(RULE_TYPE_IP, "999.999.999.999")[0] is False


def test_clean_rule_value():
    assert clean_rule_value(RULE_TYPE_APP, "/usr/bin/firefox") == "firefox"
    assert clean_rule_value(RULE_TYPE_DOMAIN, "https://example.com/test?q=1") == "example.com"
    assert clean_rule_value(RULE_TYPE_IP, "  192.168.1.1/24  ") == "192.168.1.1/24"


def test_build_singbox_rules():
    rules = [
        RoutingRule("1", RULE_TYPE_APP, "discord.exe", action=ACTION_PROXY, enabled=True),
        RoutingRule("2", RULE_TYPE_DOMAIN, "gosuslugi.ru", action=ACTION_DIRECT, enabled=True),
        RoutingRule("3", RULE_TYPE_DOMAIN, "*.notion.so", action=ACTION_PROXY, enabled=True),
        RoutingRule("4", RULE_TYPE_IP, "1.1.1.1", action=ACTION_BLOCK, enabled=True),
        RoutingRule("5", RULE_TYPE_IP, "10.0.0.0/8", action=ACTION_DIRECT, enabled=True),
        RoutingRule("6", RULE_TYPE_APP, "disabled.exe", action=ACTION_PROXY, enabled=False),
    ]

    sb_rules = build_singbox_rules(rules, tun_mode=True)
    assert len(sb_rules) == 5  # Rule 6 is disabled

    # Check App rule (proxy)
    assert any("discord.exe" in r.get("process_name", []) and r.get("outbound") == "proxy" for r in sb_rules)

    # Check Domain rule (direct)
    assert any("gosuslugi.ru" in r.get("domain", []) and r.get("outbound") == "direct" for r in sb_rules)

    # Check Wildcard domain rule
    assert any("notion.so" in r.get("domain_suffix", []) and r.get("outbound") == "proxy" for r in sb_rules)

    # Check IP block rule (action reject)
    assert any("1.1.1.1/32" in r.get("ip_cidr", []) and r.get("action") == "reject" for r in sb_rules)

    # Check IP CIDR direct rule
    assert any("10.0.0.0/8" in r.get("ip_cidr", []) and r.get("outbound") == "direct" for r in sb_rules)


def test_build_xray_rules():
    rules = [
        RoutingRule("1", RULE_TYPE_DOMAIN, "youtube.com", action=ACTION_PROXY, enabled=True),
        RoutingRule("2", RULE_TYPE_IP, "8.8.8.8", action=ACTION_DIRECT, enabled=True),
        RoutingRule("3", RULE_TYPE_APP, "ignored_by_xray", action=ACTION_PROXY, enabled=True),
    ]

    xr_rules = build_xray_rules(rules)
    assert len(xr_rules) == 2
    assert xr_rules[0]["domain"] == ["domain:youtube.com"]
    assert xr_rules[0]["outboundTag"] == "proxy"
    assert xr_rules[1]["ip"] == ["8.8.8.8"]
    assert xr_rules[1]["outboundTag"] == "direct"


def test_render_squircle_pixmap():
    # 1. Fallback text
    pm = render_squircle_pixmap(size=40, radius=10, fallback_text="TG", bg_color="#332244")
    assert not pm.isNull()
    assert int(pm.width() / pm.devicePixelRatio()) == 40
    assert int(pm.height() / pm.devicePixelRatio()) == 40

    # 2. Existing pixmap source
    src = QPixmap(32, 32)
    src.fill(QColor("blue"))
    pm_src = render_squircle_pixmap(src, size=48, radius=12)
    assert not pm_src.isNull()
    assert int(pm_src.width() / pm_src.devicePixelRatio()) == 48


def test_squircle_icon_widget(qapp):
    widget = SquircleIconWidget(size=40, radius=10)
    assert widget.width() == 40
    assert widget.height() == 40

    widget.set_icon(fallback_text="AB", bg_color="#112233")
    assert widget._pixmap is not None
    assert not widget._pixmap.isNull()


def test_favicon_resolver_offline(qapp, tmp_path, monkeypatch):
    monkeypatch.setattr("utils.icon_resolver.get_config_dir", lambda: tmp_path)
    # Prevent background network thread in test isolation
    started = []
    monkeypatch.setattr("PySide6.QtCore.QThreadPool.start", lambda self, worker: started.append(worker))
    resolver = FaviconResolver.instance()

    # In tests without network, requesting favicon returns an immediate fallback squircle
    pm = resolver.get_favicon("example.com", size=40)
    assert not pm.isNull()
    assert int(pm.width() / pm.devicePixelRatio()) == 40
    assert len(started) == 1
    resolver.clear_cache()


def test_clean_rule_value_query_and_fragment():
    assert clean_rule_value(RULE_TYPE_DOMAIN, "example.com?a=1") == "example.com"
    assert clean_rule_value(RULE_TYPE_DOMAIN, "example.com#section") == "example.com"
    assert clean_rule_value(RULE_TYPE_DOMAIN, "example.com:8080?a=1#section") == "example.com"
    valid, _ = validate_rule_value(RULE_TYPE_DOMAIN, "example.com?a=1")
    assert valid is True


def test_favicon_cache_dir_isolation_and_getattr(tmp_path, monkeypatch):
    from utils.icon_resolver import get_favicon_cache_dir
    import utils.icon_resolver as ir

    monkeypatch.setattr("utils.icon_resolver.get_config_dir", lambda: tmp_path)
    assert get_favicon_cache_dir() == tmp_path / "favicons"
    assert ir._FAVICON_CACHE_DIR == tmp_path / "favicons"


def test_favicon_resolver_privacy_rules(qapp, tmp_path, monkeypatch):
    monkeypatch.setattr("utils.icon_resolver.get_config_dir", lambda: tmp_path)
    started = []
    monkeypatch.setattr("PySide6.QtCore.QThreadPool.start", lambda self, worker: started.append(worker))
    resolver = FaviconResolver.instance()
    resolver.clear_cache()

    # Blocked rule: never fetch over network (test both action= and rule_action=)
    pm_block = resolver.get_favicon("blocked-domain.com", size=40, rule_action=ACTION_BLOCK)
    assert not pm_block.isNull()
    assert len(started) == 0

    pm_block2 = resolver.get_favicon("blocked2-domain.com", size=40, action=ACTION_BLOCK)
    assert not pm_block2.isNull()
    assert len(started) == 0

    # Proxied rule: never fetch unproxied over direct network
    pm_proxy = resolver.get_favicon("proxied-domain.com", size=40, action=ACTION_PROXY)
    assert not pm_proxy.isNull()
    assert len(started) == 0

    # Direct rule: safe to fetch
    pm_direct = resolver.get_favicon("direct-domain.com", size=40, action=ACTION_DIRECT)
    assert not pm_direct.isNull()
    assert len(started) == 1
    assert started[0].domain == "direct-domain.com"
    resolver.clear_cache()


def test_favicon_safe_filename_windows_chars(qapp, tmp_path, monkeypatch):
    monkeypatch.setattr("utils.icon_resolver.get_config_dir", lambda: tmp_path)
    started = []
    monkeypatch.setattr("PySide6.QtCore.QThreadPool.start", lambda self, worker: started.append(worker))
    resolver = FaviconResolver.instance()
    resolver.clear_cache()

    # Rule with Windows-invalid characters: ?, *, :, |, <, >, "
    pm = resolver.get_favicon("example.com?a=1*2|3", size=40)
    assert not pm.isNull()
    assert len(started) == 1
    cache_file = started[0].cache_file
    for bad in ('<', '>', ':', '"', '/', '\\', '|', '?', '*'):
        assert bad not in cache_file.name
    resolver.clear_cache()


def test_favicon_worker_ssrf_and_limits(tmp_path, monkeypatch):
    from utils.icon_resolver import _FaviconFetchWorker

    # 1. Non-public IP literals blocked
    cache_file = tmp_path / "ico.png"
    for blocked_ip in ("127.0.0.1", "10.0.0.1", "169.254.169.254", "192.168.1.1"):
        worker = _FaviconFetchWorker(blocked_ip, cache_file)
        failures = []
        worker.signals.failure.connect(lambda dom: failures.append(dom))
        worker.run()
        assert failures == [blocked_ip]
        assert not cache_file.exists()

    # 2. Oversize body (> 512 KB) aborted
    big_body = b"A" * (600 * 1024)
    class BigResp:
        status = 200
        headers = {"Content-Length": str(len(big_body))}
        def read(self, *args):
            return big_body
        def __enter__(self):
            return self
        def __exit__(self, *args):
            pass

    monkeypatch.setattr("utils.icon_resolver.require_public_url", lambda url: None)
    monkeypatch.setattr("utils.icon_resolver.open_safe_request", lambda req, timeout=2.5: BigResp())

    worker = _FaviconFetchWorker("example.org", cache_file)
    failures = []
    worker.signals.failure.connect(lambda dom: failures.append(dom))
    worker.run()
    assert failures == ["example.org"]
    assert not cache_file.exists()

    # 3. Invalid image data (e.g. HTML 404 response) rejected
    html_resp = b"<!DOCTYPE html><html><body>404 Not Found</body></html>"
    class HtmlResp:
        status = 200
        headers = {"Content-Length": str(len(html_resp))}
        def read(self, *args):
            return html_resp
        def __enter__(self):
            return self
        def __exit__(self, *args):
            pass

    monkeypatch.setattr("utils.icon_resolver.open_safe_request", lambda req, timeout=2.5: HtmlResp())
    worker = _FaviconFetchWorker("example.org", cache_file)
    failures = []
    worker.signals.failure.connect(lambda dom: failures.append(dom))
    worker.run()
    assert failures == ["example.org"]
    assert not cache_file.exists()

    # 4. Valid PNG image data accepted and written
    from PySide6.QtGui import QImage, QColor
    from PySide6.QtCore import QByteArray, QBuffer, QIODevice
    valid_img = QImage(16, 16, QImage.Format_RGBA8888)
    valid_img.fill(QColor("red"))
    ba = QByteArray()
    buf = QBuffer(ba)
    buf.open(QIODevice.WriteOnly)
    valid_img.save(buf, "PNG")
    buf.close()
    valid_bytes = bytes(ba.data())

    class ValidResp:
        status = 200
        headers = {"Content-Length": str(len(valid_bytes))}
        def __init__(self):
            self._data = valid_bytes
        def read(self, *args):
            d, self._data = self._data, b""
            return d
        def __enter__(self):
            return self
        def __exit__(self, *args):
            pass

    monkeypatch.setattr("utils.icon_resolver.open_safe_request", lambda req, timeout=2.5: ValidResp())
    worker = _FaviconFetchWorker("example.org", cache_file)
    successes = []
    worker.signals.success.connect(lambda dom, data: successes.append((dom, data)))
    worker.run()
    assert len(successes) == 1
    assert successes[0][0] == "example.org"
    assert cache_file.exists()
    assert cache_file.read_bytes() == valid_bytes


def test_favicon_resolver_thread_safety_signals(qapp, tmp_path, monkeypatch):
    monkeypatch.setattr("utils.icon_resolver.get_config_dir", lambda: tmp_path)
    resolver = FaviconResolver.instance()
    resolver.clear_cache()

    ready_emits = []
    resolver.faviconReady.connect(lambda dom, pm: ready_emits.append((dom, pm)))

    from PySide6.QtGui import QImage, QColor
    from PySide6.QtCore import QByteArray, QBuffer, QIODevice
    valid_img = QImage(16, 16, QImage.Format_RGBA8888)
    valid_img.fill(QColor("green"))
    ba = QByteArray()
    buf = QBuffer(ba)
    buf.open(QIODevice.WriteOnly)
    valid_img.save(buf, "PNG")
    buf.close()
    valid_bytes = bytes(ba.data())

    # Simulate worker queued signal on main thread
    resolver.get_favicon("ready-test.com", size=40)
    assert "ready-test.com" in resolver._pending

    resolver._on_fetch_success("ready-test.com", valid_bytes)
    assert "ready-test.com" not in resolver._pending
    assert len(ready_emits) == 1
    assert ready_emits[0][0] == "ready-test.com"
    assert not ready_emits[0][1].isNull()

    # Simulate failure
    resolver.get_favicon("fail-test.com", size=40)
    assert "fail-test.com" in resolver._pending
    resolver._on_fetch_failure("fail-test.com")
    assert "fail-test.com" not in resolver._pending
    resolver.clear_cache()


def test_singbox_config_includes_routing_rules():
    server = Server(
        key="test_srv",
        name="Test",
        host="1.2.3.4",
        port=443,
        protocol=ProxyProtocol.VLESS,
        uuid="00000000-0000-0000-0000-000000000000",
    )
    routing_rules = [
        {"id": "1", "target_type": "app", "value": "chrome", "action": "direct", "enabled": True},
        {"id": "2", "target_type": "domain", "value": "blocked.com", "action": "block", "enabled": True},
        {"id": "3", "target_type": "domain", "value": "direct.com", "action": "direct", "enabled": True},
    ]

    cfg = _generate_config(
        server,
        local_port=1080,
        tun_mode=True,
        routing_rules=routing_rules,
    )
    rules = cfg["route"]["rules"]

    # Verify chrome rule is present
    assert any("chrome" in r.get("process_name", []) and r.get("outbound") == "direct" for r in rules)
    # Verify blocked.com rule is present as reject
    assert any("blocked.com" in r.get("domain", []) and r.get("action") == "reject" for r in rules)

    # Verify direct.com is routed to direct and has a DNS rule on local-dns
    assert any("direct.com" in r.get("domain", []) and r.get("outbound") == "direct" for r in rules)
    dns_rules = cfg["dns"].get("rules", [])
    assert any("direct.com" in r.get("domain", []) and r.get("server") == "local-dns" for r in dns_rules)


def test_settings_screen_routing_section(qapp):
    from ui.screen_settings import SettingsScreen
    from utils.theme import M3Theme

    theme = M3Theme(preset_key="lavender")
    settings = {
        "routing_rules": [
            {"id": "r1", "target_type": "app", "value": "telegram", "name": "Telegram", "action": "proxy", "enabled": True}
        ]
    }
    screen = SettingsScreen(settings, theme)

    assert hasattr(screen, "hub_row_routing")
    assert screen.hub_row_routing is not None

    screen._ensure_section("routing")
    assert hasattr(screen, "card_routing")
    assert hasattr(screen, "routing_view")
    assert screen.routing_view is not None

    # Open routing section
    screen.open_section("routing", "Маршрутизация")
    assert not screen.card_routing.isHidden()
    assert screen.card_hub.isHidden()

    # Change theme and verify propagation
    new_theme = M3Theme(preset_key="ocean")
    screen.apply_theme(new_theme)
    assert screen.routing_view.theme == new_theme
    assert screen.routing_view.filter_bar.theme == new_theme


def test_segmented_pill_bar(qapp):
    from ui.segmented_pill_bar import SegmentedPillBar
    from utils.theme import M3Theme

    theme = M3Theme(preset_key="coral")
    bar = SegmentedPillBar(["Tab1", "Tab2", "Tab3"], theme=theme)
    bar.resize(300, 34)

    assert bar.current_index() == 0
    signals = []
    bar.currentChanged.connect(signals.append)

    bar.set_current_index(1, animated=False)
    assert bar.current_index() == 1
    assert signals == [1]

    # Theme update
    emerald = M3Theme(preset_key="emerald")
    bar.apply_theme(emerald)
    assert bar._color_indicator.name().lower() == emerald.primary.lower()


def test_routing_screen_empty_state_and_theme(qapp):
    from ui.screen_routing import RoutingScreenView
    from utils.theme import M3Theme

    theme = M3Theme(preset_key="ocean")
    settings = {"routing_rules": []}
    view = RoutingScreenView(settings, theme=theme)

    # Empty state should be visible when rules list is empty
    assert not view.empty_widget.isHidden()
    # Check that labels do not have 50px forced width constraint
    assert view.lbl_empty_title.wordWrap() is True
    assert view.lbl_empty_sub.wordWrap() is True
    assert view.lbl_empty_title.sizeHint().width() > 50

    # Switch filters
    view.filter_bar.set_current_index(1, animated=False)
    assert view._filter_type == RULE_TYPE_APP


def test_add_routing_rule_dialog(qapp):
    from ui.add_routing_rule_dialog import AddRoutingRuleDialog
    from utils.theme import M3Theme

    theme = M3Theme(preset_key="emerald")
    dlg = AddRoutingRuleDialog(theme=theme)

    assert dlg.tab_bar.current_index() == 0
    assert dlg.stack.currentIndex() == 0

    # Switch to Domain tab
    dlg.tab_bar.set_current_index(1, animated=False)
    assert dlg._current_type == RULE_TYPE_DOMAIN
    assert dlg.stack.currentIndex() == 1

    # Switch to IP tab
    dlg.tab_bar.set_current_index(2, animated=False)
    assert dlg._current_type == RULE_TYPE_IP
    assert dlg.stack.currentIndex() == 2

    # Verify theme applied and not hardcoded to purple
    coral = M3Theme(preset_key="coral")
    dlg.apply_theme(coral)
    assert coral.primary.lower() in dlg.btn_save.styleSheet().lower()
    # Check that Save button has explicit border-radius: 18px and height 36
    assert "border-radius: 18px" in dlg.btn_save.styleSheet()
    assert dlg.btn_save.height() == 36
    # Check action title is centered
    assert dlg.act_title.alignment() == Qt.AlignCenter


def test_segmented_pill_bar_rapid_clicks(qapp):
    from ui.segmented_pill_bar import SegmentedPillBar

    bar = SegmentedPillBar(["A", "B", "C"])
    events = []
    bar.currentChanged.connect(events.append)

    # First change
    bar.set_current_index(1, animated=False)
    assert events == [1]

    # Redundant / spam calls to the same tab
    bar.set_current_index(1, animated=True)
    bar.set_current_index(1, animated=True)
    bar.set_current_index(1, animated=False)
    assert events == [1]  # No duplicate signals emitted


def test_slide_container_sizing_and_transitions(qapp):
    from ui.slide_container import SlideContainer
    from PySide6.QtWidgets import QLabel, QFrame

    container = SlideContainer()
    p0 = QFrame()
    p0.setFixedHeight(100)
    p1 = QFrame()
    p1.setFixedHeight(250)
    container.addWidget(p0)
    container.addWidget(p1)
    container.resize(300, 100)
    container.show()

    assert container.count() == 2
    assert container.currentIndex() == 0
    assert container.currentWidget() == p0

    # Switching index changes current widget and sizes
    container.slide_to_index(1, animated=False)
    assert container.currentIndex() == 1
    assert container.currentWidget() == p1
    assert p1.isVisible()
    assert not p0.isVisible()

    # Out of bounds and rapid switch safety
    container.slide_to_index(-1)
    assert container.currentIndex() == 1
    container.slide_to_index(100)
    assert container.currentIndex() == 1
    container.slide_to_index(0)
    assert container.currentIndex() == 0



def test_settings_screen_card_routing_theme(qapp):
    from ui.screen_settings import SettingsScreen
    from utils.theme import M3Theme

    theme = M3Theme(preset_key="emerald")
    settings = {"routing_rules": []}
    view = SettingsScreen(settings, theme=theme)
    view.apply_theme(theme)

    card_routing_css = view.card_routing.styleSheet().lower()
    assert theme.surface_container.lower() in card_routing_css


def test_routing_rule_auto_id_and_load_dedup():
    # Empty ID auto-generates
    r1 = RoutingRule("", RULE_TYPE_APP, "chrome")
    assert bool(r1.id)
    assert len(r1.id) >= 6

    # Loading corrupted rules with empty IDs assigns distinct unique IDs
    raw_settings = {
        "routing_rules": [
            {"id": "", "target_type": "domain", "value": "site1.com", "action": "proxy"},
            {"id": "", "target_type": "domain", "value": "site2.com", "action": "direct"},
            {"id": "duplicate_id", "target_type": "ip", "value": "1.1.1.1", "action": "block"},
            {"id": "duplicate_id", "target_type": "ip", "value": "2.2.2.2", "action": "direct"},
        ]
    }
    loaded = load_routing_rules(raw_settings)
    assert len(loaded) == 4
    ids = [r.id for r in loaded]
    assert len(set(ids)) == 4
    assert all(bool(i) for i in ids)


def test_routing_screen_rule_deletion_isolated(qapp):
    from ui.screen_routing import RoutingScreenView

    settings = {
        "routing_rules": [
            {"id": "rule_a", "target_type": "app", "value": "app_a", "action": "proxy", "enabled": True},
            {"id": "rule_b", "target_type": "app", "value": "app_b", "action": "direct", "enabled": True},
            {"id": "rule_c", "target_type": "domain", "value": "site_c.com", "action": "block", "enabled": True},
        ]
    }
    view = RoutingScreenView(settings)
    assert len(view._rules) == 3

    # Delete only rule_b
    view._on_rule_deleted("rule_b")
    assert len(view._rules) == 2
    remaining_ids = [r.id for r in view._rules]
    assert remaining_ids == ["rule_a", "rule_c"]


def test_add_routing_rule_dialog_action_bar(qapp):
    from ui.add_routing_rule_dialog import AddRoutingRuleDialog

    dlg = AddRoutingRuleDialog()
    assert dlg.act_bar is not None
    assert dlg.act_bar.current_index() == 1  # Default proxy

    # Switch to direct
    dlg.act_bar.set_current_index(0, animated=False)
    assert dlg.act_bar.current_index() == 0

    # Fill domain and save
    dlg.tab_bar.set_current_index(1, animated=False)
    dlg.domain_edit.setText("test.example.com")

    saved_rules = []
    dlg.ruleCreated.connect(saved_rules.append)
    dlg._on_save()

    assert len(saved_rules) == 1
    rule = saved_rules[0]
    assert rule.action == ACTION_DIRECT
    assert rule.value == "test.example.com"
    assert bool(rule.id)


def test_routing_rule_row_app_subtitle(qapp):
    from ui.screen_routing import RoutingRuleRow
    from utils.i18n import tr

    app_rule = RoutingRule("1", RULE_TYPE_APP, "telegram-desktop", name="Telegram")
    row = RoutingRuleRow(app_rule)
    assert row.lbl_sub.text() == tr("routing.dlg_app_tab")

    domain_rule = RoutingRule("2", RULE_TYPE_DOMAIN, "youtube.com", name="YouTube")
    row_dom = RoutingRuleRow(domain_rule)
    assert "•" in row_dom.lbl_sub.text()
    assert "youtube.com" in row_dom.lbl_sub.text()

    ip_rule = RoutingRule("3", RULE_TYPE_IP, "1.1.1.1")
    row_ip = RoutingRuleRow(ip_rule)
    assert row_ip.icon_widget._pixmap is not None
    assert not row_ip.icon_widget._pixmap.isNull()


def test_routing_screen_dynamic_live_height_updates(qapp):
    from ui.screen_settings import SettingsScreen
    from utils.theme import M3Theme

    r1 = RoutingRule("1", RULE_TYPE_APP, "qbittorrent", name="qBittorrent", action=ACTION_DIRECT)
    r2 = RoutingRule("2", RULE_TYPE_DOMAIN, "2ip.io", name="2ip.io", action=ACTION_DIRECT)
    r3 = RoutingRule("3", RULE_TYPE_DOMAIN, "gemini.google.com", name="Gemini", action=ACTION_DIRECT)

    screen = SettingsScreen({"routing_rules": [r1.to_dict(), r2.to_dict(), r3.to_dict()]}, theme=M3Theme())
    screen.open_section("routing", "Routing", animated=False)

    h_3 = screen.deck.height()
    assert screen.card_routing.height() == h_3

    # Switch to Apps (1 rule): height must shrink
    screen.routing_view._on_filter_tab_changed(1)
    h_1 = screen.deck.height()
    assert h_1 < h_3
    assert screen.card_routing.height() == h_1

    # Switch to IPs (0 rules): height adapts to empty state
    screen.routing_view._on_filter_tab_changed(3)
    h_0 = screen.deck.height()
    assert screen.card_routing.height() == h_0

    # Add a 4th rule and switch to All: height must expand to accommodate all 4 rules
    r4 = RoutingRule("4", RULE_TYPE_APP, "ark", name="Ark", action=ACTION_PROXY)
    screen.routing_view._on_rule_created(r4)
    screen.routing_view._on_filter_tab_changed(0)
    h_4 = screen.deck.height()
    assert h_4 > h_3
    assert screen.card_routing.height() == h_4


def test_export_routing_payload():
    rules = [
        RoutingRule("r1", RULE_TYPE_APP, "telegram-desktop", "Telegram", ACTION_PROXY, True),
        RoutingRule("r2", RULE_TYPE_DOMAIN, "youtube.com", "YouTube", ACTION_DIRECT, False),
    ]
    # From RoutingRule instances
    payload = export_routing_payload(rules)
    assert payload["schema"] == "socksicle-routing"
    assert payload["version"] == 1
    assert len(payload["routing_rules"]) == 2
    assert payload["routing_rules"][0]["value"] == "telegram-desktop"
    assert payload["routing_rules"][0]["action"] == "proxy"
    assert payload["routing_rules"][1]["enabled"] is False

    # From settings dict
    settings = {"routing_rules": [rules[0].to_dict()]}
    p_from_settings = export_routing_payload(settings)
    assert len(p_from_settings["routing_rules"]) == 1

    # Negative: invalid input types
    with pytest.raises(RoutingConfigError):
        export_routing_payload("invalid_string")
    with pytest.raises(RoutingConfigError):
        export_routing_payload({"routing_rules": "not_a_list"})
    with pytest.raises(RoutingConfigError):
        export_routing_payload([123])


def test_export_routing_rules_file(tmp_path):
    rules = [
        RoutingRule("1", RULE_TYPE_APP, "firefox", action=ACTION_DIRECT),
        RoutingRule("2", RULE_TYPE_IP, "1.1.1.1", action=ACTION_BLOCK),
    ]
    out_file = tmp_path / "subdir" / "routing_export.json"
    ret = export_routing_rules(rules, out_file)
    assert ret == out_file
    assert out_file.is_file()

    # Verify reversed arguments support
    out_file2 = tmp_path / "routing_export_2.json"
    ret2 = export_routing_rules(out_file2, rules)
    assert ret2 == out_file2
    assert out_file2.is_file()

    # Negative: invalid destination path
    with pytest.raises(ValueError):
        export_routing_rules(rules, None)


def test_import_routing_rules_roundtrip(tmp_path):
    rules = [
        RoutingRule("r1", RULE_TYPE_APP, "telegram-desktop", "Telegram", ACTION_PROXY, True),
        RoutingRule("r2", RULE_TYPE_DOMAIN, "youtube.com", "YouTube", ACTION_DIRECT, False),
        RoutingRule("r3", RULE_TYPE_IP, "192.168.1.0/24", "Local subnet", ACTION_BLOCK, True),
    ]
    file_path = tmp_path / "rules.json"
    export_routing_rules(rules, file_path)

    # Import without settings
    imported = import_routing_rules(file_path)
    assert len(imported) == 3
    assert imported[0].id == "r1"
    assert imported[0].target_type == RULE_TYPE_APP
    assert imported[0].value == "telegram-desktop"
    assert imported[0].action == ACTION_PROXY
    assert imported[0].enabled is True

    assert imported[1].id == "r2"
    assert imported[1].target_type == RULE_TYPE_DOMAIN
    assert imported[1].value == "youtube.com"
    assert imported[1].action == ACTION_DIRECT
    assert imported[1].enabled is False

    assert imported[2].id == "r3"
    assert imported[2].target_type == RULE_TYPE_IP
    assert imported[2].value == "192.168.1.0/24"
    assert imported[2].action == ACTION_BLOCK

    # Import with settings
    settings = {}
    import_routing_rules(file_path, settings=settings)
    assert "routing_rules" in settings
    assert len(settings["routing_rules"]) == 3


def test_import_routing_payload_formats():
    # Direct list of rule dicts
    rules_list = [
        {"target_type": "app", "value": "discord.exe", "action": "proxy"},
        {"target_type": "domain", "value": "github.com"},
    ]
    imported = import_routing_payload(rules_list)
    assert len(imported) == 2
    assert imported[0].value == "discord.exe"
    assert imported[0].action == ACTION_PROXY
    # Action defaults to direct
    assert imported[1].action == ACTION_DIRECT
    # IDs generated
    assert bool(imported[0].id)
    assert bool(imported[1].id)
    assert imported[0].id != imported[1].id

    # Dict with "rules" key
    payload_rules_key = {"rules": [{"target_type": "ip", "value": "8.8.8.8"}]}
    imported_rules_key = import_routing_payload(payload_rules_key)
    assert len(imported_rules_key) == 1
    assert imported_rules_key[0].value == "8.8.8.8"

    # Empty payload
    assert import_routing_payload([]) == []
    assert import_routing_payload({"routing_rules": []}) == []

    # Duplicate IDs are re-generated
    dup_payload = [
        {"id": "same_id", "target_type": "app", "value": "app1"},
        {"id": "same_id", "target_type": "app", "value": "app2"},
    ]
    dup_imported = import_routing_payload(dup_payload)
    assert len(dup_imported) == 2
    assert dup_imported[0].id == "same_id"
    assert dup_imported[1].id != "same_id"


def test_import_routing_corrupt_json(tmp_path):
    # Malformed JSON
    bad_json = tmp_path / "corrupt.json"
    bad_json.write_text('{"routing_rules": [', encoding="utf-8")
    with pytest.raises(RoutingConfigError) as exc_info:
        import_routing_rules(bad_json)
    assert "Malformed JSON" in str(exc_info.value)

    # Empty file
    empty_file = tmp_path / "empty.json"
    empty_file.write_text("", encoding="utf-8")
    with pytest.raises(RoutingConfigError) as exc_info:
        import_routing_rules(empty_file)
    assert "Malformed JSON" in str(exc_info.value)

    # Non-existent file
    with pytest.raises(FileNotFoundError):
        import_routing_rules(tmp_path / "missing.json")


def test_import_routing_missing_required_fields():
    # Missing target_type
    with pytest.raises(RoutingConfigError) as exc_info:
        import_routing_payload([{"value": "chrome.exe"}])
    assert "missing required field 'target_type'" in str(exc_info.value)

    # Missing value
    with pytest.raises(RoutingConfigError) as exc_info:
        import_routing_payload([{"target_type": "app"}])
    assert "missing required field 'value'" in str(exc_info.value)

    # Dict missing routing_rules or rules key
    with pytest.raises(RoutingConfigError) as exc_info:
        import_routing_payload({"schema": "socksicle-routing", "version": 1})
    assert "missing required field 'routing_rules'" in str(exc_info.value)


def test_import_routing_invalid_data_types():
    # Root invalid types
    for bad_root in (123, "not_a_dict_or_list", True, None):
        with pytest.raises(RoutingConfigError):
            import_routing_payload(bad_root)

    # routing_rules field is not a list
    with pytest.raises(RoutingConfigError):
        import_routing_payload({"routing_rules": "not_a_list"})
    with pytest.raises(RoutingConfigError):
        import_routing_payload({"routing_rules": 42})

    # Rule item is not a dict
    with pytest.raises(RoutingConfigError):
        import_routing_payload([123])
    with pytest.raises(RoutingConfigError):
        import_routing_payload(["some_rule"])

    # target_type is not a string or unknown
    with pytest.raises(RoutingConfigError):
        import_routing_payload([{"target_type": 123, "value": "chrome.exe"}])
    with pytest.raises(RoutingConfigError):
        import_routing_payload([{"target_type": "unknown", "value": "chrome.exe"}])

    # value is not a string, empty, or fails format validation
    with pytest.raises(RoutingConfigError):
        import_routing_payload([{"target_type": "app", "value": 123}])
    with pytest.raises(RoutingConfigError):
        import_routing_payload([{"target_type": "app", "value": "   "}])
    with pytest.raises(RoutingConfigError):
        import_routing_payload([{"target_type": "domain", "value": "no_dot_domain"}])
    with pytest.raises(RoutingConfigError):
        import_routing_payload([{"target_type": "ip", "value": "999.999.999.999"}])

    # action is not a string or invalid action
    with pytest.raises(RoutingConfigError):
        import_routing_payload([{"target_type": "app", "value": "a.exe", "action": 123}])
    with pytest.raises(RoutingConfigError):
        import_routing_payload([{"target_type": "app", "value": "a.exe", "action": "drop"}])

    # enabled is not a boolean
    with pytest.raises(RoutingConfigError):
        import_routing_payload([{"target_type": "app", "value": "a.exe", "enabled": 1}])
    with pytest.raises(RoutingConfigError):
        import_routing_payload([{"target_type": "app", "value": "a.exe", "enabled": "true"}])

    # name is not a string
    with pytest.raises(RoutingConfigError):
        import_routing_payload([{"target_type": "app", "value": "a.exe", "name": 123}])

    # id is not a string
    with pytest.raises(RoutingConfigError):
        import_routing_payload([{"target_type": "app", "value": "a.exe", "id": 123}])





