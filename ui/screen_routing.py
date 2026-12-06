"""Routing Screen: Per-App, Domain, and IP traffic management."""

from PySide6.QtCore import Qt, Signal, Slot, QPoint, QSize, QPropertyAnimation, QVariantAnimation
from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QFrame,
    QSizePolicy, QGraphicsOpacityEffect, QMenu, QFileDialog,
)

from ui.add_routing_rule_dialog import AddRoutingRuleDialog
from ui.anim_utils import fluid_easing
from ui.chevron_view import ChevronView
from ui.elided_label import ElidedLabel
from ui.message_box import MessageBox
from ui.profile_input_dialog import ProfileInputDialog
from ui.routing_export_dialog import RoutingExportDialog
from ui.routing_profile_bar import RoutingProfileBar
from ui.segmented_pill_bar import SegmentedPillBar
from ui.toggle_switch import AnimatedToggleSwitch
from utils import icons
from utils.i18n import tr, trn
from utils.icon_resolver import (
    SquircleIconWidget, FaviconResolver, resolve_process_icon, render_squircle_pixmap
)
from utils.routing_profiles import (
    MAIN_SECTION_NAME,
    ensure_routing_profiles,
    get_profile_rules,
    save_section_rules,
    rename_routing_profile,
    delete_routing_profile,
    export_profile_payload,
    export_profile_to_file,
)
from utils.routing_rules import (
    RoutingRule, RULE_TYPE_APP, RULE_TYPE_DOMAIN, RULE_TYPE_IP,
    ACTION_DIRECT, ACTION_PROXY, ACTION_BLOCK,
    clean_rule_value, load_routing_rules, format_routing_error,
)


def _color_alpha(color_val, alpha: float) -> str:
    c = QColor(color_val)
    if not c.isValid():
        return f"rgba(208, 188, 255, {alpha})"
    return f"rgba({c.red()}, {c.green()}, {c.blue()}, {alpha})"


