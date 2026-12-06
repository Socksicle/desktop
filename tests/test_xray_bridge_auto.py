"""Tests for automatic core selection and xray-bridge routing."""

import unittest
from unittest.mock import patch, MagicMock

from utils.server_model import Server, ProxyProtocol
from utils.engines.common import needs_xray_bridge
from utils.engines.singbox_config import _build_node_outbound, _generate_config
from utils.engines.singbox_engine import SingBoxEngine
from utils.engines.xray_engine import _build_xray_stream_settings


class NeedsXrayBridgeTest(unittest.TestCase):
    def test_transports_triggering_bridge(self):
        for tr in ("xhttp", "splithttp", "kcp", "mkcp", "XHTTP", "MKCP"):
            s = Server(name="test", protocol=ProxyProtocol.VLESS, host="1.1.1.1", port=443, transport=tr)
            self.assertTrue(needs_xray_bridge(s), f"Transport {tr} should trigger xray bridge")

    def test_tcp_header_type_triggers_bridge(self):
        s_http = Server(name="test", protocol=ProxyProtocol.VMESS, host="1.1.1.1", port=443, transport="tcp", header_type="http")
        self.assertTrue(needs_xray_bridge(s_http))

        s_none = Server(name="test", protocol=ProxyProtocol.VMESS, host="1.1.1.1", port=443, transport="tcp", header_type="none")
        self.assertFalse(needs_xray_bridge(s_none))

        s_empty = Server(name="test", protocol=ProxyProtocol.VMESS, host="1.1.1.1", port=443, transport="tcp", header_type="")
        self.assertFalse(needs_xray_bridge(s_empty))

    def test_cert_pinning_and_name_verification(self):
        for proto in (ProxyProtocol.VLESS, ProxyProtocol.VMESS, ProxyProtocol.TROJAN):
            s_pcs = Server(name="test", protocol=proto, host="1.1.1.1", port=443, pinned_peer_cert_sha256="abc123sha")
            self.assertTrue(needs_xray_bridge(s_pcs))

            s_pcn = Server(name="test", protocol=proto, host="1.1.1.1", port=443, verify_peer_cert_by_name="example.com")
            self.assertTrue(needs_xray_bridge(s_pcn))

            # Dict / extra fields pcs / vcn
            d_pcs = {"protocol": proto.value, "host": "1.1.1.1", "port": 443, "pcs": "somehash"}
            self.assertTrue(needs_xray_bridge(d_pcs))

            d_vcn = {"protocol": proto.value, "host": "1.1.1.1", "port": 443, "vcn": "example.com"}
            self.assertTrue(needs_xray_bridge(d_vcn))

            s_plain = Server(name="test", protocol=proto, host="1.1.1.1", port=443)
            self.assertFalse(needs_xray_bridge(s_plain))

        # Cert pinning ignored for shadowsocks in needs_xray_bridge
        s_ss = Server(name="test", protocol=ProxyProtocol.SHADOWSOCKS, host="1.1.1.1", port=8388, pinned_peer_cert_sha256="abc")
        self.assertFalse(needs_xray_bridge(s_ss))

    def test_reality_with_spider_x_does_not_trigger_bridge(self):
        # 3x-ui default links with spx=/ must stay native in sing-box
        s_reality = Server(
            name="test",
            protocol=ProxyProtocol.VLESS,
            host="1.1.1.1",
            port=443,
            security="reality",
            public_key="abc",
            short_id="1234",
            server_name="example.com",
            transport="tcp",
        )
        setattr(s_reality, "spider_x", "/")
        self.assertFalse(needs_xray_bridge(s_reality))


class XrayEngineStreamSettingsNormalizationTest(unittest.TestCase):
    def test_mkcp_and_splithttp_normalization(self):
        s_mkcp = Server(name="test", protocol=ProxyProtocol.VLESS, host="1.1.1.1", port=443, transport="mkcp")
        stream_kcp = _build_xray_stream_settings(s_mkcp)
        self.assertEqual(stream_kcp["network"], "kcp")

        s_splithttp = Server(name="test", protocol=ProxyProtocol.VLESS, host="1.1.1.1", port=443, transport="splithttp")
        stream_xhttp = _build_xray_stream_settings(s_splithttp)
        self.assertEqual(stream_xhttp["network"], "xhttp")


