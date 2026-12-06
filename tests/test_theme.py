"""Unit tests for Material You (M3) Theme Engine."""
import unittest
from unittest.mock import patch, MagicMock
from PySide6.QtGui import QColor

from utils.theme import M3Theme, _rgb_to_lch


class M3ThemeTest(unittest.TestCase):

    def test_theme_tokens_presets_and_seed(self):
        theme = M3Theme(preset_key="lavender")
        tokens = [
            theme.primary, theme.on_primary, theme.primary_container, theme.on_primary_container,
            theme.inverse_primary, theme.secondary, theme.secondary_container, theme.tertiary,
            theme.surface, theme.surface_dim, theme.surface_bright, theme.surface_container,
            theme.surface_container_high, theme.surface_container_highest, theme.surface_variant,
            theme.surface_elevated, theme.on_surface, theme.on_surface_variant,
            theme.inverse_surface, theme.inverse_on_surface, theme.outline, theme.outline_variant,
            theme.error, theme.on_error, theme.error_container, theme.on_error_container,
            theme.success, theme.on_success, theme.success_container, theme.on_success_container,
            theme.warning, theme.on_warning, theme.warning_container, theme.on_warning_container,
            theme.scrim, theme.shadow,
        ]
        for tok in tokens:
            self.assertTrue(tok.startswith("#"))

        # Presets distinct palettes
        for preset_name in ("lavender", "ocean", "emerald", "coral", "amoled"):
            t = M3Theme(preset_key=preset_name)
            self.assertEqual(t.preset_key, preset_name)
            self.assertTrue(t.primary.startswith("#"))
            if preset_name == "amoled":
                self.assertEqual(t.surface, "#000000")

        # Custom seed generation
        theme_custom = M3Theme()
        theme_custom.generate_palette(QColor(255, 100, 50))
        self.assertTrue(theme_custom.primary.startswith("#"))
        self.assertTrue(theme_custom.on_primary.startswith("#"))

    def test_theme_specs_and_palettes(self):
        self.assertEqual(M3Theme(preset_key="ocean").spec, "2021")

        classic = M3Theme(preset_key="ocean")
        expressive = M3Theme(preset_key="ocean", spec="2025")
        self.assertGreater(_rgb_to_lch(QColor(classic.primary))[1], _rgb_to_lch(QColor(expressive.primary))[1])
        self.assertNotEqual(classic.tertiary, expressive.tertiary)
        self.assertNotEqual(classic.surface_container, expressive.surface_container)

        # Fallback to 2021
        theme_fallback = M3Theme(preset_key="ocean", spec="1999")
        self.assertEqual(theme_fallback.spec, "2021")
        self.assertEqual(theme_fallback.primary, classic.primary)

        # Warning hue tracks seed but stays amber (60 to 110 deg)
        hues = {key: _rgb_to_lch(QColor(M3Theme(preset_key=key).warning))[2] for key in ("emerald", "lavender", "ocean", "coral")}
        for hue in hues.values():
            self.assertGreaterEqual(hue, 60.0)
            self.assertLessEqual(hue, 110.0)
        self.assertGreater(hues["emerald"], hues["lavender"])

        # Spec 2021 vs 2025 wallpaper accents
        with patch("sys.platform", "linux"), \
             patch("utils.theme._get_preferred_scheme_type", return_value=None), \
             patch("utils.theme.M3Theme._get_linux_wallpaper_accent_color", return_value=(QColor("#5E798B"), "neutral", None)):
            t21 = M3Theme(preset_key="dynamic", spec="2021")
            self.assertGreater(_rgb_to_lch(QColor(t21.primary))[1], 20.0)

            t25 = M3Theme(preset_key="dynamic", spec="2025")
            self.assertLess(_rgb_to_lch(QColor(t25.primary))[1], 16.0)

    def test_theme_styles(self):
        theme = M3Theme(preset_key="ocean")
        filled_qss = theme.get_button_style("filled")
        self.assertIn(theme.primary, filled_qss)
        self.assertIn("QPushButton:hover", filled_qss)
        self.assertIn("QPushButton:pressed", filled_qss)
        self.assertIn("QPushButton:disabled", filled_qss)
        self.assertNotIn(theme.on_surface_variant, filled_qss)
        self.assertNotIn(f"background-color: {theme.outline}", filled_qss)

        tonal_qss = theme.get_button_style("tonal")
        self.assertIn(theme.secondary_container, tonal_qss)
        self.assertIn("QPushButton:hover", tonal_qss)
        self.assertIn("QPushButton:pressed", tonal_qss)
        self.assertIn("QPushButton:disabled", tonal_qss)
        self.assertNotIn(theme.surface_container_highest, tonal_qss)
        self.assertNotIn(theme.primary_container, tonal_qss)

        text_qss = theme.get_button_style("text")
        self.assertIn("transparent", text_qss)
        self.assertIn("QPushButton:hover", text_qss)
        self.assertIn("QPushButton:pressed", text_qss)
        self.assertIn("QPushButton:disabled", text_qss)

        outlined_qss = theme.get_button_style("outlined")
        self.assertIn("border", outlined_qss)
        self.assertIn("QPushButton:hover", outlined_qss)
        self.assertIn("QPushButton:pressed", outlined_qss)
        self.assertIn("QPushButton:disabled", outlined_qss)

        tt = M3Theme(preset_key="lavender").get_tooltip_style()
        self.assertIn("QToolTip", tt)
        self.assertIn(M3Theme(preset_key="lavender").on_surface, tt)

    @patch("utils.theme.M3Theme._get_windows_accent_color")
    def test_dynamic_windows_accent(self, mock_accent):
        mock_accent.return_value = QColor(0, 120, 215)
        theme = M3Theme(preset_key="dynamic")
        self.assertTrue(theme.primary.startswith("#"))

    def test_matugen_scheme_type_normalization_skips_auto(self):
        from utils.theme import _normalize_matugen_scheme_type, get_linux_wallpaper_accent_color, _WALLPAPER_ACCENT_CACHE

        self.assertIsNone(_normalize_matugen_scheme_type("auto"))
        self.assertIsNone(_normalize_matugen_scheme_type("unknown-scheme"))
        self.assertEqual(_normalize_matugen_scheme_type("neutral"), "scheme-neutral")
        self.assertEqual(_normalize_matugen_scheme_type("scheme-vibrant"), "scheme-vibrant")

        _WALLPAPER_ACCENT_CACHE["path"] = None
        _WALLPAPER_ACCENT_CACHE["result"] = None
        fake_stdout = '{"colors": {"primary": {"dark": {"color": "#f9ba72"}}, "surface": {"dark": {"color": "#18120c"}}}}'
        fake_res = MagicMock(returncode=0, stdout=fake_stdout, stderr="")
        with patch("utils.theme._detect_linux_wallpaper_path", return_value="/tmp/fake_wp.jpg"), \
             patch("os.path.getmtime", return_value=1234.0), \
             patch("shutil.which", return_value="/usr/bin/matugen"), \
             patch("utils.theme._get_preferred_scheme_type", return_value="auto"), \
             patch("subprocess.run", return_value=fake_res) as mock_run:
            accent, scheme_type, tokens = get_linux_wallpaper_accent_color(spec="2021")
            cmd = mock_run.call_args[0][0]
            self.assertNotIn("--type", cmd)
            self.assertEqual(accent.name(), "#f9ba72")
            self.assertEqual(scheme_type, "tonal-spot")
            self.assertEqual(tokens["surface"], "#18120c")

    def test_dominant_color_hue_window_beats_small_saturated_outlier(self):
        import tempfile
        from pathlib import Path
        from PySide6.QtGui import QImage
        from utils.theme import _extract_dominant_color_from_image

        with tempfile.TemporaryDirectory() as tmp:
            img_path = str(Path(tmp) / "warm_gold.png")
            img = QImage(64, 64, QImage.Format_RGB32)
            # Fill most of the image with varied warm yellow-gold shades across multiple 5-bit RGB bins
            for y in range(64):
                for x in range(64):
                    if y < 60:
                        img.setPixelColor(x, y, QColor(220 + (x % 3) * 10, 150 + (y % 3) * 10, 50 + (x % 2) * 10))
                    else:
                        # Small hyper-saturated red-orange strip at the bottom
                        img.setPixelColor(x, y, QColor(245, 55, 10))
            img.save(img_path)

            dom, _ = _extract_dominant_color_from_image(img_path)
            self.assertIsNotNone(dom)
            # Must pick warm yellow-gold (~30-45 deg HSV), not red-orange (~10 deg HSV)
            self.assertGreaterEqual(dom.hsvHue(), 25)

    def test_achromatic_custom_seed_produces_monochrome_palette(self):
        for hex_seed in ("#000000", "#808080", "#ffffff"):
            for spec in ("2021", "2025"):
                t = M3Theme(preset_key="custom", seed=QColor(hex_seed), spec=spec)
                for role in ("primary", "secondary", "tertiary", "surface", "surface_container", "on_surface"):
                    c = QColor(getattr(t, role))
                    self.assertEqual(c.red(), c.green(), f"{hex_seed} ({spec}) {role}={c.name()} not monochrome")
                    self.assertEqual(c.green(), c.blue(), f"{hex_seed} ({spec}) {role}={c.name()} not monochrome")


