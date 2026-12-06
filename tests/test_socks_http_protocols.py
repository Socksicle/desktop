"""Unit tests for SOCKS5/SOCKS4 and HTTP/HTTPS outbound protocols."""
import base64

from ui.config_tag_badge import build_badge_texts
from utils.engines.singbox_config import _generate_config as singbox_generate
from utils.engines.xray_engine import _generate_config as xray_generate
from utils.server_model import ProxyProtocol, Server


def test_parse_socks_variants():
    s1 = Server.from_link("socks5://alice:s3cr3t@203.0.113.5:1080?uot=1#My%20SOCKS")
    assert s1 is not None
    assert s1.protocol == ProxyProtocol.SOCKS
    assert s1.method == "5"
    assert s1.username == "alice"
    assert s1.password == "s3cr3t"
    assert s1.host == "203.0.113.5"
    assert s1.port == 1080
    assert s1.udp_over_tcp is True
    assert s1.name == "My SOCKS"
    assert s1.display_protocol == "SOCKS5"

    # Base64 userinfo variant (common in v2rayN/Shadowrocket)
    ui_b64 = base64.urlsafe_b64encode(b"bob:pw").decode("ascii").rstrip("=")
    s2 = Server.from_link(f"socks://{ui_b64}@[2001:db8::1]:1081#IPv6Socks")
    assert s2 is not None
    assert s2.username == "bob"
    assert s2.password == "pw"
    assert s2.host == "2001:db8::1"
    assert s2.port == 1081

    # SOCKS4a without auth
    s3 = Server.from_link("socks4a://198.51.100.2:4145#OldSocks")
    assert s3 is not None
    assert s3.method == "4a"
    assert s3.display_protocol == "SOCKS4A"

    # Invalid port
    assert Server.from_link("socks5://203.0.113.5:99999#Bad") is None


def test_parse_http_and_https_variants():
    h1 = Server.from_link("http://user%401:p%3Aw@203.0.113.8:8080/proxy#CorpHTTP")
    assert h1 is not None
    assert h1.protocol == ProxyProtocol.HTTP
    assert h1.username == "user@1"
    assert h1.password == "p:w"
    assert h1.host == "203.0.113.8"
    assert h1.port == 8080
    assert h1.path == "/proxy"
    assert h1.security == "none"
    assert h1.display_protocol == "HTTP"

    h2 = Server.from_link("https-proxy://203.0.113.9:8443?sni=proxy.example.com&insecure=1#TLSProxy")
    assert h2 is not None
    assert h2.protocol == ProxyProtocol.HTTP
    assert h2.security == "tls"
    assert h2.server_name == "proxy.example.com"
    assert h2.insecure is True
    assert h2.display_protocol == "HTTPS"


def test_server_dict_roundtrip_preserves_socks_and_http_fields():
    srv = Server.from_link("socks5://u1:p1@203.0.113.10:1080#Node1")
    restored = Server.from_dict(srv.to_dict())
    assert restored.protocol == ProxyProtocol.SOCKS
    assert restored.username == "u1"
    assert restored.password == "p1"
    assert restored.method == "5"
    assert restored.unique_key == "socks:u1@203.0.113.10:1080"


def test_singbox_outbound_generation_for_socks_and_http():
    socks_srv = Server.from_link("socks5://u1:p1@203.0.113.10:1080?udp_over_tcp=true#S1")
    cfg_s = singbox_generate(socks_srv, 1080)
    proxy_s = next(o for o in cfg_s["outbounds"] if o["tag"] == "proxy")
    assert proxy_s == {
        "type": "socks",
        "tag": "proxy",
        "server": "203.0.113.10",
        "server_port": 1080,
        "version": "5",
        "username": "u1",
        "password": "p1",
        "udp_over_tcp": True,
        "domain_resolver": "local-dns",
    }

    https_srv = Server.from_link("https-proxy://u2:p2@203.0.113.11:443/p?sni=cdn.example.com&insecure=1#H1")
    cfg_h = singbox_generate(https_srv, 1080)
    proxy_h = next(o for o in cfg_h["outbounds"] if o["tag"] == "proxy")
    assert proxy_h == {
        "type": "http",
        "tag": "proxy",
        "server": "203.0.113.11",
        "server_port": 443,
        "username": "u2",
        "password": "p2",
        "path": "/p",
        "domain_resolver": "local-dns",
        "tls": {
            "enabled": True,
            "server_name": "cdn.example.com",
            "insecure": True,
        },
    }


