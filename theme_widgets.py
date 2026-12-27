"""主题相关的选择控件：首页三态开关、设置页模式卡片与颜色圆点。"""
import sys
from pathlib import Path

from PySide6.QtCore import (
    QPropertyAnimation, QRectF, QSize, Qt, QVariantAnimation, Signal,
)
from PySide6.QtGui import (
    QColor, QPainter, QPen,
)
from PySide6.QtWidgets import (
    QAbstractButton, QButtonGroup, QFrame, QHBoxLayout, QLabel,
    QVBoxLayout, QWidget,
)

import cursor_theme
import theme
from motion import AnimatedButton, motion_enabled, tween

MODE_ICONS = {"light": "sun.png", "system": "monitor.png", "dark": "moon.png"}


def _resource(name):
    base = getattr(sys, "_MEIPASS", None)
    root = Path(base) if base else Path(__file__).resolve().parent
    return root / name


class ThemeSwitch(QWidget):
    """浅色 / 跟随系统 / 深色 的三段开关。"""
    modeChanged = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize(106, 34)
        self._mode = "system"
        self._pal = theme.palette("system", theme.DEFAULT_ACCENT)

        self.frame = QFrame(self)
        self.frame.setObjectName("themeSwitchFrame")
        self.frame.setGeometry(self.rect())
        self.indicator = QFrame(self.frame)
        self.indicator.setObjectName("themeSwitchIndicator")
        self.indicator.lower()

        layout = QHBoxLayout(self.frame)
        layout.setContentsMargins(5, 3, 5, 3)
        layout.setSpacing(0)
        self.buttons = []
        group = QButtonGroup(self)
        for mode, tip in (("light", "浅色"), ("system", "跟随系统"), ("dark", "深色")):
            button = AnimatedButton(parent=self.frame)
            button.setFixedSize(32, 28)
            button.setCheckable(True)
            group.addButton(button)
            button.setAccessibleName(tip)
            button.setFlat(True)
            button.setStyleSheet(
                "QPushButton { background: transparent; border: 0; padding: 0;"
                " min-height: 0; }")
            button.setCursor(cursor_theme.hand())
            button.setToolTip(tip)
            button.setProperty("mode", mode)
            button.clicked.connect(
                lambda _=False, value=mode: self._choose(value))
            layout.addWidget(button)
            self.buttons.append(button)

        self._anim = QPropertyAnimation(self.indicator, b"geometry", self)
        self.set_palette(self._pal)
        self.set_mode(self._mode)

    def mode(self):
        return self._mode

    def set_mode(self, mode, emit=False):
        if mode not in theme.MODES:
            mode = "system"
        self._mode = mode
        for button in self.buttons:
            active = button.property("mode") == mode
            button.setChecked(active)
            button.setIcon(self._icon(button.property("mode"), active))
            button.setIconSize(QSize(17, 17))
        self._move(animate=True)
        if emit:
            self.modeChanged.emit(mode)

    def set_palette(self, pal):
        self._pal = pal
        self.frame.setStyleSheet(
            "QFrame#themeSwitchFrame { background: %s; border: 0;"
            " border-radius: 17px; }" % pal["segment_bg"])
        self.indicator.setStyleSheet(
            "QFrame#themeSwitchIndicator { background: %s; border: 0;"
            " border-radius: 10px; }" % pal["accent"])
        for button in self.buttons:
            active = button.property("mode") == self._mode
            button.setIcon(self._icon(button.property("mode"), active))
            button.setIconSize(QSize(17, 17))

    def _choose(self, mode):
        if mode != self._mode:
            self.modeChanged.emit(mode)

    def selected_center(self):
        return self._selected().mapTo(self, self._selected().rect().center())

    def _selected(self):
        return next(button for button in self.buttons if button.property("mode") == self._mode)

    def _move(self, animate):
        self.frame.layout().activate()
        target = self._selected().geometry().adjusted(3, 1, -3, -1)
        if animate and self.isVisible() and motion_enabled():
            tween(self._anim, self.indicator.geometry(), target, 220)
        else:
            self._anim.stop()
            self.indicator.setGeometry(target)

    def _icon(self, mode, active):
        color = self._pal["accent_ink"] if active else self._pal["text_dim"]
        return theme.tinted_icon(_resource(MODE_ICONS.get(mode, "monitor.png")), color)

    def showEvent(self, event):
        super().showEvent(event)
        self._move(animate=False)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.frame.setGeometry(self.rect())
        self._move(animate=False)