class ColorPickerDialogTest(unittest.TestCase):

    def test_color_picker_dialog_init_hex_edit_and_accept_reject(self):
        import sys
        from PySide6.QtWidgets import QApplication
        from ui.color_picker_dialog import ColorPickerDialog

        QApplication.instance() or QApplication(sys.argv)
        theme = M3Theme(preset_key="lavender")
        dlg = ColorPickerDialog(QColor("#4BA3E3"), theme=theme)
        self.assertEqual(dlg.selected_color().name(), "#4ba3e3")
        self.assertEqual(dlg.hex_input.text(), "#4BA3E3")

        dlg._on_hex_edited("ff7043")
        self.assertEqual(dlg.selected_color().name(), "#ff7043")

        dlg.accept()
        self.assertEqual(dlg._result, ColorPickerDialog.Accepted)

        dlg2 = ColorPickerDialog(QColor("#123456"), theme=theme)
        dlg2.reject()
        self.assertEqual(dlg2._result, ColorPickerDialog.Rejected)


class XDGPortalThemeTest(unittest.TestCase):

    @patch("utils.theme.read_portal_setting")
    def test_portal_color_scheme_and_accent_formats(self, mock_read):
        from utils.theme import get_portal_color_scheme, get_portal_accent_color
        for val in (1, 2, 0, None):
            mock_read.return_value = val
            self.assertEqual(get_portal_color_scheme(), val)

        # Float tuple
        mock_read.return_value = (0.2, 0.6, 1.0)
        self.assertAlmostEqual(get_portal_accent_color().redF(), 0.2, places=2)

        # Int tuple
        mock_read.return_value = (50, 150, 250)
        self.assertEqual(get_portal_accent_color().red(), 50)

        # Hex string
        mock_read.return_value = "#FF5722"
        self.assertEqual(get_portal_accent_color().name().upper(), "#FF5722")

        # Invalid
        mock_read.return_value = "invalid_color"
        self.assertIsNone(get_portal_accent_color())

    def test_read_portal_setting_bus_states(self):
        from utils.theme import read_portal_setting

        fake_bus = MagicMock(isConnected=MagicMock(return_value=True))
        with patch("PySide6.QtDBus.QDBusInterface") as mock_iface_cls:
            mock_iface = MagicMock(isValid=MagicMock(return_value=True))
            mock_reply = MagicMock(isValid=MagicMock(return_value=True), arguments=MagicMock(return_value=[1]))
            mock_iface.call.return_value = mock_reply
            mock_iface_cls.return_value = mock_iface

            val = read_portal_setting("org.freedesktop.appearance", "color-scheme", bus=fake_bus)
            self.assertEqual(val, 1)

        # Disconnected bus returns None
        fake_bus.isConnected.return_value = False
        self.assertIsNone(read_portal_setting("org.freedesktop.appearance", "color-scheme", bus=fake_bus))

    @patch("sys.platform", "linux")
    def test_linux_dynamic_accent_priority_and_fallback(self):
        # 1. Portal accent takes priority
        with patch("utils.theme.M3Theme._get_linux_portal_accent_color", return_value=QColor("#E91E63")), \
             patch("utils.theme.M3Theme._get_linux_wallpaper_accent_color", return_value=None):
            t_portal = M3Theme(preset_key="dynamic")
            self.assertEqual(t_portal.preset_key, "dynamic")
            self.assertTrue(t_portal.primary.startswith("#"))

        # 2. Wallpaper accent fallback
        with patch("utils.theme.M3Theme._get_linux_portal_accent_color", return_value=None), \
             patch("utils.theme.M3Theme._get_linux_wallpaper_accent_color", return_value=QColor("#C4BB8A")):
            t_wp = M3Theme(preset_key="dynamic")
            self.assertEqual(t_wp.preset_key, "dynamic")
            self.assertTrue(t_wp.primary.startswith("#"))

        # 3. Fallback to lavender when both missing
        with patch("utils.theme.M3Theme._get_linux_portal_accent_color", return_value=None), \
             patch("utils.theme.M3Theme._get_linux_wallpaper_accent_color", return_value=None):
            t_fb = M3Theme(preset_key="dynamic")
            self.assertEqual(t_fb.preset_key, "dynamic")
            self.assertEqual(t_fb.primary, M3Theme(preset_key="lavender").primary)


