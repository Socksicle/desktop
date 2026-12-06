"""Tests for Smart Search filters: proto:, country:, ping:, offline, and free text."""
import time
import pytest
from utils.server_model import Server, ProxyProtocol
from utils.server_filter import (
    parse_search_query,
    matches_server,
    filter_servers,
)


@pytest.fixture
def sample_servers():
    s_vless_de = Server(
        name="DE Fast VLESS",
        host="1.1.1.1",
        protocol=ProxyProtocol.VLESS,
        country_code="DE",
        flag_emoji="🇩🇪",
    )
    setattr(s_vless_de, "_last_ping", 45.0)

    s_ss_us = Server(
        name="US Shadowsocks Node",
        host="2.2.2.2",
        protocol=ProxyProtocol.SHADOWSOCKS,
        country_code="US",
        flag_emoji="🇺🇸",
    )
    setattr(s_ss_us, "_last_ping", 180.0)

    s_hy2_nl = Server(
        name="NL Hysteria Turbo",
        host="3.3.3.3",
        protocol=ProxyProtocol.HYSTERIA2,
        country_code="NL",
        flag_emoji="🇳🇱",
    )
    setattr(s_hy2_nl, "_last_ping", 80.0)

    s_dead_vless = Server(
        name="FR Dead VLESS",
        host="4.4.4.4",
        protocol=ProxyProtocol.VLESS,
        country_code="FR",
        flag_emoji="🇫🇷",
    )
    setattr(s_dead_vless, "_last_ping", -1.0)

    s_expired = Server(
        name="Expired SG Node",
        host="5.5.5.5",
        protocol=ProxyProtocol.TROJAN,
        country_code="SG",
        flag_emoji="🇸🇬",
        expires_at=int(time.time() - 3600),
    )
    setattr(s_expired, "_last_ping", 50.0)

    s_unpinged = Server(
        name="JP Fresh Node",
        host="6.6.6.6",
        protocol=ProxyProtocol.VMESS,
        country_code="JP",
        flag_emoji="🇯🇵",
    )
    setattr(s_unpinged, "_last_ping", None)

    return [s_vless_de, s_ss_us, s_hy2_nl, s_dead_vless, s_expired, s_unpinged]


def test_parse_search_query_empty():
    parsed = parse_search_query("")
    assert parsed.is_empty
    parsed2 = parse_search_query("   ")
    assert parsed2.is_empty


def test_parse_smart_filters():
    q = "proto:vless country:DE ping:<100 offline"
    parsed = parse_search_query(q)
    assert parsed.protocols == ["vless"]
    assert len(parsed.countries) == 1
    assert parsed.countries[0][0] == "DE"
    assert parsed.pings == [("<", 100.0)]
    assert parsed.offline is True
    assert parsed.text_terms == []


def test_parse_smart_filters_with_commas_and_spaces():
    q = "proto:vless, country:Germany, ping: < 150ms, offline"
    parsed = parse_search_query(q)
    assert parsed.protocols == ["vless"]
    assert parsed.countries[0][0] == "DE"
    assert parsed.pings == [("<", 150.0)]
    assert parsed.offline is True


def test_filter_by_protocol(sample_servers):
    res_vless = filter_servers(sample_servers, "proto:vless")
    assert {s.name for s in res_vless} == {"DE Fast VLESS", "FR Dead VLESS"}

    res_ss = filter_servers(sample_servers, "proto:ss")
    assert {s.name for s in res_ss} == {"US Shadowsocks Node"}

    res_hy2 = filter_servers(sample_servers, "proto:hy2")
    assert {s.name for s in res_hy2} == {"NL Hysteria Turbo"}


def test_filter_by_country(sample_servers):
    res_de = filter_servers(sample_servers, "country:DE")
    assert {s.name for s in res_de} == {"DE Fast VLESS"}

    res_germany = filter_servers(sample_servers, "country:germany")
    assert {s.name for s in res_germany} == {"DE Fast VLESS"}

    res_us = filter_servers(sample_servers, "country:US")
    assert {s.name for s in res_us} == {"US Shadowsocks Node"}


