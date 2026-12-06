"""Unit tests for LAN Proxy Gateway utilities, engine configs, settings wiring, and UI."""
import socket
from unittest import mock

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QDialog

from utils.connection_manager import ConnectionManager
from utils.engines.base import EngineType
from utils.engines.engine_manager import get_engine
from utils.engines.singbox_config import _generate_config as singbox_generate
from utils.engines.xray_engine import _generate_config as xray_generate
from utils.lan_utils import (
    DEFAULT_LAN_PORT,
    build_socks5_uri,
    generate_lan_password,
    get_lan_ips,
    get_primary_lan_ip,
)
from utils.server_model import ProxyProtocol, Server


def _sample_server() -> Server:
    return Server(
        name="TestNode",
        host="203.0.113.10",
        port=443,
        protocol=ProxyProtocol.VLESS,
        uuid="11111111-1111-1111-1111-111111111111",
    )


def test_lan_ip_discovery_filters_loopback_linklocal_and_tun(monkeypatch):
    fake_sock = mock.MagicMock()
    fake_sock.__enter__.return_value = fake_sock
    fake_sock.getsockname.return_value = ("172.19.0.1", 12345)  # sing-box TUN IP

    monkeypatch.setattr("utils.lan_utils.socket.socket", lambda *a, **kw: fake_sock)
    monkeypatch.setattr(
        "utils.lan_utils.socket.getaddrinfo",
        lambda *a, **kw: [
            (socket.AF_INET, socket.SOCK_STREAM, 0, "", ("127.0.0.1", 0)),
            (socket.AF_INET, socket.SOCK_STREAM, 0, "", ("169.254.10.20", 0)),
            (socket.AF_INET, socket.SOCK_STREAM, 0, "", ("172.19.0.1", 0)),
            (socket.AF_INET, socket.SOCK_STREAM, 0, "", ("10.0.0.5", 0)),
            (socket.AF_INET, socket.SOCK_STREAM, 0, "", ("192.168.1.100", 0)),
        ],
    )

    ips = get_lan_ips()
    assert ips == ["192.168.1.100", "10.0.0.5"]
    assert get_primary_lan_ip() == "192.168.1.100"


def test_lan_ip_discovery_prefers_default_route_ip(monkeypatch):
    fake_sock = mock.MagicMock()
    fake_sock.__enter__.return_value = fake_sock
    fake_sock.getsockname.return_value = ("10.20.30.40", 54321)

    monkeypatch.setattr("utils.lan_utils.socket.socket", lambda *a, **kw: fake_sock)
    monkeypatch.setattr(
        "utils.lan_utils.socket.getaddrinfo",
        lambda *a, **kw: [
            (socket.AF_INET, socket.SOCK_STREAM, 0, "", ("192.168.56.1", 0)),  # e.g. VirtualBox
            (socket.AF_INET, socket.SOCK_STREAM, 0, "", ("10.20.30.40", 0)),
        ],
    )

    assert get_primary_lan_ip() == "10.20.30.40"


def test_build_socks5_uri_and_password_generation():
    assert build_socks5_uri("192.168.1.100", 2080) == "socks5://192.168.1.100:2080#Socksicle%20LAN"
    uri_auth = build_socks5_uri("192.168.1.100", 2080, username="user@1", password="p:w/d")
    assert uri_auth == "socks5://user%401:p%3Aw%2Fd@192.168.1.100:2080#Socksicle%20LAN"

    pwd = generate_lan_password(12)
    assert len(pwd) == 12
    assert pwd.isalnum()


def test_singbox_lan_inbound_disabled_noauth_and_auth():
    srv = _sample_server()

    cfg_off = singbox_generate(srv, 1080, lan_enabled=False)
    assert [i["tag"] for i in cfg_off["inbounds"]] == ["mixed-in"]

    cfg_open = singbox_generate(srv, 1080, lan_enabled=True, lan_port=2080)
    assert [i["tag"] for i in cfg_open["inbounds"]] == ["mixed-in", "lan-in"]
    lan_in = cfg_open["inbounds"][1]
    assert lan_in == {
        "type": "mixed",
        "tag": "lan-in",
        "listen": "0.0.0.0",
        "listen_port": 2080,
    }

    cfg_auth = singbox_generate(
        srv, 1080, tun_mode=True,
        lan_enabled=True, lan_port=2081,
        lan_auth_enabled=True, lan_username="alice", lan_password="secret",
    )
    tags = [i["tag"] for i in cfg_auth["inbounds"]]
    assert "tun-in" in tags and "mixed-in" in tags and "lan-in" in tags
    lan_in_auth = next(i for i in cfg_auth["inbounds"] if i["tag"] == "lan-in")
    assert lan_in_auth["listen"] == "0.0.0.0"
    assert lan_in_auth["listen_port"] == 2081
    assert lan_in_auth["users"] == [{"username": "alice", "password": "secret"}]


