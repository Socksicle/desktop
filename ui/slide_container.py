"""Animated horizontal slide container for seamless page transitions."""

from PySide6.QtCore import (
    Qt, QSize, QPoint, QPropertyAnimation, QVariantAnimation, Signal, Property, QEvent,
)
from PySide6.QtGui import QPainter, QPixmap
from PySide6.QtWidgets import QWidget, QSizePolicy, QApplication

from ui.anim_utils import fluid_easing


class SlideContainer(QWidget):
    """Container widget that slides horizontally between pages while matching active page height."""

    currentChanged = Signal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._widgets: list[QWidget] = []
        self._current_idx: int = 0
        self._target_idx: int = -1
        self._anim_group: QVariantAnimation | None = None
        self._pix_curr: QPixmap | None = None
        self._pix_next: QPixmap | None = None
        self._x_curr: int = 0
        self._x_next: int = 0
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Maximum)

    def addWidget(self, widget: QWidget):
        widget.setParent(self)
        if self._widgets:
            widget.hide()
        else:
            widget.show()
        self._widgets.append(widget)

    def count(self) -> int:
        return len(self._widgets)

    def widget(self, idx: int) -> QWidget | None:
        return self._widgets[idx] if 0 <= idx < len(self._widgets) else None

    def indexOf(self, widget: QWidget) -> int:
        try:
            return self._widgets.index(widget)
        except ValueError:
            return -1

    def currentWidget(self) -> QWidget | None:
        return self._widgets[self._current_idx] if 0 <= self._current_idx < len(self._widgets) else None

    def currentIndex(self) -> int:
        return self._current_idx

    def setCurrentIndex(self, idx: int):
        self.slide_to_index(idx, animated=False)

    def setCurrentWidget(self, widget: QWidget):
        idx = self.indexOf(widget)
        if idx >= 0:
            self.setCurrentIndex(idx)

    def _get_widget_height(self, w: QWidget | None) -> int:
        if not w:
            return 50
        target_w = self.width() if self.width() > 0 else 408
        if w.width() != target_w:
            w.resize(target_w, max(w.height(), 50))
        lay = w.layout()
        if lay:
            lay.activate()
        sh = w.sizeHint()
        if sh.isValid() and sh.height() > 0:
            return sh.height()
        return max(w.height(), 50)

    def sizeHint(self) -> QSize:
        cw = self.currentWidget()
        if cw:
            h = self._get_widget_height(cw)
            p = self.parentWidget()
            pw = (p.width() - 32) if p and p.width() > 64 else 408
            w = max(self.width(), pw)
            return QSize(w, h)
        return QSize(0, 0)

    def minimumSizeHint(self) -> QSize:
        cw = self.currentWidget()
        if cw:
            msh = cw.minimumSizeHint()
            h = msh.height() if msh.isValid() and msh.height() > 0 else 0
            w = msh.width() if msh.isValid() and msh.width() > 0 else 0
            return QSize(w, h)
        return QSize(0, 0)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if not self._anim_group:
            cw = self.currentWidget()
            if cw:
                cw.setGeometry(0, 0, self.width(), self.height())

    def paintEvent(self, event):
        if self._pix_curr is None and self._pix_next is None:
            return
        p = QPainter(self)
        if self._pix_curr is not None:
            p.drawPixmap(self._x_curr, 0, self._pix_curr)
        if self._pix_next is not None:
            p.drawPixmap(self._x_next, 0, self._pix_next)
        p.end()

    def slide_to_index(self, next_idx: int, animated: bool = True):
        if next_idx < 0 or next_idx >= len(self._widgets):
            return
        if next_idx == self._current_idx and not self._anim_group:
            return

        is_running = bool(self._anim_group and self._anim_group.state() == QVariantAnimation.Running)
        if is_running and next_idx == self._target_idx:
            return

        if self._anim_group:
            self._anim_group.stop()
            self._anim_group = None
            self._pix_curr = None
            self._pix_next = None

        is_fixed_height = (self.minimumHeight() == self.maximumHeight() and self.maximumHeight() < 16777215)

        qapp = QApplication.instance()
        is_offscreen = bool(qapp and qapp.platformName() == "offscreen")

        if not animated or not self.isVisible() or is_offscreen:
            self._current_idx = next_idx
            if not is_fixed_height:
                self.setMaximumHeight(16777215)
                self.setMinimumHeight(0)
            for i, w in enumerate(self._widgets):
                w.move(0, 0)
                w.setVisible(i == next_idx)
            self.updateGeometry()
            p = self.parentWidget()
            if p:
                p.updateGeometry()
            self.currentChanged.emit(next_idx)
            return

        self._target_idx = next_idx
        curr_w = self.currentWidget()
        next_w = self._widgets[next_idx]

        w = self.width() if self.width() > 0 else 408
        h_curr = curr_w.height() if (curr_w and curr_w.height() > 0) else self._get_widget_height(curr_w)
        h_next = self._get_widget_height(next_w)

        offset = w if next_idx > self._current_idx else -w

        if not is_fixed_height:
            self.setFixedHeight(max(h_curr, h_next))

        curr_w.setGeometry(0, 0, w, h_curr)
        next_w.setGeometry(0, 0, w, h_next)
        curr_w.ensurePolished()
        next_w.ensurePolished()

        self._pix_curr = curr_w.grab()
        self._pix_next = next_w.grab()
        curr_w.hide()
        next_w.hide()
        self._x_curr = 0
        self._x_next = offset

        anim = QVariantAnimation(self)
        anim.setDuration(220)
        anim.setEasingCurve(fluid_easing())
        anim.setStartValue(0.0)
        anim.setEndValue(1.0)

        def _on_val(v):
            t = float(v)
            self._x_curr = int(round(-offset * t))
            self._x_next = int(round(offset * (1.0 - t)))
            self.update()

        def _on_done():
            self._pix_curr = None
            self._pix_next = None
            self._current_idx = next_idx
            self._target_idx = -1
            if not is_fixed_height:
                self.setMaximumHeight(16777215)
                self.setMinimumHeight(0)
            for i, w_item in enumerate(self._widgets):
                if i == next_idx:
                    w_item.move(0, 0)
                    w_item.resize(self.width(), self._get_widget_height(w_item))
                    w_item.show()
                else:
                    w_item.hide()
            self._anim_group = None
            self.updateGeometry()
            p = self.parentWidget()
            if p:
                p.updateGeometry()
            self.currentChanged.emit(next_idx)

        anim.valueChanged.connect(_on_val)
        anim.finished.connect(_on_done)
        self._anim_group = anim
        anim.start()