class SingBoxBridgeConfigGenerationTest(unittest.TestCase):
    def test_build_node_outbound_with_xray_bridge(self):
        s_kcp = Server(name="kcp_node", protocol=ProxyProtocol.VLESS, host="1.1.1.1", port=443, transport="kcp")
        # Without xray_port raises ValueError
        with self.assertRaises(ValueError):
            _build_node_outbound(s_kcp, hy2_insecure=False, xray_port=None)

        # With xray_port returns socks outbound to 127.0.0.1:port
        ob = _build_node_outbound(s_kcp, hy2_insecure=False, xray_port=20800)
        self.assertEqual(ob["type"], "socks")
        self.assertEqual(ob["server"], "127.0.0.1")
        self.assertEqual(ob["server_port"], 20800)

    def test_tun_mode_with_xray_port_routes_xray_process_to_direct_before_reject(self):
        s_kcp = Server(name="kcp_node", protocol=ProxyProtocol.VLESS, host="1.1.1.1", port=443, transport="kcp")
        cfg = _generate_config(
            s_kcp,
            local_port=1080,
            tun_mode=True,
            xray_port=20800,
        )
        rules = cfg["route"]["rules"]

        # Check xray process bypass rule
        xray_rule_idx = -1
        reject_rule_idx = -1
        for idx, r in enumerate(rules):
            if r.get("process_name") == ["xray", "xray.exe"] and r.get("outbound") == "direct":
                xray_rule_idx = idx
            if r.get("outbound") == "block" and ("ip_cidr" in r or "domain" in r):
                if reject_rule_idx == -1:
                    reject_rule_idx = idx

        self.assertNotEqual(xray_rule_idx, -1, "xray process_name direct rule must exist")
        if reject_rule_idx != -1:
            self.assertLess(xray_rule_idx, reject_rule_idx, "xray process rule must precede reject rules")


class SingBoxEngineBridgeLifecycleTest(unittest.TestCase):
    @patch("utils.engines.xray_engine._find_binary", return_value=None)
    def test_missing_xray_binary_gives_clean_error(self, mock_find):
        engine = SingBoxEngine()
        status_emissions = []
        engine.statusChanged.connect(lambda msg, is_err: status_emissions.append((msg, is_err)))

        s_xhttp = Server(name="test", protocol=ProxyProtocol.VLESS, host="1.1.1.1", port=443, transport="xhttp")
        ok = engine._start_xray_bridge(s_xhttp)
        self.assertFalse(ok)
        self.assertTrue(any("Xray" in msg and is_err for msg, is_err in status_emissions))

    @patch("utils.engines.xray_engine._find_binary", return_value="/bin/xray")
    @patch("utils.engines.xray_engine._generate_config", return_value={})
    @patch("subprocess.Popen")
    @patch("utils.engines.singbox_engine._secure_config_file")
    @patch("utils.engines.singbox_engine.write_pid_marker")
    def test_tls_dns_suppressed_for_xray_bridge(self, mock_write_pid, mock_sec, mock_popen, mock_gen_cfg, mock_find):
        engine = SingBoxEngine()
        engine.custom_dns = "tls://1.1.1.1"
        s_xhttp = Server(name="test", protocol=ProxyProtocol.VLESS, host="1.1.1.1", port=443, transport="xhttp")

        mock_proc = MagicMock()
        mock_proc.pid = 9999
        mock_popen.return_value = mock_proc

        ok = engine._start_xray_bridge(s_xhttp)
        self.assertTrue(ok)
        # Verify custom_dns passed to generate_xray_config is None (not "tls://1.1.1.1")
        mock_gen_cfg.assert_called_once()
        _, kwargs = mock_gen_cfg.call_args
        self.assertIsNone(kwargs.get("custom_dns"))
        engine._stop_xray_bridge()