def test_singbox_and_xray_reject_invalid_lan_config():
    srv = _sample_server()
    with pytest.raises(ValueError, match="differ"):
        singbox_generate(srv, 1080, lan_enabled=True, lan_port=1080)
    with pytest.raises(ValueError, match="username and password"):
        singbox_generate(srv, 1080, lan_enabled=True, lan_port=2080,
                         lan_auth_enabled=True, lan_username="alice", lan_password="")

    with pytest.raises(ValueError, match="differ"):
        xray_generate(srv, 1080, lan_enabled=True, lan_port=1080)
    with pytest.raises(ValueError, match="username and password"):
        xray_generate(srv, 1080, lan_enabled=True, lan_port=2080,
                      lan_auth_enabled=True, lan_username="", lan_password="pw")


def test_xray_lan_inbound_noauth_and_auth():
    srv = _sample_server()
    cfg_open = xray_generate(srv, 1080, lan_enabled=True, lan_port=2080)
    lan_in = next(i for i in cfg_open["inbounds"] if i["tag"] == "socks-lan-in")
    assert lan_in["listen"] == "0.0.0.0"
    assert lan_in["port"] == 2080
    assert lan_in["protocol"] == "socks"
    assert lan_in["settings"] == {"udp": True, "auth": "noauth"}

    cfg_auth = xray_generate(
        srv, 1080, lan_enabled=True, lan_port=2080,
        lan_auth_enabled=True, lan_username="bob", lan_password="pw1",
    )
    lan_in_auth = next(i for i in cfg_auth["inbounds"] if i["tag"] == "socks-lan-in")
    assert lan_in_auth["settings"] == {
        "udp": True,
        "auth": "password",
        "accounts": [{"user": "bob", "pass": "pw1"}],
    }


def test_connection_manager_applies_and_carries_over_lan_settings():
    cm = ConnectionManager()
    cm.apply_settings({
        "local_port": 1080,
        "lan_enabled": True,
        "lan_port": 2085,
        "lan_auth_enabled": True,
        "lan_username": "lanuser",
        "lan_password": "lanpassword",
    })
    assert cm._engine.lan_enabled is True
    assert cm._engine.lan_port == 2085
    assert cm._engine.lan_auth_enabled is True
    assert cm._engine.lan_username == "lanuser"
    assert cm._engine.lan_password == "lanpassword"

    xray = get_engine(EngineType.XRAY)
    cm.switch_engine(xray)
    assert cm._engine.lan_enabled is True
    assert cm._engine.lan_port == 2085
    assert cm._engine.lan_auth_enabled is True
    assert cm._engine.lan_username == "lanuser"
    assert cm._engine.lan_password == "lanpassword"


def test_settings_screen_lan_section_and_qr_dialog(qapp, monkeypatch):
    from ui.qr_overlay_dialog import show_lan_qr_dialog
    from ui.screen_settings import SettingsScreen
    from utils.theme import M3Theme

    monkeypatch.setattr("ui.screen_settings.get_primary_lan_ip", lambda: "192.168.1.100")

    theme = M3Theme(preset_key="lavender")
    settings = {"theme_preset": "lavender", "local_port": 1080, "lan_port": DEFAULT_LAN_PORT}
    screen = SettingsScreen(settings, theme)
    screen.show()
    emitted = []
    screen.settingChanged.connect(lambda k, v: emitted.append((k, v)))

    screen.open_section("lan", "LAN Proxy", animated=False)
    assert screen.sw_lan_enabled is not None
    assert not screen.lan_details_box.isVisible()

    QTest.mouseClick(screen.sw_lan_enabled, Qt.LeftButton)
    assert screen.lan_details_box.isVisible()
    assert screen.lbl_lan_addr.text() == "192.168.1.100:2080"
    assert ("lan_enabled", True) in emitted

    QTest.mouseClick(screen.sw_lan_auth, Qt.LeftButton)
    assert screen.lan_auth_box.isVisible()
    assert screen.edit_lan_user.text() == "socksicle"
    assert len(screen.edit_lan_pass.text()) >= 8

    screen.lan_port_spin.setValue(1080)
    assert screen.lbl_lan_port_warn.isVisible()

    with mock.patch.object(QDialog, "exec", return_value=QDialog.Accepted) as exec_mock:
        show_lan_qr_dialog("socks5://192.168.1.100:2080", "192.168.1.100:2080", theme, screen, auth_enabled=True)
        assert exec_mock.call_count == 1
