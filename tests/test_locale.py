"""Unit tests for utils/locale.py (subscription expiry and display formatting)."""
import pytest

from utils import locale
from utils.i18n import set_language


@pytest.fixture(autouse=True)
def _restore_language():
    set_language("ru")
    yield
    set_language("ru")


def test_format_subscription_subtitle_last_day():
    now = 1_000_000.0

    # 1. No expiry or zero
    assert locale.format_subscription_subtitle(None, now=now) == ""
    assert locale.format_subscription_subtitle(0, now=now) == ""
    assert locale.format_subscription_subtitle(-10, now=now) == ""

    # 2. Expired (remaining <= 0)
    assert locale.format_subscription_subtitle(now - 1, now=now) == "Истекла"
    assert locale.format_subscription_subtitle(now, now=now) == "Истекла"

    # 3. Last day (0 < remaining < 86400) - must show 1 day, NOT unlimited
    assert locale.format_subscription_subtitle(now + 1, now=now) == "Истекает через 1 дн."
    assert locale.format_subscription_subtitle(now + 3600, now=now) == "Истекает через 1 дн."
    assert locale.format_subscription_subtitle(now + 86400, now=now) == "Истекает через 1 дн."

    # 4. Multiple days remaining
    assert locale.format_subscription_subtitle(now + 86401, now=now) == "Истекает через 2 дн."
    assert locale.format_subscription_subtitle(now + 86400 * 5, now=now) == "Истекает через 5 дн."


def test_format_days_remaining_last_day():
    now = 1_000_000.0

    # 1. No expiry or zero
    assert locale.format_days_remaining(0, now=now) == "Безлимитная подписка"
    assert locale.format_days_remaining(None, now=now) == "Безлимитная подписка"

    # 2. Expired (remaining <= 0)
    assert locale.format_days_remaining(now - 1, now=now) == "Срок действия истёк"
    assert locale.format_days_remaining(now, now=now) == "Срок действия истёк"

    # 3. Last day (0 < remaining < 86400) - must show 1 day remaining, NOT expired
    assert locale.format_days_remaining(now + 1, now=now) == "Остался 1 день"
    assert locale.format_days_remaining(now + 3600, now=now) == "Остался 1 день"
    assert locale.format_days_remaining(now + 86400, now=now) == "Остался 1 день"

    # 4. Multiple days
    assert locale.format_days_remaining(now + 86401, now=now) == "Осталось 2 дня"
    assert locale.format_days_remaining(now + 86400 * 5, now=now) == "Осталось 5 дней"


def test_chinese_unlimited_translation():
    set_language("zh")
    assert locale.format_days_remaining(0) == "长期有效"
