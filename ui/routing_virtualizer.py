"""Virtual scrolling manager for the RoutingScreen rules list."""

from typing import Callable, Optional
from PySide6.QtCore import QPoint
from PySide6.QtWidgets import QScrollArea, QWidget, QVBoxLayout

from utils.routing_rules import RoutingRule


ROW_HEIGHT = 60
ROW_SPACING = 8
ROW_STEP = ROW_HEIGHT + ROW_SPACING


class RoutingVirtualizer:
    """Manages virtual scrolling, viewport slicing, and row recycling for RoutingScreenView."""

    def __init__(self, container_widget: QWidget, container_layout: QVBoxLayout):
        self.container_widget = container_widget
        self.container_layout = container_layout
        self.connected_scroll_area: Optional[QScrollArea] = None

        self.top_spacer = QWidget(container_widget)
        self.top_spacer.setStyleSheet("background: transparent; border: none;")
        self.top_spacer.hide()

        self.bottom_spacer = QWidget(container_widget)
        self.bottom_spacer.setStyleSheet("background: transparent; border: none;")
        self.bottom_spacer.hide()

        self.container_layout.addWidget(self.top_spacer)
        self.container_layout.addWidget(self.bottom_spacer)

        self.rules: list[RoutingRule] = []
        self.theme = None
        self.item_pool: list = []
        self.active_rows: list = []
        self._first_idx: int = -1
        self._last_idx: int = -1
        self._on_action_changed: Optional[Callable] = None
        self._on_toggled: Optional[Callable] = None
        self._on_deleted: Optional[Callable] = None

    def get_scroll_area(self) -> Optional[QScrollArea]:
        p = self.container_widget.parentWidget()
        while p is not None:
            if isinstance(p, QScrollArea):
                return p
            p = p.parentWidget()
        return None

    def ensure_scroll_connected(self, on_scroll: Callable):
        sa = self.get_scroll_area()
        if sa is not None and sa != self.connected_scroll_area:
            if self.connected_scroll_area is not None:
                try:
                    self.connected_scroll_area.verticalScrollBar().valueChanged.disconnect(on_scroll)
                except (RuntimeError, TypeError):
                    pass
            self.connected_scroll_area = sa
            sa.verticalScrollBar().valueChanged.connect(on_scroll)

    def calculate_viewport_range(self) -> tuple[int, int]:
        sa = self.get_scroll_area()
        if sa is None or not self.container_widget.isVisible():
            return 0, 1500
        viewport = sa.viewport()
        top_in_container = self.container_widget.mapFromGlobal(viewport.mapToGlobal(QPoint(0, 0))).y()
        visible_top = max(0, -top_in_container)
        visible_bottom = visible_top + viewport.height()
        return visible_top, visible_bottom

    def set_rules(
        self,
        rules: list[RoutingRule],
        theme,
        on_action_changed: Callable,
        on_toggled: Callable,
        on_deleted: Callable,
    ):
        self.rules = list(rules)
        self.theme = theme
        self._on_action_changed = on_action_changed
        self._on_toggled = on_toggled
        self._on_deleted = on_deleted
        self._first_idx = -1
        self._last_idx = -1
        self.update_window(force=True)

    def _pop_row(self, rule: RoutingRule):
        from ui.screen_routing import RoutingRuleRow
        if self.item_pool:
            row = self.item_pool.pop()
            row.update_rule(rule)
            if self.theme:
                row.apply_theme(self.theme)
            return row
        row = RoutingRuleRow(rule, theme=self.theme, parent=self.container_widget)
        if self._on_action_changed:
            row.actionChanged.connect(self._on_action_changed)
        if self._on_toggled:
            row.toggled.connect(self._on_toggled)
        if self._on_deleted:
            row.deleted.connect(self._on_deleted)
        return row

    def update_window(self, force: bool = False):
        total = len(self.rules)
        if total == 0:
            self._recycle_all()
            self.top_spacer.hide()
            self.bottom_spacer.hide()
            self._first_idx = 0
            self._last_idx = 0
            return

        if total <= 20:
            new_first = 0
            new_last = total
        else:
            visible_top, visible_bottom = self.calculate_viewport_range()
            new_first = max(0, int(visible_top // ROW_STEP) - 4)
            new_last = min(total, int(visible_bottom // ROW_STEP) + 5)

        if not force and new_first == self._first_idx and new_last == self._last_idx:
            return

        self._recycle_all()
        self._first_idx = new_first
        self._last_idx = new_last

        if new_first > 0:
            self.top_spacer.setFixedHeight(new_first * ROW_STEP - ROW_SPACING)
            self.top_spacer.show()
        else:
            self.top_spacer.hide()

        if new_last < total:
            self.bottom_spacer.setFixedHeight((total - new_last) * ROW_STEP - ROW_SPACING)
            self.bottom_spacer.show()
        else:
            self.bottom_spacer.hide()

        bot_idx = self.container_layout.indexOf(self.bottom_spacer)
        insert_idx = bot_idx if bot_idx >= 0 else self.container_layout.count()

        for idx in range(new_first, new_last):
            row = self._pop_row(self.rules[idx])
            self.container_layout.insertWidget(insert_idx, row)
            row.show()
            self.active_rows.append(row)
            insert_idx += 1

    def _recycle_all(self):
        for row in self.active_rows:
            self.container_layout.removeWidget(row)
            row.hide()
            self.item_pool.append(row)
        self.active_rows.clear()

    def apply_theme(self, theme):
        self.theme = theme
        for row in self.active_rows:
            row.apply_theme(theme)
        for row in self.item_pool:
            row.apply_theme(theme)
