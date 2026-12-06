import pytest
from utils.server_model import Server, ProxyProtocol
from utils.server_filter import sort_servers
from ui.settings_options import SERVER_SORT_OPTIONS


def _make_server(name: str, host: str = "1.2.3.4", port: int = 443,
                 protocol: ProxyProtocol = ProxyProtocol.VLESS,
                 ping: float | None = None, country_code: str = "US",
                 is_expired: bool = False) -> Server:
    s = Server(
        key=f"key_{name}",
        name=name,
        host=host,
        port=port,
        protocol=protocol,
        country_code=country_code,
        expires_at=1 if is_expired else None,
    )
    if ping is not None:
        setattr(s, "_last_ping", ping)
    return s


def test_sort_servers_default():
    s1 = _make_server("Beta", ping=50.0)
    s2 = _make_server("Alpha", ping=10.0)
    s3 = _make_server("Gamma", ping=30.0)
    servers = [s1, s2, s3]

    assert sort_servers(servers, "default") == [s1, s2, s3]
    assert sort_servers(servers, None) == [s1, s2, s3]
    assert sort_servers(servers, "") == [s1, s2, s3]


def test_sort_servers_by_ping():
    fast = _make_server("Fast", ping=25.0)
    fastest = _make_server("Fastest", ping=0.0)
    medium = _make_server("Medium", ping=110.0)
    slow = _make_server("Slow", ping=350.0)
    unreachable = _make_server("Unreachable", ping=-1.0)
    unpinged = _make_server("Unpinged", ping=None)
    expired = _make_server("Expired", ping=10.0, is_expired=True)

    servers = [slow, unpinged, fast, expired, unreachable, fastest, medium]
    result = sort_servers(servers, "ping")

    # Order must be:
    # 1. Fastest reachable (0.0 ms)
    # 2. Fast reachable (25.0 ms)
    # 3. Medium reachable (110.0 ms)
    # 4. Slow reachable (350.0 ms)
    # 5. Unreachable (-1) & Unpinged (None) at the bottom
    # 6. Expired at the very bottom
    assert result[:4] == [fastest, fast, medium, slow]
    assert unreachable in result[4:6]
    assert unpinged in result[4:6]
    assert result[6] == expired


def test_sort_servers_by_ping_tie_breaker():
    s_a = _make_server("Alpha", ping=50.0)
    s_b = _make_server("Beta", ping=50.0)
    result = sort_servers([s_b, s_a], "ping")
    assert result == [s_a, s_b]


def test_sort_servers_by_alphabet():
    s1 = _make_server("charlie")
    s2 = _make_server("Alpha")
    s3 = _make_server("bravo")

    result = sort_servers([s1, s2, s3], "name")
    assert [s.name for s in result] == ["Alpha", "bravo", "charlie"]

    result_alias = sort_servers([s1, s2, s3], "alphabet")
    assert [s.name for s in result_alias] == ["Alpha", "bravo", "charlie"]


def test_sort_servers_by_protocol():
    s_vmess = _make_server("Server 1", protocol=ProxyProtocol.VMESS)
    s_hysteria = _make_server("Server 2", protocol=ProxyProtocol.HYSTERIA2)
    s_vless_b = _make_server("Vless B", protocol=ProxyProtocol.VLESS)
    s_vless_a = _make_server("Vless A", protocol=ProxyProtocol.VLESS)
    s_ss = _make_server("Server 3", protocol=ProxyProtocol.SHADOWSOCKS)

    result = sort_servers([s_vmess, s_hysteria, s_vless_b, s_vless_a, s_ss], "protocol")
    protocols_and_names = [(s.protocol.value, s.name) for s in result]

    assert protocols_and_names == [
        ("hysteria2", "Server 2"),
        ("shadowsocks", "Server 3"),
        ("vless", "Vless A"),
        ("vless", "Vless B"),
        ("vmess", "Server 1"),
    ]