# ─── Standalone transition & seed tests ─────────────────────────────────────

def test_lerp_color_and_tokens():
    from ui.theme_transition import lerp_color_hex, lerp_theme_tokens

    assert lerp_color_hex("#000000", "#ffffff", 0.0) == "#000000"
    assert lerp_color_hex("#000000", "#ffffff", 1.0) == "#ffffff"
    # Linear-light gamma-corrected midpoint (50% luminance = ~188 in sRGB = #bcbcbc)
    assert lerp_color_hex("#000000", "#ffffff", 0.5) == "#bcbcbc"
    assert lerp_color_hex("#000000", "#ffffff", -1.0) == "#000000"
    assert lerp_color_hex("#000000", "#ffffff", 2.0) == "#ffffff"
    assert lerp_color_hex("not-a-color", "#ffffff", 0.5) == "#ffffff"

    # Ocean (#4BA3E3) <-> Coral (#FF7043) linear midpoint maintains brightness, avoiding dark muddy gray
    mid_oc = lerp_color_hex("#4BA3E3", "#FF7043", 0.5)
    assert mid_oc == "#c18cac"

    start = {"primary": "#000000", "surface": "#101010"}
    end = {"primary": "#ffffff", "surface": "#101010"}
    mid = lerp_theme_tokens(start, end, 0.5)
    assert mid["primary"] == "#bcbcbc"
    assert mid["surface"] == "#101010"
    assert lerp_theme_tokens(start, end, 0.0) == start
    assert lerp_theme_tokens(start, end, 1.0) == end