class SlideDeck(QWidget):
    """Deck container managing child cards with smooth horizontal slide and height transitions."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._cards: list[QWidget] = []
        self._active_card: QWidget | None = None
        self._card_a: QWidget | None = None
        self._card_b: QWidget | None = None
        self._forward: bool = True
        self._on_done = None
        self._prog: float = 0.0
        self._h_start: int = 0
        self._h_end: int = 0
        self._updating_height: bool = False
        self._pix_a: QPixmap | None = None
        self._pix_b: QPixmap | None = None
        self._xa: int = 0
        self._xb: int = 0

        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self._anim = QPropertyAnimation(self, b"slide_progress", self)
        self._anim.setDuration(220)
        self._anim.setEasingCurve(fluid_easing())
        self._anim.finished.connect(self._on_finished)

        self._height_anim = QPropertyAnimation(self, b"deck_height", self)
        self._height_anim.setDuration(180)
        self._height_anim.setEasingCurve(fluid_easing())

    def add_card(self, card: QWidget):
        card.setParent(self)
        card.setFixedWidth(self._card_width())
        card.hide()
        card.installEventFilter(self)
        self._cards.append(card)

    def _card_width(self) -> int:
        if self.width() >= 200:
            return self.width()
        p = self.parentWidget()
        if p and p.width() >= 232:
            return p.width() - 32
        return 408

    def _get_card_height(self, card: QWidget, w: int) -> int:
        lay = card.layout()
        hfw = 0
        if lay:
            # Never call invalidate() here: it posts QEvent.LayoutRequest back
            # to the card, which re-triggers eventFilter in an infinite loop.
            for i in range(lay.count()):
                item_w = lay.itemAt(i).widget()
                if item_w is not None and item_w.layout() is not None:
                    item_w.layout().activate()
            lay.activate()
            if lay.hasHeightForWidth():
                hfw = lay.heightForWidth(w)
        sh = card.sizeHint()
        sh_h = sh.height() if sh.isValid() and sh.height() > 0 else 0
        best = max(hfw, sh_h)
        return best if best > 0 else max(card.height(), 50)

    def sizeHint(self) -> QSize:
        w = self._card_width()
        h = self._get_card_height(self._active_card, w) if self._active_card else 0
        return QSize(w, max(h, 50))

    def get_slide_progress(self) -> float:
        return self._prog

    def set_slide_progress(self, val: float):
        self._prog = float(val)
        w = self._card_width()
        if self._forward:
            xa = int(round(-val * w))
            xb = int(round((1.0 - val) * w))
        else:
            xa = int(round(val * w))
            xb = int(round(-(1.0 - val) * w))
        if self._pix_a is not None or self._pix_b is not None:
            self._xa = xa
            self._xb = xb
            self.update()
        else:
            h = int(round(self._h_start + val * (self._h_end - self._h_start)))
            if self.height() != h:
                self.setFixedHeight(h)
            if self._card_a:
                self._card_a.move(xa, 0)
            if self._card_b:
                self._card_b.move(xb, 0)

    def paintEvent(self, event):
        if self._pix_a is None and self._pix_b is None:
            return
        p = QPainter(self)
        if self._pix_a is not None:
            p.drawPixmap(self._xa, 0, self._pix_a)
        if self._pix_b is not None:
            p.drawPixmap(self._xb, 0, self._pix_b)
        p.end()

    slide_progress = Property(float, get_slide_progress, set_slide_progress)

    def _get_deck_height(self) -> int:
        return self.height()

    def _set_deck_height(self, h: int):
        val = int(round(h))
        prev = self._updating_height
        self._updating_height = True
        try:
            self.setFixedHeight(val)
            if self._active_card and self._anim.state() != QPropertyAnimation.Running:
                card_h = max(val, getattr(self, "_target_card_h", val))
                self._active_card.setGeometry(0, 0, self._card_width(), card_h)
        finally:
            self._updating_height = prev

    deck_height = Property(int, _get_deck_height, _set_deck_height)

    def update_active_card_height(self, animated: bool = True):
        """Update deck and active card height when internal content changes dynamically."""
        if not self._active_card or self._updating_height or self._anim.state() == QPropertyAnimation.Running:
            return
        w = self._card_width()
        self._active_card.setFixedWidth(w)
        target_h = self._get_card_height(self._active_card, w)
        self._target_card_h = target_h
        if target_h == self.height():
            self._active_card.setGeometry(0, 0, w, target_h)
            return
        if (
            animated
            and self._height_anim.state() == QPropertyAnimation.Running
            and self._height_anim.endValue() == target_h
        ):
            return

        qapp = QApplication.instance()
        is_offscreen = bool(qapp and qapp.platformName() == "offscreen")
        if not animated or not self.isVisible() or is_offscreen:
            if self._height_anim.state() == QPropertyAnimation.Running:
                self._height_anim.stop()
            self._set_deck_height(target_h)
            return

        if self._height_anim.state() == QPropertyAnimation.Running:
            self._height_anim.stop()
        self._height_anim.setStartValue(self.height())
        self._height_anim.setEndValue(target_h)
        self._height_anim.start()

    def eventFilter(self, obj, event):
        if obj is self._active_card and event.type() == QEvent.LayoutRequest:
            if (
                not self._updating_height
                and self._anim.state() != QPropertyAnimation.Running
                and self._height_anim.state() != QPropertyAnimation.Running
            ):
                self.update_active_card_height(animated=True)
        return super().eventFilter(obj, event)

    def show_card(self, card: QWidget):
        if self._anim.state() == QPropertyAnimation.Running:
            self._anim.stop()
            if self._on_done:
                cb, self._on_done = self._on_done, None
                cb()
        if self._height_anim.state() == QPropertyAnimation.Running:
            self._height_anim.stop()
        self._pix_a, self._pix_b = None, None
        self._card_a, self._card_b, self._active_card = None, None, card
        w = self._card_width()
        card.setFixedWidth(w)
        h = self._get_card_height(card, w)
        self.setFixedHeight(h)
        self.resize(w, h)
        for c in self._cards:
            if c is card:
                c.setGeometry(0, 0, w, h)
                c.show()
            else:
                c.hide()

    def transition_to(self, card_a: QWidget, card_b: QWidget, forward: bool = True, animated: bool = True, on_done=None):
        qapp = QApplication.instance()
        is_offscreen = bool(qapp and qapp.platformName() == "offscreen")
        if not animated or not self.isVisible() or is_offscreen or card_a is card_b:
            self.show_card(card_b)
            if on_done:
                on_done()
            return

        if self._anim.state() == QPropertyAnimation.Running:
            self._anim.stop()
            self._pix_a, self._pix_b = None, None
            if self._on_done:
                cb, self._on_done = self._on_done, None
                cb()
        if self._height_anim.state() == QPropertyAnimation.Running:
            self._height_anim.stop()

        self._card_a, self._card_b, self._forward, self._on_done = card_a, card_b, forward, on_done
        w = self._card_width()
        card_a.setFixedWidth(w)
        self._h_start = self._get_card_height(card_a, w)
        card_b.setFixedWidth(w)
        self._h_end = self._get_card_height(card_b, w)

        card_a.setGeometry(0, 0, w, self._h_start)
        card_b.setGeometry(0, 0, w, self._h_end)
        card_a.ensurePolished()
        card_b.ensurePolished()

        # Blit pre-rendered pixmaps during the 220ms slide so Qt does not
        # re-layout and repaint dozens of QSS child widgets on every frame.
        self._pix_a = card_a.grab()
        self._pix_b = card_b.grab()
        card_a.hide()
        card_b.hide()

        self._xa = 0
        self._xb = w if forward else -w

        self.setFixedHeight(max(self._h_start, self._h_end))
        self._anim.setStartValue(0.0)
        self._anim.setEndValue(1.0)
        self._anim.start()

    def _on_finished(self):
        w = self._card_width()
        target = self._card_b
        self._pix_a, self._pix_b = None, None
        if self._card_a:
            self._card_a.hide()
        if target:
            target.setGeometry(0, 0, w, self._h_end)
            target.show()
            self._active_card = target
        self.setFixedHeight(self._h_end)
        self.resize(w, self._h_end)
        for c in self._cards:
            if c is not target:
                c.hide()
        self._card_a, self._card_b = None, None
        if self._on_done:
            cb, self._on_done = self._on_done, None
            cb()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self._card_a is not None or self._card_b is not None:
            return
        if self._anim.state() != QPropertyAnimation.Running and self._active_card:
            w = self._card_width()
            self._active_card.setFixedWidth(w)
            h = self._get_card_height(self._active_card, w)
            self._active_card.setGeometry(0, 0, w, h)
            self.setFixedHeight(h)

