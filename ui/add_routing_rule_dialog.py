"""Modal dialog overlay for adding a Per-App, Domain, or IP routing rule."""

import uuid

from PySide6.QtCore import Qt, Signal, Property, QPropertyAnimation, QEasingCurve, QEvent
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QLineEdit, QPushButton,
    QFrame, QListWidget, QListWidgetItem, QGraphicsOpacityEffect, QStackedWidget
)

from ui.segmented_pill_bar import SegmentedPillBar
from ui.slide_container import SlideContainer
from utils.i18n import tr
from utils.icon_resolver import get_installed_applications, render_squircle_pixmap
from utils.routing_rules import (
    RoutingRule, RULE_TYPE_APP, RULE_TYPE_DOMAIN, RULE_TYPE_IP,
    ACTION_DIRECT, ACTION_PROXY, ACTION_BLOCK, validate_rule_value, clean_rule_value
)


def _create_input(parent: QWidget, placeholder: str) -> QLineEdit:
    edit = QLineEdit(parent)
    edit.setPlaceholderText(placeholder)
    edit.setFixedHeight(34)
    return edit


class AddRoutingRuleDialog(QWidget):
    """In-app modal dialog overlay to create a new routing rule."""

    ruleCreated = Signal(object)
    closed = Signal()

    def __init__(self, parent=None, theme=None):
        target_parent = getattr(parent, "container", None) or parent
        super().__init__(target_parent)
        self._target_parent = target_parent

        if theme is None:
            from utils.theme import M3Theme
            theme = getattr(parent, "theme", None) or M3Theme()
        self.theme = theme
        self._current_type, self._selected_app = RULE_TYPE_APP, None
        self._dialog_progress, self._is_closing = 0.0, False

        self.setAttribute(Qt.WA_TranslucentBackground, True)
        if self._target_parent:
            self.setGeometry(self._target_parent.rect())
            self._target_parent.installEventFilter(self)

        self._anim = QPropertyAnimation(self, b"dialog_progress")
        self._anim.setDuration(190)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)

        self._setup_ui()
        self.apply_theme(self.theme)

    def get_dialog_progress(self) -> float:
        return self._dialog_progress

    def set_dialog_progress(self, val: float):
        self._dialog_progress = max(0.0, min(1.0, float(val)))
        if hasattr(self, "card_opacity_effect"):
            self.card_opacity_effect.setOpacity(self._dialog_progress)
        offset = round(12 * (1.0 - self._dialog_progress))
        if hasattr(self, "root_lay"):
            self.root_lay.setContentsMargins(16, 16 + offset, 16, 16 - offset)
        self.update()

    dialog_progress = Property(float, get_dialog_progress, set_dialog_progress)

    def _setup_ui(self):
        self.root_lay = QVBoxLayout(self)
        self.root_lay.setContentsMargins(16, 16, 16, 16)
        self.root_lay.setAlignment(Qt.AlignCenter)

        self.card = QFrame(self)
        self.card.setObjectName("addRuleCard")
        self.card_opacity_effect = QGraphicsOpacityEffect(self.card)
        self.card.setGraphicsEffect(self.card_opacity_effect)
        self._update_card_geometry()

        card_lay = QVBoxLayout(self.card)
        card_lay.setContentsMargins(18, 16, 18, 16)
        card_lay.setSpacing(10)

        self.title = QLabel(tr("routing.dlg_add_title"), self.card)
        self.title.setStyleSheet("font-size: 16px; font-weight: bold; background: transparent;")
        card_lay.addWidget(self.title)

        self.tab_bar = SegmentedPillBar(
            [tr("routing.dlg_app_tab"), tr("routing.dlg_domain_tab"), tr("routing.dlg_ip_tab")],
            theme=self.theme, parent=self.card,
        )
        self.tab_bar.setFixedHeight(34)
        self.tab_bar.currentChanged.connect(self._on_tab_changed)
        card_lay.addWidget(self.tab_bar)

        self.stack = SlideContainer(self.card)
        self.stack.setFixedHeight(176)

        # View 0: App
        self.view_app = QWidget(self.stack)
        app_lay = QVBoxLayout(self.view_app)
        app_lay.setContentsMargins(0, 0, 0, 0)
        app_lay.setSpacing(6)
        self.search_app_edit = _create_input(self.view_app, tr("routing.dlg_app_search"))
        self.search_app_edit.textChanged.connect(self._filter_apps)
        app_lay.addWidget(self.search_app_edit)
        self.apps_list = QListWidget(self.view_app)
        self.apps_list.setFixedHeight(96)
        self.apps_list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.apps_list.itemClicked.connect(self._on_app_selected)
        app_lay.addWidget(self.apps_list)
        self.custom_proc_edit = _create_input(self.view_app, tr("routing.dlg_custom_proc"))
        app_lay.addWidget(self.custom_proc_edit)
        self.stack.addWidget(self.view_app)

        # View 1: Domain
        self.view_domain = QWidget(self.stack)
        dom_lay = QVBoxLayout(self.view_domain)
        dom_lay.setContentsMargins(0, 0, 0, 0)
        dom_lay.setSpacing(8)
        self.domain_edit = _create_input(self.view_domain, tr("routing.dlg_domain_input"))
        dom_lay.addWidget(self.domain_edit)
        self.lbl_dom_hint = QLabel(tr("routing.dlg_domain_hint"), self.view_domain)
        self.lbl_dom_hint.setWordWrap(True)
        dom_lay.addWidget(self.lbl_dom_hint)
        dom_lay.addStretch(1)
        self.stack.addWidget(self.view_domain)

        # View 2: IP
        self.view_ip = QWidget(self.stack)
        ip_lay = QVBoxLayout(self.view_ip)
        ip_lay.setContentsMargins(0, 0, 0, 0)
        ip_lay.setSpacing(8)
        self.ip_edit = _create_input(self.view_ip, tr("routing.dlg_ip_input"))
        ip_lay.addWidget(self.ip_edit)
        self.lbl_ip_hint = QLabel(tr("routing.dlg_ip_hint"), self.view_ip)
        self.lbl_ip_hint.setWordWrap(True)
        ip_lay.addWidget(self.lbl_ip_hint)
        ip_lay.addStretch(1)
        self.stack.addWidget(self.view_ip)

        card_lay.addWidget(self.stack)

        self.lbl_error = QLabel("", self.card)
        self.lbl_error.setStyleSheet("font-size: 12px; font-weight: 500; background: transparent;")
        self.lbl_error.hide()
        card_lay.addWidget(self.lbl_error)

        # Action Selector (centered)
        self.act_title = QLabel(tr("routing.dlg_action_label"), self.card)
        self.act_title.setFixedHeight(18)
        self.act_title.setAlignment(Qt.AlignCenter)
        self.act_title.setStyleSheet("font-size: 12px; font-weight: 600; background: transparent;")
        card_lay.addWidget(self.act_title)

        act_row = QHBoxLayout()
        act_row.setContentsMargins(0, 0, 0, 0)
        act_row.addStretch(1)
        self.act_bar = SegmentedPillBar(
            [tr("routing.action_direct"), tr("routing.action_proxy"), tr("routing.action_block")],
            theme=self.theme,
            parent=self.card,
        )
        self.act_bar.setFixedWidth(280)
        self.act_bar.setFixedHeight(34)
        self.act_bar.set_current_index(1, animated=False)
        act_row.addWidget(self.act_bar)
        act_row.addStretch(1)
        card_lay.addLayout(act_row)

        btn_row = QHBoxLayout()
        btn_row.setContentsMargins(0, 4, 0, 0)
        btn_row.setSpacing(8)
        btn_row.addStretch()
        self.btn_cancel = QPushButton(tr("routing.dlg_cancel"), self.card)
        self.btn_cancel.setFixedHeight(36)
        self.btn_cancel.setCursor(Qt.PointingHandCursor)
        self.btn_cancel.clicked.connect(self._close_dialog)
        self.btn_save = QPushButton(tr("routing.dlg_save"), self.card)
        self.btn_save.setFixedHeight(36)
        self.btn_save.setCursor(Qt.PointingHandCursor)
        self.btn_save.clicked.connect(self._on_save)
        btn_row.addWidget(self.btn_cancel)
        btn_row.addWidget(self.btn_save)
        card_lay.addLayout(btn_row)

        self.root_lay.addWidget(self.card)
        self._populate_installed_apps()

    def _update_card_geometry(self):
        w = self._target_parent.width() if self._target_parent else 380
        self.card.setFixedSize(min(380, max(280, w - 36)) if w > 0 else 380, 415)

    def eventFilter(self, watched, event):
        target = getattr(self, "_target_parent", None)
        if target is not None and watched == target and event.type() in (QEvent.Type.Resize, QEvent.Type.Move):
            self.setGeometry(target.rect())
            self._update_card_geometry()
        return super().eventFilter(watched, event)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton and not self.card.geometry().contains(event.position().toPoint()):
            self._close_dialog()
            event.accept()
            return
        super().mousePressEvent(event)

    def keyPressEvent(self, event):
        if event.key() == Qt.Key_Escape:
            self._close_dialog()
            event.accept()
            return
        super().keyPressEvent(event)

    def showEvent(self, event):
        super().showEvent(event)
        self._anim.stop()
        self._anim.setStartValue(0.0)
        self._anim.setEndValue(1.0)
        self._anim.start()

    def paintEvent(self, event):
        alpha = int(145 * self._dialog_progress)
        if alpha > 0:
            painter = QPainter(self)
            painter.setRenderHint(QPainter.Antialiasing)
            painter.setBrush(QColor(0, 0, 0, alpha))
            painter.setPen(Qt.NoPen)
            painter.drawRoundedRect(self.rect(), 32, 32)

    def apply_theme(self, theme):
        self.theme = theme
        if not theme:
            return

        pri = getattr(theme, "primary", "#D0BCFF")
        on_pri = getattr(theme, "on_primary", "#381E72")
        pri_con, on_pri_con = getattr(theme, "primary_container", "#4F378B"), getattr(theme, "on_primary_container", "#EADDFF")
        on_surf, on_surf_var = getattr(theme, "on_surface", "#E6E0E9"), getattr(theme, "on_surface_variant", "#CAC4D0")
        outline, err = getattr(theme, "outline", "#938F99"), getattr(theme, "error", "#F2B8B5")
        surface_high = getattr(theme, "surface_container_high", getattr(theme, "surface_container", "#211F26"))
        surface_field = getattr(theme, "surface_container", getattr(theme, "surface", "#1D1B20"))

        self.card.setStyleSheet(
            f"QFrame#addRuleCard {{ background-color: {surface_high}; border-radius: 26px; border: 1px solid rgba(255, 255, 255, 0.10); }}"
        )
        self.title.setStyleSheet(f"font-size: 16px; font-weight: bold; color: {on_surf}; background: transparent;")
        self.tab_bar.apply_theme(theme)

        input_css = (
            f"QLineEdit {{ background-color: {surface_field}; border: 1px solid rgba(255, 255, 255, 0.12); "
            f"border-radius: 13px; color: {on_surf}; padding: 0px 12px; font-size: 12.5px; }} "
            f"QLineEdit:focus {{ border: 1px solid {pri}; background-color: {surface_high}; }}"
        )
        for edit in (self.search_app_edit, self.custom_proc_edit, self.domain_edit, self.ip_edit):
            edit.setStyleSheet(input_css)

        self.apps_list.setStyleSheet(
            f"QListWidget {{ background-color: {surface_field}; border: 1px solid rgba(255, 255, 255, 0.12); "
            f"border-radius: 13px; color: {on_surf}; padding: 3px; }} "
            f"QListWidget::item {{ height: 34px; border-radius: 8px; padding: 1px 6px; background: transparent; }} "
            f"QListWidget::item:hover {{ background-color: rgba(255, 255, 255, 0.08); }} "
            f"QListWidget::item:selected {{ background-color: {pri}; color: {on_pri}; }} "
            "QScrollBar:vertical { background: transparent; width: 6px; margin: 4px 2px 4px 0px; } "
            "QScrollBar::handle:vertical { background: rgba(255, 255, 255, 0.18); min-height: 20px; border-radius: 3px; } "
            "QScrollBar::handle:vertical:hover { background: rgba(255, 255, 255, 0.32); } "
            "QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical, QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { height: 0px; background: none; }"
        )

        hint_css = f"font-size: 11.5px; color: {on_surf_var}; background: transparent; line-height: 1.35;"
        self.lbl_dom_hint.setStyleSheet(hint_css)
        self.lbl_ip_hint.setStyleSheet(hint_css)

        self.lbl_error.setStyleSheet(f"color: {err}; font-size: 12px; font-weight: 500; background: transparent;")
        self.act_title.setStyleSheet(f"font-size: 12px; font-weight: 600; color: {on_surf_var}; background: transparent; qproperty-alignment: 'AlignCenter';")
        self.act_title.setAlignment(Qt.AlignCenter)

        self.act_bar.apply_theme(theme)

        c = QColor(pri)
        hover_bg = c.darker(110).name() if c.lightness() > 128 else c.lighter(115).name()
        hover_tint = f"rgba({c.red()}, {c.green()}, {c.blue()}, 0.14)"

        self.btn_cancel.setStyleSheet(
            f"QPushButton {{ background: transparent; color: {pri}; border: none; outline: none; border-radius: 18px; padding: 0px 16px; "
            f"font-size: 13px; font-weight: 600; }} "
            f"QPushButton:hover {{ background: {hover_tint}; color: {pri}; }}"
        )
        self.btn_save.setStyleSheet(
            f"QPushButton {{ background-color: {pri}; color: {on_pri}; border: none; outline: none; border-radius: 18px; padding: 0px 22px; "
            f"font-size: 13px; font-weight: 600; }} "
            f"QPushButton:hover {{ background-color: {hover_bg}; color: {on_pri}; }}"
        )

    def _on_tab_changed(self, idx: int):
        type_map = [RULE_TYPE_APP, RULE_TYPE_DOMAIN, RULE_TYPE_IP]
        self._current_type = type_map[idx]
        self.stack.slide_to_index(idx, animated=True)
        self.lbl_error.hide()

    def _populate_installed_apps(self):
        apps = get_installed_applications()
        self.apps_list.clear()
        for a in apps[:80]:
            item = QListWidgetItem()
            item.setText(f"{a['name']} ({a['process']})")
            item.setData(Qt.UserRole, a)
            icon = a.get("icon")
            if icon and not icon.isNull():
                sq = render_squircle_pixmap(icon, size=26, radius=7)
                item.setIcon(sq)
            self.apps_list.addItem(item)

    def _filter_apps(self, query: str):
        q = (query or "").lower().strip()
        for i in range(self.apps_list.count()):
            item = self.apps_list.item(i)
            app = item.data(Qt.UserRole)
            matches = (not q) or (q in app["name"].lower()) or (q in app["process"].lower())
            item.setHidden(not matches)

    def _on_app_selected(self, item: QListWidgetItem):
        app = item.data(Qt.UserRole)
        self._selected_app = app
        self.custom_proc_edit.setText(app["process"])

    def _on_save(self):
        t_type = self._current_type
        if t_type == RULE_TYPE_APP:
            val = self.custom_proc_edit.text().strip()
            name = self._selected_app["name"] if self._selected_app and (val == self._selected_app["process"]) else val
        elif t_type == RULE_TYPE_DOMAIN:
            val = name = self.domain_edit.text().strip()
        else:
            val = name = self.ip_edit.text().strip()

        is_valid, err = validate_rule_value(t_type, val)
        if not is_valid:
            self.lbl_error.setText(err)
            self.lbl_error.show()
            return

        act_idx = self.act_bar.current_index()
        action = ACTION_DIRECT if act_idx == 0 else (ACTION_PROXY if act_idx == 1 else ACTION_BLOCK)
        clean_val = clean_rule_value(t_type, val)
        rule_id = uuid.uuid4().hex[:8]
        self.ruleCreated.emit(RoutingRule(rule_id, t_type, clean_val, name or clean_val, action, True))
        self._close_dialog()

    def _close_dialog(self):
        if self._is_closing:
            return
        self._is_closing = True
        self.closed.emit()
        if self.isVisible():
            self._anim.stop()
            self._anim.setStartValue(self._dialog_progress)
            self._anim.setEndValue(0.0)
            self._anim.finished.connect(self.deleteLater)
            self._anim.start()
        else:
            self.deleteLater()