def test_hct_matches_material_reference():
    from utils.hct import rgb_to_hct

    cases = {
        (255, 0, 0): (27.408, 113.358, 53.233),
        (0, 255, 0): (142.140, 108.410, 87.737),
        (0, 0, 255): (282.788, 87.231, 32.303),
    }
    for rgb, expected in cases.items():
        for actual, wanted in zip(rgb_to_hct(*rgb), expected):
            assert abs(actual - wanted) < 0.01
    assert abs(rgb_to_hct(255, 255, 255)[2] - 100.0) < 0.01


def test_hct_blue_seed_keeps_its_hue_in_palette():
    from utils.hct import rgb_to_hct

    for hex_value in ("#0000FF", "#2962FF", "#0078D7"):
        seed = QColor(hex_value)
        theme = M3Theme(preset_key="custom", seed=seed)
        seed_hue = rgb_to_hct(seed.red(), seed.green(), seed.blue())[0]
        primary = QColor(theme.primary)
        primary_hue, _, primary_tone = rgb_to_hct(primary.red(), primary.green(), primary.blue())
        delta = abs((primary_hue - seed_hue + 180.0) % 360.0 - 180.0)
        assert delta < 4.0, f"{hex_value}: primary hue drifted {delta:.1f} deg"
        assert abs(primary_tone - 80.0) < 1.0