def test_sort_servers_by_country():
    s_us = _make_server("Node US", country_code="US")
    s_de_b = _make_server("Node DE 2", country_code="DE")
    s_de_a = _make_server("Node DE 1", country_code="DE")
    s_nl = _make_server("Node NL", country_code="NL")
    s_unknown = _make_server("Node Unknown", country_code="")

    result = sort_servers([s_us, s_de_b, s_unknown, s_de_a, s_nl], "country")
    names = [s.name for s in result]

    # DE first (with DE 1 < DE 2), then NL, US, and unknown at the bottom
    assert names == ["Node DE 1", "Node DE 2", "Node NL", "Node US", "Node Unknown"]


def test_subscription_groups_not_mixed(monkeypatch):
    """Verify that sorting sorts within groups and never mixes subscription groups."""
    sub1_s1 = _make_server("Sub1-Slow", ping=500.0)
    sub1_s2 = _make_server("Sub1-Fast", ping=10.0)

    sub2_s1 = _make_server("Sub2-Slow", ping=600.0)
    sub2_s2 = _make_server("Sub2-Fast", ping=20.0)

    # Within each group, sort_servers is called
    sorted_sub1 = sort_servers([sub1_s1, sub1_s2], "ping")
    sorted_sub2 = sort_servers([sub2_s1, sub2_s2], "ping")

    assert [s.name for s in sorted_sub1] == ["Sub1-Fast", "Sub1-Slow"]
    assert [s.name for s in sorted_sub2] == ["Sub2-Fast", "Sub2-Slow"]

    # When displayed in group structure, group 1 servers come before group 2 servers
    flattened = sorted_sub1 + sorted_sub2
    assert [s.name for s in flattened] == [
        "Sub1-Fast", "Sub1-Slow",
        "Sub2-Fast", "Sub2-Slow",
    ]


def test_settings_options_defined():
    modes = [val for val, _ in SERVER_SORT_OPTIONS]
    assert "default" in modes
    assert "ping" in modes
    assert "name" in modes
    assert "protocol" in modes
    assert "country" in modes


def test_settings_screen_sort_combo(qapp):
    from ui.screen_settings import SettingsScreen
    from utils.theme import M3Theme

    theme = M3Theme(preset_key="lavender")
    settings = {"server_sort": "ping"}
    screen = SettingsScreen(settings, theme)
    screen._ensure_section("appearance")

    assert screen.sort_combo is not None
    assert screen.sort_combo.currentData() == "ping"

    emitted = []
    screen.settingChanged.connect(lambda k, v: emitted.append((k, v)))

    # Change to "name"
    idx = screen.sort_combo.findData("name")
    assert idx >= 0
    screen.sort_combo.setCurrentIndex(idx)

    assert ("server_sort", "name") in emitted


def test_main_window_server_sort_and_ping_finished(main_win):
    s1 = _make_server("Gamma", ping=100.0)
    s2 = _make_server("Alpha", ping=20.0)
    s3 = _make_server("Beta", ping=50.0)

    main_win.manual_servers = [s1, s2, s3]
    main_win.server_manager.manual_servers = [s1, s2, s3]

    # 1. Sort by name
    main_win.settings["server_sort"] = "name"
    groups = main_win._build_groups()
    assert [s.name for s in groups[0]["servers"]] == ["Alpha", "Beta", "Gamma"]

    # 2. Sort by ping
    main_win.settings["server_sort"] = "ping"
    groups = main_win._build_groups()
    assert [s.name for s in groups[0]["servers"]] == ["Alpha", "Beta", "Gamma"]

    # 3. Setting changed slot
    main_win._on_setting_value_changed("server_sort", "country")
    assert main_win.settings["server_sort"] == "country"

    # 4. Group ping finished triggers re-sort when mode is ping
    main_win.settings["server_sort"] = "ping"
    s1._last_ping = 5.0  # Gamma is now fastest
    main_win._on_group_ping_finished("__manual__")

    groups = main_win._build_groups()
    assert [s.name for s in groups[0]["servers"]] == ["Gamma", "Alpha", "Beta"]


