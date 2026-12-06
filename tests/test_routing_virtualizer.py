"""Tests for the RoutingVirtualizer virtual scrolling component."""

from PySide6.QtCore import QPointF
from PySide6.QtGui import QMouseEvent
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QWidget, QVBoxLayout, QScrollArea
from ui.routing_virtualizer import RoutingVirtualizer, ROW_HEIGHT, ROW_SPACING, ROW_STEP
from utils.routing_rules import RoutingRule, RULE_TYPE_APP, RULE_TYPE_DOMAIN, ACTION_PROXY, ACTION_DIRECT, ACTION_BLOCK
from utils.theme import M3Theme


def _make_rules(count: int) -> list[RoutingRule]:
    return [
        RoutingRule(
            id=f"rule_{i}",
            target_type=RULE_TYPE_APP if i % 2 == 0 else RULE_TYPE_DOMAIN,
            value=f"app_{i}" if i % 2 == 0 else f"domain_{i}.com",
            name=f"Rule {i}",
            action=ACTION_PROXY if i % 3 == 0 else (ACTION_DIRECT if i % 3 == 1 else ACTION_BLOCK),
            enabled=(i % 4 != 0),
        )
        for i in range(count)
    ]


def test_virtualizer_empty_list(qapp):
    container = QWidget()
    layout = QVBoxLayout(container)
    v = RoutingVirtualizer(container, layout)

    v.set_rules([], M3Theme(), lambda *_: None, lambda *_: None, lambda *_: None)

    assert len(v.active_rows) == 0
    assert not v.top_spacer.isVisible()
    assert not v.bottom_spacer.isVisible()
    assert v._first_idx == 0
    assert v._last_idx == 0


def test_virtualizer_small_list_no_spacers(qapp):
    container = QWidget()
    layout = QVBoxLayout(container)
    v = RoutingVirtualizer(container, layout)

    rules = _make_rules(10)
    v.set_rules(rules, M3Theme(), lambda *_: None, lambda *_: None, lambda *_: None)

    # For <= 20 rules, all items are rendered directly without spacers
    assert len(v.active_rows) == 10
    assert not v.top_spacer.isVisible()
    assert not v.bottom_spacer.isVisible()
    assert v._first_idx == 0
    assert v._last_idx == 10

    for i, row in enumerate(v.active_rows):
        assert row.rule.id == rules[i].id


def test_virtualizer_large_list_slicing_and_geometry(qapp):
    scroll_area = QScrollArea()
    scroll_area.resize(400, 600)
    container = QWidget()
    scroll_area.setWidget(container)
    scroll_area.show()
    layout = QVBoxLayout(container)
    layout.setSpacing(ROW_SPACING)
    layout.setContentsMargins(0, 0, 0, 0)
    v = RoutingVirtualizer(container, layout)

    total_count = 100
    rules = _make_rules(total_count)

    # Mock viewport: top at 1360 (row 20), bottom at 1960 (row 28)
    # With buffer -4 and +5: first = max(0, 20 - 4) = 16, last = min(100, 28 + 5) = 33
    v.calculate_viewport_range = lambda: (1360, 1960)

    v.set_rules(rules, M3Theme(), lambda *_: None, lambda *_: None, lambda *_: None)

    assert v._first_idx == 16
    assert v._last_idx == 33
    active_count = 33 - 16
    assert len(v.active_rows) == active_count

    # Verify spacers
    assert not v.top_spacer.isHidden()
    assert not v.bottom_spacer.isHidden()
    assert v.top_spacer.height() == 16 * ROW_STEP - ROW_SPACING
    assert v.bottom_spacer.height() == (100 - 33) * ROW_STEP - ROW_SPACING

    # Mathematically verify that total height of (top_spacer + active_rows + bottom_spacer + spacings)
    # equals total_count * ROW_STEP - ROW_SPACING
    # Layout items: top_spacer, active_rows (17), bottom_spacer
    # Number of items = 19; number of inner gaps = 18.
    calculated_total = (
        v.top_spacer.height()
        + ROW_SPACING
        + (active_count * ROW_HEIGHT + (active_count - 1) * ROW_SPACING)
        + ROW_SPACING
        + v.bottom_spacer.height()
    )
    expected_total = total_count * ROW_STEP - ROW_SPACING
    assert calculated_total == expected_total


def test_virtualizer_row_recycling_and_pool(qapp):
    container = QWidget()
    layout = QVBoxLayout(container)
    v = RoutingVirtualizer(container, layout)

    rules = _make_rules(50)
    v.calculate_viewport_range = lambda: (0, 600)  # rows 0 to 8, slice 0 to 13
    v.set_rules(rules, M3Theme(), lambda *_: None, lambda *_: None, lambda *_: None)

    initial_row_instances = list(v.active_rows)
    initial_count = len(initial_row_instances)
    assert initial_count > 0

    # Now scroll down to rows 25 to 33
    v.calculate_viewport_range = lambda: (1700, 2300)
    v.update_window()

    # Verify that pooled row instances were reused rather than creating new ones indefinitely
    reused_count = sum(1 for row in v.active_rows if row in initial_row_instances)
    assert reused_count > 0
    # The active rows now represent the new range
    assert v.active_rows[0].rule.id == rules[v._first_idx].id


def test_virtualizer_interactions_and_events(qapp):
    container = QWidget()
    layout = QVBoxLayout(container)
    v = RoutingVirtualizer(container, layout)

    rules = _make_rules(5)
    action_events = []
    toggle_events = []
    delete_events = []

    v.set_rules(
        rules,
        M3Theme(),
        on_action_changed=lambda r_id, act: action_events.append((r_id, act)),
        on_toggled=lambda r_id, en: toggle_events.append((r_id, en)),
        on_deleted=lambda r_id: delete_events.append(r_id),
    )

    first_row = v.active_rows[0]
    first_row.btn_action.click()  # cycle action
    assert len(action_events) == 1
    assert action_events[0][0] == "rule_0"

    press = QMouseEvent(QMouseEvent.Type.MouseButtonPress, QPointF(5, 5), QPointF(5, 5), Qt.LeftButton, Qt.LeftButton, Qt.NoModifier)
    first_row.switch_enabled.mousePressEvent(press)  # click toggle switch
    assert len(toggle_events) == 1
    assert toggle_events[0][0] == "rule_0"

    first_row.btn_delete.click()  # delete button
    assert delete_events == ["rule_0"]


def test_virtualizer_apply_theme(qapp):
    container = QWidget()
    layout = QVBoxLayout(container)
    v = RoutingVirtualizer(container, layout)

    rules = _make_rules(30)
    v.calculate_viewport_range = lambda: (0, 400)
    theme1 = M3Theme()
    v.set_rules(rules, theme1, lambda *_: None, lambda *_: None, lambda *_: None)

    # Put some rows into the pool
    v.calculate_viewport_range = lambda: (0, 200)
    v.update_window()
    assert len(v.item_pool) > 0

    # Apply new theme
    theme2 = M3Theme()
    v.apply_theme(theme2)
    assert v.theme == theme2
    for r in v.active_rows:
        assert r.theme == theme2
    for r in v.item_pool:
        assert r.theme == theme2