def test_hct_to_rgb_gamut_and_round_trip():
    from utils.hct import hct_to_rgb, rgb_to_hct

    for hue in (27.0, 142.0, 282.0):
        for tone in (20, 50, 80):
            rgb = hct_to_rgb(hue, 20.0, tone)
            assert rgb is not None
            h, c, t = rgb_to_hct(*rgb)
            assert abs(t - tone) < 0.2
            assert c <= 20.5
            assert abs((h - hue + 180.0) % 360.0 - 180.0) < 3.0

    # Saturated blue at tone 90 cannot stay in the sRGB gamut.
    assert hct_to_rgb(282.788, 87.230, 90.0) is None


def test_custom_seed_resolution():
    from PySide6.QtGui import QColor

    custom = M3Theme(preset_key="custom", seed=QColor("#4BA3E3"))
    assert custom.preset_key == "custom"
    assert custom.is_amoled is False
    assert custom.primary == M3Theme(preset_key="ocean").primary
    assert M3Theme(preset_key="custom", seed="#4BA3E3").primary == M3Theme(preset_key="ocean").primary
    assert M3Theme(preset_key="custom", seed="nope").primary == M3Theme(preset_key="lavender").primary
    assert M3Theme(preset_key="custom").primary == M3Theme(preset_key="lavender").primary


def test_dominant_color_extraction(tmp_path):
    from PySide6.QtGui import QImage, QColor
    from utils.theme import _extract_dominant_color_from_image

    img_path = str(tmp_path / "test_wp.png")
    img = QImage(64, 64, QImage.Format_RGB32)
    img.fill(QColor("#2E7D32"))
    img.setPixelColor(0, 0, QColor("#FF0000"))
    img.setPixelColor(1, 1, QColor("#0000FF"))
    img.save(img_path)

    dom, _ = _extract_dominant_color_from_image(img_path)
    assert dom is not None
    assert dom.isValid()
    assert 100 <= dom.hsvHue() <= 140

    # Monochrome black returns None
    img_black = str(tmp_path / "black_wp.png")
    img_b = QImage(32, 32, QImage.Format_RGB32)
    img_b.fill(QColor("#000000"))
    img_b.save(img_black)
    assert _extract_dominant_color_from_image(img_black)[0] is None


def test_dislike_analyzer():
    from utils.hct import DislikeAnalyzer, rgb_to_hct

    # 1. Official disliked criteria: HCT hue in 90..111, chroma > 16, tone < 65
    assert DislikeAnalyzer.is_disliked(100.0, 25.0, 50.0) is True

    # Dark olive (#706000) is disliked
    olive_h, olive_c, olive_t = rgb_to_hct(112, 96, 0)
    assert DislikeAnalyzer.is_disliked(olive_h, olive_c, olive_t) is True

    # 2. Not disliked cases:
    # Tone >= 65 is never disliked (light tones are not muddy)
    assert DislikeAnalyzer.is_disliked(100.0, 25.0, 65.0) is False
    assert DislikeAnalyzer.is_disliked(100.0, 25.0, 80.0) is False
    # Chroma <= 16 is neutral, not sickly
    assert DislikeAnalyzer.is_disliked(100.0, 16.0, 50.0) is False
    # Hues outside 90..111 are not disliked
    assert DislikeAnalyzer.is_disliked(89.0, 25.0, 50.0) is False
    assert DislikeAnalyzer.is_disliked(112.0, 25.0, 50.0) is False

    # Pure yellow (#FFD600) is tone ~86.7, chroma ~64.3 - NOT disliked
    yellow_h, yellow_c, yellow_t = rgb_to_hct(255, 214, 0)
    assert DislikeAnalyzer.is_disliked(yellow_h, yellow_c, yellow_t) is False

    # 3. fix_if_disliked raises tone to 70.0, keeping hue and chroma
    fixed_h, fixed_c, fixed_t = DislikeAnalyzer.fix_if_disliked(100.0, 25.0, 50.0)
    assert (fixed_h, fixed_c, fixed_t) == (100.0, 25.0, 70.0)

    # Non-disliked color remains unchanged
    assert DislikeAnalyzer.fix_if_disliked(100.0, 25.0, 80.0) == (100.0, 25.0, 80.0)