class ThemeModeCards(QWidget):
    modeChanged = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._mode = "system"
        self._pal = theme.palette("system", theme.DEFAULT_ACCENT)
        self._cards = {}
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)
        group = QButtonGroup(self)
        for mode, label in (("light", "浅色"), ("system", "跟随系统"), ("dark", "深色")):
            card = AnimatedButton()
            card.setFixedSize(142, 108)
            card.setAccessibleName(label)
            card.setCheckable(True)
            group.addButton(card)
            card.setObjectName("themeCard")
            card.setCursor(cursor_theme.hand())
            card.clicked.connect(lambda _=False, value=mode: self.set_mode(value, emit=True))
            inner = QVBoxLayout(card)
            inner.setContentsMargins(9, 8, 9, 8)
            inner.setSpacing(4)
            preview = QLabel()
            preview.setFixedSize(120, 70)
            preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
            preview.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
            text = QLabel(label)
            text.setObjectName("section")
            text.setAlignment(Qt.AlignmentFlag.AlignCenter)
            text.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
            inner.addWidget(preview, 0, Qt.AlignmentFlag.AlignHCenter)
            inner.addWidget(text)
            self._cards[mode] = (card, preview, text)
            layout.addWidget(card)
        layout.addStretch(1)
        self.set_palette(self._pal)

    def mode(self):
        return self._mode

    def selected_center(self, relative_to):
        card = self._cards.get(self._mode, (None, None, None))[0]
        if card is None:
            return None
        return card.mapTo(relative_to, card.rect().center())

    def set_mode(self, mode, emit=False):
        if mode not in theme.MODES:
            mode = "system"
        changed = mode != self._mode
        self._mode = mode
        self._restyle()
        if emit and changed:
            self.modeChanged.emit(mode)

    def set_palette(self, pal):
        self._pal = pal
        for mode, (_card, preview, _text) in self._cards.items():
            preview.setPixmap(theme.mode_preview(
                mode, pal["accent_key"], preview.width(), preview.height(), self.devicePixelRatioF()))
        self._restyle()

    def _restyle(self):
        for mode, (card, _preview, _text) in self._cards.items():
            card.setChecked(mode == self._mode)


class _Swatch(QAbstractButton):
    def __init__(self, color, parent=None):
        super().__init__(parent)
        self._color = color
        self._pal = theme.palette("system", theme.DEFAULT_ACCENT)
        self._hover = 0.0
        self._anim = QVariantAnimation(self)
        self._anim.valueChanged.connect(self._set_hover)
        self.setCheckable(True)
        self.setFixedSize(30, 30)
        self.setCursor(cursor_theme.hand())

    def set_palette(self, pal):
        self._pal = pal
        self.update()

    def _set_hover(self, value):
        self._hover = value
        self.update()

    def enterEvent(self, event):
        super().enterEvent(event)
        if motion_enabled():
            tween(self._anim, self._hover, 1.0, 160)
        else:
            self._set_hover(1.0)

    def leaveEvent(self, event):
        super().leaveEvent(event)
        if motion_enabled():
            tween(self._anim, self._hover, 0.0, 160)
        else:
            self._set_hover(0.0)

    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        if self.isChecked() or self.hasFocus() or self._hover:
            color = QColor(self._pal["title"])
            color.setAlphaF(1.0 if self.isChecked() or self.hasFocus() else 0.5 * self._hover)
            painter.setPen(QPen(color, 1.6))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawEllipse(QRectF(2.5, 2.5, 25, 25))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(self._color))
        radius = 8.5 + self._hover * 1.5
        painter.drawEllipse(QRectF(15 - radius, 15 - radius, radius * 2, radius * 2))


class ColorSwatches(QWidget):
    accentChanged = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._pal = theme.palette("system", theme.DEFAULT_ACCENT)
        self._accent = theme.DEFAULT_ACCENT
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)
        group = QButtonGroup(self)
        group.setExclusive(True)
        self._buttons = {}
        for item in theme.ACCENTS:
            button = _Swatch(item["base"])
            button.setToolTip(item["name"])
            button.setAccessibleName(item["name"])
            button.clicked.connect(
                lambda _=False, key=item["key"]: self.set_accent(key, emit=True))
            group.addButton(button)
            self._buttons[item["key"]] = button
            layout.addWidget(button)
        layout.addStretch(1)
        self.set_accent(self._accent)

    def accent(self):
        return self._accent

    def set_accent(self, key, emit=False):
        if key not in self._buttons:
            key = theme.DEFAULT_ACCENT
        self._accent = key
        for item in theme.ACCENTS:
            self._buttons[item["key"]].setChecked(item["key"] == key)
        if emit:
            self.accentChanged.emit(key)

    def set_palette(self, pal):
        self._pal = pal
        for button in self._buttons.values():
            button.set_palette(pal)