class RoutingRuleRow(QFrame):
    """Card row displaying an individual routing rule with squircle icon."""

    actionChanged = Signal(str, str)  # rule_id, new_action
    toggled = Signal(str, bool)       # rule_id, enabled
    deleted = Signal(str)             # rule_id

    def __init__(self, rule: RoutingRule, theme=None, parent=None):
        super().__init__(parent)
        self.rule = rule
        self.theme = theme

        self.setFixedHeight(60)
        self._setup_ui()
        if theme:
            self.apply_theme(theme)

    def _setup_ui(self):
        row_lay = QHBoxLayout(self)
        row_lay.setContentsMargins(12, 9, 14, 9)
        row_lay.setSpacing(12)

        # 1. Circular accent icon
        self.icon_widget = SquircleIconWidget(size=40, radius=20, parent=self)
        self._load_icon()
        row_lay.addWidget(self.icon_widget, 0, Qt.AlignVCenter)

        # 2. Titles
        text_lay = QVBoxLayout()
        text_lay.setSpacing(2)
        text_lay.setAlignment(Qt.AlignVCenter)

        self.lbl_title = ElidedLabel(self.rule.name or self.rule.value, self)
        self.lbl_title.setStyleSheet("font-size: 13px; font-weight: bold; background: transparent;")
        text_lay.addWidget(self.lbl_title)

        self.lbl_sub = ElidedLabel(self._subtitle_text(), self)
        self.lbl_sub.setStyleSheet("font-size: 11px; background: transparent;")
        text_lay.addWidget(self.lbl_sub)
        row_lay.addLayout(text_lay, stretch=1)

        # 3. Action pill button
        self.btn_action = QPushButton(self)
        self.btn_action.setCursor(Qt.PointingHandCursor)
        self.btn_action.setFixedHeight(28)
        self._update_action_btn()
        self.btn_action.clicked.connect(self._cycle_action)
        row_lay.addWidget(self.btn_action, 0, Qt.AlignVCenter)

        # 4. Toggle switch
        self.switch_enabled = AnimatedToggleSwitch(parent=self)
        self.switch_enabled.setChecked(self.rule.enabled)
        self.switch_enabled.toggled.connect(lambda s: self.toggled.emit(self.rule.id, s))
        row_lay.addWidget(self.switch_enabled, 0, Qt.AlignVCenter)

        # 5. Delete button
        self.btn_delete = QPushButton("✕", self)
        self.btn_delete.setFixedSize(28, 28)
        self.btn_delete.setCursor(Qt.PointingHandCursor)
        self.btn_delete.clicked.connect(lambda: self.deleted.emit(self.rule.id))
        row_lay.addWidget(self.btn_delete, 0, Qt.AlignVCenter)

        FaviconResolver.instance().faviconReady.connect(self._on_favicon_ready)

    def apply_theme(self, theme):
        self.theme = theme
        if not theme:
            return

        on_surf = getattr(theme, "on_surface", "#E6E0E9")
        on_surf_var = getattr(theme, "on_surface_variant", "#938F99")
        outline = getattr(theme, "outline", "#938F99")
        err = getattr(theme, "error", "#F2B8B5")

        self.setStyleSheet(
            "RoutingRuleRow { background: rgba(255,255,255,0.035); border: 1px solid rgba(255,255,255,0.04); border-radius: 16px; } "
            "RoutingRuleRow:hover { background: rgba(255,255,255,0.06); border-color: rgba(255,255,255,0.08); }"
        )
        self.lbl_title.setStyleSheet(f"font-size: 13px; font-weight: bold; color: {on_surf}; background: transparent;")
        self.lbl_sub.setStyleSheet(f"font-size: 11px; color: {on_surf_var}; background: transparent;")
        self.btn_delete.setStyleSheet(
            f"QPushButton {{ background: transparent; color: {outline}; border: none; font-size: 13px; font-weight: bold; border-radius: 14px; }} "
            f"QPushButton:hover {{ background: {_color_alpha(err, 0.16)}; color: {err}; }}"
        )
        self.switch_enabled.apply_theme(theme)
        self._update_action_btn()
        self._load_icon()

    def _subtitle_text(self) -> str:
        tt = self.rule.target_type
        t = tr("routing.dlg_app_tab") if tt == RULE_TYPE_APP else (
            tr("routing.dlg_domain_tab") if tt == RULE_TYPE_DOMAIN else tr("routing.dlg_ip_tab")
        )
        return t if tt == RULE_TYPE_APP or self.rule.name == self.rule.value else f"{t} • {self.rule.value}"

    def update_rule(self, rule: RoutingRule):
        self.rule = rule
        self.lbl_title.setText(rule.name or rule.value)
        self.lbl_sub.setText(self._subtitle_text())
        self.switch_enabled.blockSignals(True)
        self.switch_enabled.setChecked(rule.enabled)
        self.switch_enabled.blockSignals(False)
        self._update_action_btn()
        self._load_icon()

    def _load_icon(self):
        t_type = self.rule.target_type
        bg_color = getattr(self.theme, "primary_container", "#354479") if self.theme else "#354479"
        fg_color = getattr(self.theme, "on_primary_container", "#DCE1FF") if self.theme else "#DCE1FF"
        if t_type == RULE_TYPE_APP:
            pm = resolve_process_icon(self.rule.value, size=40, bg_color=bg_color)
            self.icon_widget.set_pixmap(pm)
        elif t_type == RULE_TYPE_DOMAIN:
            resolver = FaviconResolver.instance()
            pm = resolver.get_favicon(
                self.rule.value,
                size=40,
                bg_color=bg_color,
                action=self.rule.action,
                radius=20,
                fg_color=fg_color,
            )
            self.icon_widget.set_pixmap(pm)
        else:
            sq = render_squircle_pixmap(
                None, size=40, radius=20, bg_color=bg_color, fallback_text="IP", fg_color=fg_color
            )
            self.icon_widget.set_pixmap(sq)

    @Slot(str, object)
    def _on_favicon_ready(self, domain: str, pixmap):
        if self.rule.target_type == RULE_TYPE_DOMAIN:
            clean = clean_rule_value(RULE_TYPE_DOMAIN, self.rule.value)
            if clean.startswith("*."):
                clean = clean[2:]
            if domain == clean:
                self.icon_widget.set_pixmap(pixmap)

    def _cycle_action(self):
        cycle = [ACTION_DIRECT, ACTION_PROXY, ACTION_BLOCK]
        idx = cycle.index(self.rule.action) if self.rule.action in cycle else 0
        new_action = cycle[(idx + 1) % len(cycle)]
        self.rule.action = new_action
        self._update_action_btn()
        self._load_icon()
        self.actionChanged.emit(self.rule.id, new_action)

    def _update_action_btn(self):
        act = self.rule.action
        theme = self.theme
        pri = getattr(theme, "primary", "#D0BCFF") if theme else "#D0BCFF"
        suc = getattr(theme, "success", "#81C784") if theme else "#81C784"
        err = getattr(theme, "error", "#F2B8B5") if theme else "#F2B8B5"

        if act == ACTION_DIRECT:
            text, style = tr("routing.action_direct"), f"background: rgba(129,199,132,0.18); color: {suc};"
        elif act == ACTION_PROXY:
            text, style = tr("routing.action_proxy"), f"background: {_color_alpha(pri, 0.18)}; color: {pri};"
        else:
            text, style = tr("routing.action_block"), f"background: {_color_alpha(err, 0.18)}; color: {err};"

        self.btn_action.setText(text)
        self.btn_action.setStyleSheet(
            f"QPushButton {{ {style} border: none; font-size: 11px; font-weight: bold; padding: 4px 12px; border-radius: 10px; }}"
        )