def test_yellow_and_gold_seed_preserves_chroma():
    from utils.hct import rgb_to_hct

    for seed_hex in ("#FFD600", "#FFC107", "#FFEB3B"):
        seed = QColor(seed_hex)
        theme = M3Theme(preset_key="custom", seed=seed)
        primary = QColor(theme.primary)
        _, primary_chroma, primary_tone = rgb_to_hct(primary.red(), primary.green(), primary.blue())

        # Primary must be vibrant yellow/gold, tone 80, not clamped down to beige (chroma 16)
        assert abs(primary_tone - 80.0) < 1.0
        assert primary_chroma > 35.0, f"{seed_hex}: primary chroma was clamped to {primary_chroma:.1f}"
        assert theme.primary != "#d2c6a1"
        assert theme.primary != "#d2c5a9"


def test_amoled_palette_is_pure_monochrome():
    from utils.theme import _rgb_to_lch
    from utils.hct import rgb_to_hct

    # Achromatic inputs must have 0 hue and 0 chroma
    for gray in (0, 50, 158, 180, 255):
        assert _rgb_to_lch(QColor(gray, gray, gray))[1] == 0.0
        assert _rgb_to_lch(QColor(gray, gray, gray))[2] == 0.0
        assert rgb_to_hct(gray, gray, gray)[0] == 0.0
        assert rgb_to_hct(gray, gray, gray)[1] == 0.0

    # In AMOLED mode, primary, secondary, and tertiary must have 0 chroma across both specs
    for spec in ("2021", "2025"):
        amoled = M3Theme(preset_key="amoled", spec=spec)
        assert amoled.surface == "#000000"
        for role_name in (
            "primary", "on_primary", "primary_container", "on_primary_container",
            "secondary", "on_secondary", "secondary_container", "on_secondary_container",
            "tertiary", "on_tertiary", "tertiary_container", "on_tertiary_container",
            "surface_bright", "surface_container", "surface_container_high",
            "surface_container_highest", "surface_variant",
            "on_surface", "on_surface_variant", "outline", "outline_variant",
        ):
            c = QColor(getattr(amoled, role_name))
            assert c.isValid()
            assert c.red() == c.green() == c.blue(), f"{role_name} in AMOLED ({spec}) is not monochrome: {c.name()}"


def test_matugen_import_harmonization_and_status_tokens():
    mock_tokens = {
        "primary": "#4CAF50",
        "surface": "#121212",
        "surface_container_high": "#222222",
    }
    with patch("sys.platform", "linux"), \
         patch("utils.theme.M3Theme._get_linux_wallpaper_accent_color", return_value=(QColor("#4CAF50"), "tonal-spot", mock_tokens)):
        t = M3Theme(preset_key="dynamic")
        assert t.primary == "#4CAF50"
        # success and warning status tokens must be generated, not left as lavender defaults
        assert t.success.startswith("#")
        assert t.on_success_container.startswith("#")
        assert t.warning.startswith("#")
        assert t.on_warning_container.startswith("#")
        assert t.surface_elevated.startswith("#")
        assert t.inverse_surface.startswith("#")
        assert t.scrim == "#000000"


if __name__ == "__main__":
    unittest.main()