def test_xray_outbound_generation_for_socks_and_http():
    socks_srv = Server.from_link("socks5://u1:p1@203.0.113.10:1080#S1")
    cfg_s = xray_generate(socks_srv, 1080)
    proxy_s = next(o for o in cfg_s["outbounds"] if o["tag"] == "proxy")
    assert proxy_s["protocol"] == "socks"
    assert proxy_s["settings"]["servers"][0] == {
        "address": "203.0.113.10",
        "port": 1080,
        "users": [{"user": "u1", "pass": "p1"}],
    }

    https_srv = Server.from_link("https-proxy://203.0.113.11:443?sni=edge.example.com#H1")
    cfg_h = xray_generate(https_srv, 1080)
    proxy_h = next(o for o in cfg_h["outbounds"] if o["tag"] == "proxy")
    assert proxy_h["protocol"] == "http"
    assert proxy_h["streamSettings"]["security"] == "tls"
    assert proxy_h["streamSettings"]["tlsSettings"]["serverName"] == "edge.example.com"


def test_config_tag_badge_for_socks_and_http():
    s = Server.from_link("socks5://u:p@203.0.113.1:1080#S")
    assert build_badge_texts(s) == ("SOCKS5", "SOCKS5 · Auth · TCP:1080")

    h = Server.from_link("https-proxy://203.0.113.2:443#H")
    assert build_badge_texts(h) == ("HTTPS", "HTTPS · TLS · TCP:443")

    ssh_pwd = Server.from_link("ssh://root:pw@203.0.113.3:22#SSH1")
    assert build_badge_texts(ssh_pwd) == ("SSH", "SSH · Auth · TCP:22")


def test_ssh_link_parsing_roundtrip_and_singbox_outbound():
    pem = "-----BEGIN OPENSSH PRIVATE KEY-----\nAAAA\n-----END OPENSSH PRIVATE KEY-----"
    pk_b64 = base64.urlsafe_b64encode(pem.encode("utf-8")).decode("ascii").rstrip("=")
    hk = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAITest"
    srv = Server.from_link(
        f"ssh://deploy@203.0.113.20:2222?pk={pk_b64}&passphrase=unlock&host_key={hk}&client_version=SSH-2.0-Test#ProdSSH"
    )
    assert srv is not None
    assert srv.protocol == ProxyProtocol.SSH
    assert srv.username == "deploy"
    assert srv.host == "203.0.113.20"
    assert srv.port == 2222
    assert srv.private_key == pem
    assert srv.private_key_passphrase == "unlock"
    assert srv.host_key == [hk]
    assert srv.client_version == "SSH-2.0-Test"
    assert srv.display_protocol == "SSH"
    assert build_badge_texts(srv) == ("SSH", "SSH · Key · TCP:2222")

    restored = Server.from_dict(srv.to_dict())
    assert restored.protocol == ProxyProtocol.SSH
    assert restored.private_key == pem
    assert restored.private_key_passphrase == "unlock"
    assert restored.host_key == [hk]
    assert restored.client_version == "SSH-2.0-Test"

    cfg = singbox_generate(srv, 1080)
    proxy_out = next(o for o in cfg["outbounds"] if o["tag"] == "proxy")
    assert proxy_out == {
        "type": "ssh",
        "tag": "proxy",
        "server": "203.0.113.20",
        "server_port": 2222,
        "user": "deploy",
        "private_key": pem,
        "private_key_passphrase": "unlock",
        "host_key": [hk],
        "client_version": "SSH-2.0-Test",
        "domain_resolver": "local-dns",
    }

    assert Server.from_link("ssh://203.0.113.20:99999#Bad") is None


def test_anytls_link_parsing_roundtrip_and_singbox_outbound():
    srv = Server.from_link(
        "anytls://secretpass@203.0.113.30:8443/?sni=cdn.example.com&insecure=1&fp=firefox&alpn=h2,http/1.1#AnyTLS-Node"
    )
    assert srv is not None
    assert srv.protocol == ProxyProtocol.ANYTLS
    assert srv.password == "secretpass"
    assert srv.host == "203.0.113.30"
    assert srv.port == 8443
    assert srv.server_name == "cdn.example.com"
    assert srv.insecure is True
    assert srv.fingerprint == "firefox"
    assert srv.alpn == ["h2", "http/1.1"]
    assert srv.name == "AnyTLS-Node"
    assert srv.display_protocol == "ANYTLS"
    assert build_badge_texts(srv) == ("ANYTLS", "ANYTLS · TLS · TCP:8443")

    restored = Server.from_dict(srv.to_dict())
    assert restored.protocol == ProxyProtocol.ANYTLS
    assert restored.password == "secretpass"
    assert restored.server_name == "cdn.example.com"
    assert restored.alpn == ["h2", "http/1.1"]

    cfg = singbox_generate(srv, 1080)
    proxy_out = next(o for o in cfg["outbounds"] if o["tag"] == "proxy")
    assert proxy_out == {
        "type": "anytls",
        "tag": "proxy",
        "server": "203.0.113.30",
        "server_port": 8443,
        "password": "secretpass",
        "domain_resolver": "local-dns",
        "tls": {
            "enabled": True,
            "server_name": "cdn.example.com",
            "utls": {"enabled": True, "fingerprint": "firefox"},
            "alpn": ["h2", "http/1.1"],
            "insecure": True,
        },
    }

    assert Server.from_link("anytls://203.0.113.30:99999#Bad") is None