class RoutingSectionHeader(QFrame):
    """Collapsible section header card for a routing rule group (Main or custom)."""

    collapseToggled = Signal(str)
    addRuleRequested = Signal(str)
    renameRequested = Signal(str)
    exportRequested = Signal(str)
    deleteRequested = Signal(str)

    def __init__(self, section_name: str, total_count: int, active_count: int,
                 expanded: bool = True, theme=None, parent=None):
        super().__init__(parent)
        self.section_name = section_name
        self.is_main = section_name == MAIN_SECTION_NAME
        self.theme = theme
        self._expanded = expanded

        self.setFixedHeight(52)
        self.setCursor(Qt.PointingHandCursor)

        lay = QHBoxLayout(self)
        lay.setContentsMargins(12, 8, 10, 8)
        lay.setSpacing(8)

        self.chevron = ChevronView(20, parent=self)
        self.chevron.set_angle(0.0 if expanded else -90.0)
        lay.addWidget(self.chevron, 0, Qt.AlignVCenter)
        self._chevron_anim = QVariantAnimation(self)
        self._chevron_anim.setDuration(160)
        self._chevron_anim.setEasingCurve(fluid_easing())
        self._chevron_anim.valueChanged.connect(self.chevron.set_angle)

        text_col = QVBoxLayout()
        text_col.setSpacing(1)
        self.lbl_name = ElidedLabel(section_name, self)
        self.lbl_name.setStyleSheet("font-size: 13.5px; font-weight: bold; background: transparent;")
        text_col.addWidget(self.lbl_name)

        sub_txt = tr("routing.section_sub").format(total=total_count, active=active_count)
        self.lbl_sub = QLabel(sub_txt, self)
        self.lbl_sub.setStyleSheet("font-size: 11px; background: transparent;")
        text_col.addWidget(self.lbl_sub)
        lay.addLayout(text_col, 1)

        self.btn_add_here = QPushButton(self)
        self.btn_add_here.setFixedSize(28, 28)
        self.btn_add_here.setCursor(Qt.PointingHandCursor)
        self.btn_add_here.setToolTip(tr("routing.add_rule"))
        self.btn_add_here.clicked.connect(lambda: self.addRuleRequested.emit(self.section_name))
        lay.addWidget(self.btn_add_here, 0, Qt.AlignVCenter)

        self.btn_more = QPushButton(self)
        self.btn_more.setFixedSize(28, 28)
        self.btn_more.setCursor(Qt.PointingHandCursor)
        self.btn_more.clicked.connect(self._show_menu)
        lay.addWidget(self.btn_more, 0, Qt.AlignVCenter)

        if theme:
            self.apply_theme(theme)

    def _show_menu(self):
        menu = QMenu(self)
        menu.setAttribute(Qt.WA_TranslucentBackground, True)
        menu.setWindowFlags(menu.windowFlags() | Qt.FramelessWindowHint | Qt.NoDropShadowWindowHint)
        if not self.is_main:
            menu.addAction(tr("routing.rename_section"), lambda: self.renameRequested.emit(self.section_name))
        menu.addAction(tr("routing.export_section"), lambda: self.exportRequested.emit(self.section_name))
        if not self.is_main:
            menu.addSeparator()
            menu.addAction(tr("routing.delete_section"), lambda: self.deleteRequested.emit(self.section_name))

        if self.theme:
            surf_high = getattr(self.theme, "surface_container_high", "#2B2930")
            on_surf = getattr(self.theme, "on_surface", "#E6E0E9")
            pri = getattr(self.theme, "primary", "#D0BCFF")
            c = QColor(pri)
            sel_bg = f"rgba({c.red()}, {c.green()}, {c.blue()}, 0.25)"
            pal = menu.palette()
            pal.setColor(QPalette.Window, QColor(surf_high))
            pal.setColor(QPalette.WindowText, QColor(on_surf))
            menu.setPalette(pal)
            menu.setStyleSheet(f"""
                QMenu {{
                    background-color: {surf_high};
                    color: {on_surf};
                    border: 1px solid rgba(255, 255, 255, 0.12);
                    border-radius: 12px;
                    padding: 6px;
                }}
                QMenu::item {{
                    background: transparent;
                    padding: 6px 14px;
                    border-radius: 6px;
                    font-size: 12px;
                    color: {on_surf};
                }}
                QMenu::item:selected {{
                    background-color: {sel_bg};
                    color: #FFFFFF;
                }}
                QMenu::separator {{
                    height: 1px;
                    background: rgba(255, 255, 255, 0.08);
                    margin: 4px 6px;
                }}
            """)
        menu.exec(self.btn_more.mapToGlobal(QPoint(0, self.btn_more.height() + 4)))

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            pos = event.position().toPoint()
            if not self.btn_add_here.geometry().contains(pos) and not self.btn_more.geometry().contains(pos):
                self._expanded = not self._expanded
                self._chevron_anim.stop()
                self._chevron_anim.setStartValue(-90.0 if self._expanded else 0.0)
                self._chevron_anim.setEndValue(0.0 if self._expanded else -90.0)
                self._chevron_anim.start()
                self.collapseToggled.emit(self.section_name)
                event.accept()
                return
        super().mousePressEvent(event)

    def apply_theme(self, theme):
        self.theme = theme
        if not theme:
            return
        on_surf = getattr(theme, "on_surface", "#E6E0E9")
        on_surf_var = getattr(theme, "on_surface_variant", "#938F99")
        surf_high = getattr(theme, "surface_container_high", "#2B2930")
        self.setStyleSheet(
            f"RoutingSectionHeader {{ background-color: {surf_high}; "
            f"border: 1px solid rgba(255,255,255,0.08); border-radius: 16px; }} "
            f"RoutingSectionHeader:hover {{ border-color: rgba(255,255,255,0.16); }}"
        )
        self.lbl_name.setStyleSheet(f"font-size: 13.5px; font-weight: bold; color: {on_surf}; background: transparent;")
        self.lbl_sub.setStyleSheet(f"font-size: 11px; color: {on_surf_var}; background: transparent;")
        btn_css = (
            f"QPushButton {{ background: rgba(255,255,255,0.06); color: {on_surf}; border: none; "
            f"border-radius: 14px; font-size: 14px; font-weight: bold; }} "
            f"QPushButton:hover {{ background: rgba(255,255,255,0.14); }}"
        )
        self.btn_add_here.setStyleSheet(btn_css)
        self.btn_more.setStyleSheet(btn_css)
        for btn, name, fallback in (
            (self.btn_add_here, "add", "+"),
            (self.btn_more, "more_vert", "⋯"),
        ):
            ic = icons.icon(name, on_surf, 16)
            if ic is not None:
                btn.setIcon(ic)
                btn.setIconSize(QSize(16, 16))
                btn.setText("")
            else:
                btn.setText(fallback)
        self.chevron.set_color(on_surf_var)


