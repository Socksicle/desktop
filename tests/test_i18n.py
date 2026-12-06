"""Tests for multilingual UI support (utils.i18n + catalogs)."""
import pathlib
import re
import string

import pytest

from utils import i18n
from utils import i18n_en, i18n_ru, i18n_zh
from utils.i18n import get_language, set_language, tr, trn


@pytest.fixture(autouse=True)
def _restore_language():
    prev = get_language()
    yield
    set_language(prev)


def test_i18n_core_and_fallbacks(monkeypatch):
    # 1. Default language & normalization
    assert i18n.DEFAULT_LANGUAGE == "ru"
    assert set_language(None) == "ru"
    assert set_language("xx") == "ru"
    assert set_language(" EN ") == "en"
    assert get_language() == "en"

    # 2. Fallback chain across languages
    set_language("ru")
    assert tr("nav.settings") == "Настройки"
    assert tr("missing.key") == "missing.key"
    set_language("en")
    assert tr("nav.settings") == "Settings"
    set_language("zh")
    assert tr("nav.settings") == "设置"
    assert tr("missing.key") == "missing.key"
    set_language("he")
    assert tr("nav.settings") == "Настройки"  # Deactivated language falls back to default ru
    assert tr("missing.key") == "missing.key"

    # 3. Plural forms (trn)
    set_language("ru")
    assert trn("tray.nodes_added", 1).format(n=1) == "Добавлен 1 новый узел."
    assert trn("tray.nodes_added", 3).format(n=3) == "Добавлено 3 новых узла."
    assert trn("tray.nodes_added", 5).format(n=5) == "Добавлено 5 новых узлов."
    assert trn("tray.nodes_added", 21).format(n=21) == "Добавлен 21 новый узел."
    assert trn("sub.days_left", 1).format(n=1) == "Остался 1 день"
    assert trn("sub.days_left", 2).format(n=2) == "Осталось 2 дня"
    assert trn("routing.active_rules", 1).format(count=1) == "1 активное правило"
    assert trn("routing.active_rules", 3).format(count=3) == "3 активных правила"
    assert trn("routing.active_rules", 5).format(count=5) == "5 активных правил"
    assert trn("routing.active_rules", 21).format(count=21) == "21 активное правило"
    set_language("en")
    assert trn("tray.nodes_added", 1).format(n=1) == "Added 1 new node."
    assert trn("tray.nodes_added", 2).format(n=2) == "Added 2 new nodes."
    assert trn("routing.active_rules", 1).format(count=1) == "1 active rule"
    assert trn("routing.active_rules", 2).format(count=2) == "2 active rules"
    set_language("zh")
    assert trn("tray.nodes_added", 1).format(n=1) == "已添加 1 个新节点。"
    assert trn("tray.nodes_added", 5).format(n=5) == "已添加 5 个新节点。"
    assert trn("routing.active_rules", 1).format(count=1) == "1 条启用规则"

    # 4. Chinese fallback to English then Russian
    set_language("zh")
    monkeypatch.delitem(i18n_zh.STRINGS, "nav.settings")
    assert tr("nav.settings") == "Settings"
    monkeypatch.delitem(i18n_en.STRINGS, "nav.settings")
    assert tr("nav.settings") == "Настройки"


def _used_tr_keys():
    keys = set()
    base = pathlib.Path(__file__).resolve().parent.parent
    for sub in ("utils", "ui"):
        root = base / sub
        for path in root.rglob("*.py"):
            if path.name.startswith("i18n_"):
                continue
            text = path.read_text(encoding="utf-8")
            keys.update(re.findall(r"\btr\(\s*[\"']([^\"']+)[\"']", text))
            keys.update(re.findall(r"\btrn\(\s*[\"']([^\"']+)[\"']", text))
    return keys


def _placeholders(text: str) -> list[str]:
    return sorted(f for _, f, _, _ in string.Formatter().parse(text) if f)


def test_i18n_catalogs_integrity():
    used = _used_tr_keys()
    assert used, "no tr() calls found"
    assert not [k for k in used if k not in i18n_ru.STRINGS]
    assert not [k for k in used if k not in i18n_en.STRINGS]
    assert not [k for k in used if k not in i18n_zh.STRINGS]

    # zh matches en and ru keys and placeholders
    assert set(i18n_zh.STRINGS) == set(i18n_en.STRINGS)
    assert set(i18n_zh.STRINGS) == set(i18n_ru.STRINGS)
    for key, value in i18n_en.STRINGS.items():
        other = i18n_zh.STRINGS[key]
        if isinstance(value, dict):
            assert set(other) == set(value), key
            for form, text in value.items():
                assert _placeholders(text) == _placeholders(other[form]), key
        else:
            assert isinstance(other, str), key
            assert _placeholders(value) == _placeholders(other), key


def test_live_language_switch_retranslates_all_tabs(qapp, monkeypatch, tmp_path):
    from PySide6.QtWidgets import QLabel
    from ui.main_window import RoundedWindow
    import utils.twinsock as tw

    monkeypatch.setattr("utils.server_manager.get_config_dir", lambda: tmp_path)
    monkeypatch.setattr("utils.subscription_store.get_config_dir", lambda: tmp_path)
    monkeypatch.setattr("utils.platform_utils.get_config_dir", lambda: tmp_path)
    tw._reset()

    (tmp_path / "settings.json").write_text('{"language": "ru"}', encoding="utf-8")
    win = RoundedWindow()
    win.screen_settings.open_section("appearance", "Оформление", animated=False)
    assert win.screen_settings.title_label.text() == "Оформление"
    assert [label for label, _ in win.taskbar.tabs] == ["Главная", "Настройки", "О программе"]

    set_language("en")
    win._on_setting_value_changed("language", "en")

    assert win.screen_settings.title_label.text() == "Appearance"
    assert [label for label, _ in win.taskbar.tabs] == ["Home", "Settings", "About"]
    assert win.taskbar.capsule.search_input.placeholderText() == "Search servers"
    about_texts = [w.text() for w in win.screen_about.findChildren(QLabel)]
    assert "Device name" in about_texts and "Core" in about_texts
    assert win.screen_main.status_label.text() == "Disconnected"