def test_filter_by_ping(sample_servers):
    res_under_100 = filter_servers(sample_servers, "ping:<100")
    # Only active reachable servers with 0 <= ping < 100
    assert {s.name for s in res_under_100} == {"DE Fast VLESS", "NL Hysteria Turbo"}

    res_over_100 = filter_servers(sample_servers, "ping:>100")
    assert {s.name for s in res_over_100} == {"US Shadowsocks Node"}

    # Unreachable (-1) and un-pinged (None) should never match numeric ping
    assert not any(s.name == "FR Dead VLESS" for s in res_under_100)
    assert not any(s.name == "JP Fresh Node" for s in res_under_100)
    assert not any(s.name == "FR Dead VLESS" for s in res_over_100)


def test_filter_offline(sample_servers):
    res_offline = filter_servers(sample_servers, "offline")
    # FR Dead VLESS has _last_ping = -1, Expired SG Node is expired
    assert "FR Dead VLESS" in {s.name for s in res_offline}
    assert "Expired SG Node" in {s.name for s in res_offline}
    assert "DE Fast VLESS" not in {s.name for s in res_offline}

    # is:offline syntax
    res_is_offline = filter_servers(sample_servers, "is:offline")
    assert {s.name for s in res_offline} == {s.name for s in res_is_offline}


def test_combined_filters(sample_servers):
    # VLESS in Germany with ping < 100
    res = filter_servers(sample_servers, "proto:vless country:de ping:<100")
    assert {s.name for s in res} == {"DE Fast VLESS"}

    # VLESS with ping < 100, but in FR
    res_fr = filter_servers(sample_servers, "proto:vless country:fr ping:<100")
    assert len(res_fr) == 0

    # Offline VLESS
    res_off_vless = filter_servers(sample_servers, "proto:vless offline")
    assert {s.name for s in res_off_vless} == {"FR Dead VLESS"}


def test_free_text_search_remains_functional(sample_servers):
    # Searching by name substring
    res = filter_servers(sample_servers, "Turbo")
    assert {s.name for s in res} == {"NL Hysteria Turbo"}

    # Searching by host
    res_ip = filter_servers(sample_servers, "2.2.2.2")
    assert {s.name for s in res_ip} == {"US Shadowsocks Node"}

    # Combining free text with smart filter
    res_comb = filter_servers(sample_servers, "Fast proto:vless")
    assert {s.name for s in res_comb} == {"DE Fast VLESS"}


def test_server_list_panel_integration(main_win):
    """Test smart search in ServerListPanel with real-time UI updates."""
    panel = main_win.server_panel

    s1 = Server(name="DE VLESS Node", host="10.0.0.1", protocol=ProxyProtocol.VLESS, country_code="DE", flag_emoji="🇩🇪")
    setattr(s1, "_last_ping", 30.0)
    s2 = Server(name="US SS Node", host="10.0.0.2", protocol=ProxyProtocol.SHADOWSOCKS, country_code="US", flag_emoji="🇺🇸")
    setattr(s2, "_last_ping", 150.0)
    s3 = Server(name="NL Dead Node", host="10.0.0.3", protocol=ProxyProtocol.VLESS, country_code="NL", flag_emoji="🇳🇱")
    setattr(s3, "_last_ping", -1.0)

    panel.refresh([s1, s2, s3], None)

    # 1. proto:vless
    panel.set_query("proto:vless")
    visible_names = [item.server.name for item in panel._server_items if not item.isHidden()]
    assert visible_names == ["DE VLESS Node", "NL Dead Node"]

    # 2. ping:<50
    panel.set_query("ping:<50")
    visible_names = [item.server.name for item in panel._server_items if not item.isHidden()]
    assert visible_names == ["DE VLESS Node"]

    # 3. offline
    panel.set_query("offline")
    visible_names = [item.server.name for item in panel._server_items if not item.isHidden()]
    assert visible_names == ["NL Dead Node"]

    # 4. country:US
    panel.set_query("country:US")
    visible_names = [item.server.name for item in panel._server_items if not item.isHidden()]
    assert visible_names == ["US SS Node"]

    # 5. Clear query
    panel.set_query("")
    visible_names = [item.server.name for item in panel._server_items if not item.isHidden()]
    assert len(visible_names) == 3