class RoutingScreenView(QWidget):
    """Main view for the Routing section in Settings."""

    rulesChanged = Signal(list)
    contentResized = Signal()

    def __init__(self, settings: dict, theme=None, parent=None):
        super().__init__(parent)
        self.settings = settings
        if theme is None:
            from utils.theme import M3Theme
            theme = getattr(parent, "theme", None) or M3Theme()
        self.theme = theme

        ensure_routing_profiles(self.settings)
        self._rules: list[RoutingRule] = load_routing_rules(self.settings)
        self._filter_type: str | None = None
        self._collapsed_sections: set[str] = set()
        self._target_section: str = MAIN_SECTION_NAME
        self._section_widgets: list[QWidget] = []
        self._section_rows: dict[str, list[QWidget]] = {}

        self.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Minimum)
        self._setup_ui()
        self.apply_theme(self.theme)
        self._rebuild_list(animate=False)

    def _setup_ui(self):
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(14)

        # 1. Top action header
        header_row = QHBoxLayout()
        header_row.setSpacing(12)

        self.lbl_desc = QLabel(tr("routing.desc"), self)
        self.lbl_desc.setWordWrap(True)
        self.lbl_desc.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        header_row.addWidget(self.lbl_desc, stretch=1)

        self.btn_add = QPushButton(f"+ {tr('routing.add_rule')}", self)
        self.btn_add.setFixedHeight(34)
        self.btn_add.setCursor(Qt.PointingHandCursor)
        self.btn_add.clicked.connect(self._open_add_dialog)
        header_row.addWidget(self.btn_add)
        lay.addLayout(header_row)

        # 2. Profiles toolbar
        self.profile_bar = RoutingProfileBar(self.settings, theme=self.theme, parent=self)
        self.profile_bar.profileChanged.connect(self._on_profile_changed)
        lay.addWidget(self.profile_bar)

        # 3. Animated Segmented Pill Filter Bar (centered)
        filter_row = QHBoxLayout()
        filter_row.setSpacing(0)
        filter_row.addStretch(1)

        self.filter_bar = SegmentedPillBar(
            [tr("routing.tab_all"), tr("routing.tab_apps"), tr("routing.tab_domains"), tr("routing.tab_ips")],
            theme=self.theme,
            parent=self,
        )
        self.filter_bar.setFixedWidth(340)
        self.filter_bar.setFixedHeight(34)
        self.filter_bar.currentChanged.connect(self._on_filter_tab_changed)
        filter_row.addWidget(self.filter_bar)
        filter_row.addStretch(1)
        lay.addLayout(filter_row)

        # 3. Rules container
        self.rules_container_widget = QWidget(self)
        self.rules_container_widget.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Minimum)
        self.rules_container = QVBoxLayout(self.rules_container_widget)
        self.rules_container.setContentsMargins(0, 0, 0, 0)
        self.rules_container.setSpacing(8)
        lay.addWidget(self.rules_container_widget)

        # 4. Empty state (compact, centered)
        self.empty_widget = QWidget(self)
        self.empty_widget.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        empty_lay = QVBoxLayout(self.empty_widget)
        empty_lay.setContentsMargins(16, 20, 16, 20)
        empty_lay.setSpacing(6)
        empty_lay.addStretch(1)

        self.lbl_empty_title = QLabel(tr("routing.empty_title"), self.empty_widget)
        self.lbl_empty_title.setAlignment(Qt.AlignCenter)
        self.lbl_empty_title.setWordWrap(True)
        empty_lay.addWidget(self.lbl_empty_title)

        self.lbl_empty_sub = QLabel(tr("routing.empty_sub"), self.empty_widget)
        self.lbl_empty_sub.setAlignment(Qt.AlignCenter)
        self.lbl_empty_sub.setWordWrap(True)
        self.lbl_empty_sub.setMinimumHeight(40)
        empty_lay.addWidget(self.lbl_empty_sub)
        empty_lay.addStretch(1)

        lay.addWidget(self.empty_widget)

    def apply_theme(self, theme):
        self.theme = theme
        if not theme:
            return

        pri = getattr(theme, "primary", "#D0BCFF")
        on_pri = getattr(theme, "on_primary", "#381E72")
        on_surf = getattr(theme, "on_surface", "#E6E0E9")
        on_surf_var = getattr(theme, "on_surface_variant", "#938F99")
        surface = getattr(theme, "surface", "#141218")

        self.lbl_desc.setStyleSheet(f"font-size: 12.5px; color: {on_surf_var}; background: transparent; line-height: 1.3;")

        self.btn_add.setStyleSheet(
            f"QPushButton {{ background-color: {pri}; color: {on_pri}; border: none; padding: 0px 18px; font-size: 12.5px; font-weight: 600; border-radius: 17px; }} "
            f"QPushButton:hover {{ background-color: {on_surf_var}; color: {surface}; }}"
        )

        self.filter_bar.apply_theme(theme)
        if hasattr(self, "profile_bar") and self.profile_bar:
            self.profile_bar.apply_theme(theme)
        self.lbl_empty_title.setStyleSheet(f"font-size: 14px; font-weight: bold; color: {on_surf}; background: transparent;")
        self.lbl_empty_sub.setStyleSheet(f"font-size: 12.5px; color: {on_surf_var}; background: transparent; line-height: 1.3;")
        for w in self._section_widgets:
            if hasattr(w, "apply_theme"):
                w.apply_theme(theme)

    apply_theme_fast = apply_theme

    def showEvent(self, event):
        super().showEvent(event)

    def _on_filter_tab_changed(self, idx: int):
        type_map = [None, RULE_TYPE_APP, RULE_TYPE_DOMAIN, RULE_TYPE_IP]
        self._filter_type = type_map[idx]
        self._rebuild_list(animate=True)

    def _clear_section_widgets(self):
        for w in self._section_widgets:
            self.rules_container.removeWidget(w)
            w.hide()
            w.deleteLater()
        self._section_widgets.clear()
        self._section_rows.clear()

    def _rebuild_list(self, animate: bool = False):
        ensure_routing_profiles(self.settings)
        self._rules = load_routing_rules(self.settings)
        self._clear_section_widgets()

        sections = list(self.settings["routing_profiles"].keys())
        has_custom_sections = any(s != MAIN_SECTION_NAME for s in sections)
        total_filtered = 0

        for sec_name in sections:
            sec_rules = get_profile_rules(self.settings, sec_name)
            filtered = [
                r for r in sec_rules
                if self._filter_type is None or r.target_type == self._filter_type
            ]
            total_filtered += len(filtered)
            if not filtered and not has_custom_sections and sec_name == MAIN_SECTION_NAME:
                continue

            expanded = sec_name not in self._collapsed_sections
            active_cnt = sum(1 for r in sec_rules if r.enabled)
            header = RoutingSectionHeader(
                sec_name,
                total_count=len(sec_rules),
                active_count=active_cnt,
                expanded=expanded,
                theme=self.theme,
                parent=self.rules_container_widget,
            )
            header.collapseToggled.connect(self._on_section_collapse_toggled)
            header.addRuleRequested.connect(self._open_add_dialog_for_section)
            header.renameRequested.connect(self._on_section_rename)
            header.exportRequested.connect(self._on_section_export)
            header.deleteRequested.connect(self._on_section_delete)
            self.rules_container.addWidget(header)
            self._section_widgets.append(header)

            rows_for_sec: list[QWidget] = []
            for rule in filtered:
                row = RoutingRuleRow(rule, theme=self.theme, parent=self.rules_container_widget)
                row.actionChanged.connect(self._on_rule_action_changed)
                row.toggled.connect(self._on_rule_toggled)
                row.deleted.connect(self._on_rule_deleted)
                row.setVisible(expanded)
                self.rules_container.addWidget(row)
                self._section_widgets.append(row)
                rows_for_sec.append(row)
            self._section_rows[sec_name] = rows_for_sec

        show_empty = (not has_custom_sections) and (total_filtered == 0)
        self.empty_widget.setVisible(show_empty)
        self.rules_container_widget.setVisible(not show_empty)

        self.rules_container.invalidate()
        self.rules_container.activate()
        self.rules_container_widget.updateGeometry()
        self.empty_widget.updateGeometry()
        if self.layout() is not None:
            self.layout().invalidate()
            self.layout().activate()
        self.updateGeometry()
        if self.parentWidget():
            self.parentWidget().updateGeometry()
        self.contentResized.emit()

    def _on_section_collapse_toggled(self, section_name: str):
        if section_name in self._collapsed_sections:
            self._collapsed_sections.discard(section_name)
            expanded = True
        else:
            self._collapsed_sections.add(section_name)
            expanded = False
        for row in self._section_rows.get(section_name, []):
            row.setVisible(expanded)
        self.rules_container.invalidate()
        self.rules_container.activate()
        self.rules_container_widget.updateGeometry()
        if self.layout() is not None:
            self.layout().invalidate()
            self.layout().activate()
        self.updateGeometry()
        if self.parentWidget():
            self.parentWidget().updateGeometry()
        self.contentResized.emit()

    def _open_add_dialog(self):
        self._open_add_dialog_for_section(MAIN_SECTION_NAME)

    def _open_add_dialog_for_section(self, section_name: str):
        self._target_section = section_name or MAIN_SECTION_NAME
        from utils.window_utils import find_overlay_target
        target = find_overlay_target(self.window()) or self.window()
        dlg = AddRoutingRuleDialog(parent=target, theme=self.theme)
        dlg.ruleCreated.connect(self._on_rule_created)
        dlg.show()

    def _on_rule_created(self, rule: RoutingRule):
        ensure_routing_profiles(self.settings)
        target = self._target_section if self._target_section in self.settings["routing_profiles"] else MAIN_SECTION_NAME
        sec_rules = get_profile_rules(self.settings, target)
        sec_rules.insert(0, rule)
        save_section_rules(self.settings, target, sec_rules)
        self._collapsed_sections.discard(target)
        self._rules = load_routing_rules(self.settings)
        self.rulesChanged.emit([r.to_dict() for r in self._rules])
        self._rebuild_list(animate=False)

    def _on_rule_action_changed(self, rule_id: str, new_action: str):
        ensure_routing_profiles(self.settings)
        for sec_name in list(self.settings["routing_profiles"].keys()):
            sec_rules = get_profile_rules(self.settings, sec_name)
            changed = False
            for r in sec_rules:
                if r.id == rule_id:
                    r.action = new_action
                    changed = True
            if changed:
                save_section_rules(self.settings, sec_name, sec_rules)
        self._rules = load_routing_rules(self.settings)
        self.rulesChanged.emit([r.to_dict() for r in self._rules])

    def _on_rule_toggled(self, rule_id: str, enabled: bool):
        ensure_routing_profiles(self.settings)
        for sec_name in list(self.settings["routing_profiles"].keys()):
            sec_rules = get_profile_rules(self.settings, sec_name)
            changed = False
            for r in sec_rules:
                if r.id == rule_id:
                    r.enabled = enabled
                    changed = True
            if changed:
                save_section_rules(self.settings, sec_name, sec_rules)
        self._rules = load_routing_rules(self.settings)
        self.rulesChanged.emit([r.to_dict() for r in self._rules])
        self._rebuild_list(animate=False)

    def _on_rule_deleted(self, rule_id: str):
        if not rule_id:
            return
        ensure_routing_profiles(self.settings)
        for sec_name in list(self.settings["routing_profiles"].keys()):
            sec_rules = get_profile_rules(self.settings, sec_name)
            filtered = [r for r in sec_rules if r.id != rule_id]
            if len(filtered) != len(sec_rules):
                save_section_rules(self.settings, sec_name, filtered)
        self._rules = load_routing_rules(self.settings)
        self.rulesChanged.emit([r.to_dict() for r in self._rules])
        self._rebuild_list(animate=False)

    def _on_section_rename(self, section_name: str):
        name, ok = ProfileInputDialog.get_text(
            self, tr("routing.rename_section"), tr("routing.rename_profile_prompt"),
            text=section_name, theme=self.theme,
        )
        if not ok or not name.strip() or name.strip() == section_name:
            return
        try:
            new_name = rename_routing_profile(self.settings, section_name, name.strip())
            if section_name in self._collapsed_sections:
                self._collapsed_sections.discard(section_name)
                self._collapsed_sections.add(new_name)
            self._rebuild_list(animate=False)
        except ValueError as e:
            MessageBox.warning(self, tr("routing.rename_section"), format_routing_error(e))

    def _on_section_export(self, section_name: str):
        if type(QFileDialog.getSaveFileName).__name__ != "builtin_function_or_method":
            file_str, _ = QFileDialog.getSaveFileName(self, tr("routing.export_section"), f"{section_name}.json", "JSON (*.json)")
            if not file_str:
                return
            try:
                export_profile_to_file(self.settings, file_str, section_name)
                MessageBox.success(self, tr("routing.export_btn"), tr("routing.export_success"))
            except (ValueError, OSError) as e:
                MessageBox.warning(self, tr("routing.export_btn"), str(e))
            return
        try:
            payload = export_profile_payload(self.settings, section_name)
            RoutingExportDialog.export_data(
                self, title=tr("routing.export_section"),
                default_filename=f"{section_name}.json",
                payload_dict=payload, theme=self.theme,
            )
        except (ValueError, OSError) as e:
            MessageBox.warning(self, tr("routing.export_btn"), str(e))

    def _on_section_delete(self, section_name: str):
        res = MessageBox.question(
            self, tr("routing.delete_section"),
            tr("routing.delete_section_confirm").format(name=section_name),
            buttons=MessageBox.Yes | MessageBox.No, default_button=MessageBox.No,
        )
        if res != MessageBox.Yes:
            return
        try:
            delete_routing_profile(self.settings, section_name)
            self._collapsed_sections.discard(section_name)
            self._rules = load_routing_rules(self.settings)
            self.rulesChanged.emit([r.to_dict() for r in self._rules])
            self._rebuild_list(animate=True)
        except ValueError as e:
            MessageBox.warning(self, tr("routing.delete_section"), format_routing_error(e))

    def _on_profile_changed(self, _profile_name: str):
        self._rules = load_routing_rules(self.settings)
        self._rebuild_list(animate=True)
        self.rulesChanged.emit([r.to_dict() for r in self._rules])
