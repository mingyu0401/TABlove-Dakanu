"""主题相关的选择控件：首页三态开关、设置页模式卡片与颜色圆点。"""
import math
import sys
import time
from pathlib import Path

from PySide6.QtCore import (
    QEasingCurve, QPointF, QPropertyAnimation, QRectF, QSize, Qt, QTimer,
    Signal,
)
from PySide6.QtGui import (
    QColor, QGuiApplication, QPainter, QPainterPath, QPen, QPixmap,
)
from PySide6.QtWidgets import (
    QAbstractButton, QButtonGroup, QFrame, QHBoxLayout, QLabel, QPushButton,
    QVBoxLayout, QWidget,
)

import cursor_theme
import theme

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
        self.setFixedSize(112, 38)
        self._mode = "system"
        self._pal = theme.palette("system", theme.DEFAULT_ACCENT)

        self.frame = QFrame(self)
        self.frame.setObjectName("themeSwitchFrame")
        self.frame.setGeometry(0, 0, 112, 38)
        self.indicator = QFrame(self.frame)
        self.indicator.setObjectName("themeSwitchIndicator")
        self.indicator.lower()

        layout = QHBoxLayout(self.frame)
        layout.setContentsMargins(5, 4, 5, 4)
        layout.setSpacing(0)
        self.buttons = []
        for mode, tip in (("light", "浅色"), ("system", "跟随系统"), ("dark", "深色")):
            button = QPushButton(self.frame)
            button.setFixedSize(34, 30)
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
        self._anim.setDuration(170)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self.set_palette(self._pal)
        self._move(animate=False)

    def mode(self):
        return self._mode

    def set_mode(self, mode, emit=False):
        if mode not in theme.MODES:
            mode = "system"
        self._mode = mode
        for button in self.buttons:
            active = button.property("mode") == mode
            button.setIcon(self._icon(button.property("mode"), active))
            button.setIconSize(QSize(17, 17))
        self._move(animate=True)
        if emit:
            self.modeChanged.emit(mode)

    def set_palette(self, pal):
        self._pal = pal
        self.frame.setStyleSheet(
            "QFrame#themeSwitchFrame { background: %s; border: 0;"
            " border-radius: 19px; }" % pal["bg_bottom"])
        self.indicator.setStyleSheet(
            "QFrame#themeSwitchIndicator { background: %s; border: 0;"
            " border-radius: 14px; }" % pal["accent"])
        for button in self.buttons:
            active = button.property("mode") == self._mode
            button.setIcon(self._icon(button.property("mode"), active))
            button.setIconSize(QSize(17, 17))

    def _choose(self, mode):
        if mode != self._mode:
            self.modeChanged.emit(mode)

    def _move(self, animate):
        target = None
        for button in self.buttons:
            if button.property("mode") == self._mode:
                target = button
                break
        if target is None:
            return
        self.frame.layout().activate()
        geometry = target.geometry()
        side = 28
        circle = geometry.adjusted(
            (geometry.width() - side) // 2,
            (geometry.height() - side) // 2,
            -(geometry.width() - side) // 2,
            -(geometry.height() - side) // 2)
        if animate and self.isVisible():
            self._anim.stop()
            self._anim.setStartValue(self.indicator.geometry())
            self._anim.setEndValue(circle)
            self._anim.start()
        else:
            self.indicator.setGeometry(circle)

    def _icon(self, mode, active):
        color = self._pal["accent_ink"] if active else self._pal["text_dim"]
        return theme.tinted_icon(_resource(MODE_ICONS.get(mode, "monitor.png")), color)

    def showEvent(self, event):
        super().showEvent(event)
        self._move(animate=False)

    def resizeEvent(self, event):
        super().resizeEvent(event)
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
        for mode, label in (("light", "浅色"), ("dark", "深色"), ("system", "跟随系统")):
            card = QFrame()
            card.setObjectName("themeCard")
            card.setCursor(cursor_theme.hand())
            card.mousePressEvent = lambda _event, value=mode: self.set_mode(value, emit=True)
            inner = QVBoxLayout(card)
            inner.setContentsMargins(10, 10, 10, 9)
            inner.setSpacing(7)
            preview = QLabel()
            preview.setFixedSize(156, 86)
            preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
            preview.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
            text = QLabel(label)
            text.setObjectName("section")
            text.setAlignment(Qt.AlignmentFlag.AlignCenter)
            text.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
            inner.addWidget(preview)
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
        self._mode = mode
        self._restyle()
        if emit:
            self.modeChanged.emit(mode)

    def set_palette(self, pal):
        self._pal = pal
        for mode, (_card, preview, _text) in self._cards.items():
            preview.setPixmap(theme.mode_preview(mode, pal["accent_key"]))
        self._restyle()

    def _restyle(self):
        for mode, (card, _preview, _text) in self._cards.items():
            border = self._pal["accent"] if mode == self._mode else self._pal["card_border"]
            width = 2 if mode == self._mode else 1
            card.setStyleSheet(
                "QFrame#themeCard { background: %s; border: %dpx solid %s;"
                " border-radius: 10px; }"
                % (self._pal["card"], width, border))


class _Swatch(QAbstractButton):
    def __init__(self, color, parent=None):
        super().__init__(parent)
        self._color = color
        self._pal = theme.palette("system", theme.DEFAULT_ACCENT)
        self._hover = False
        self.setCheckable(True)
        self.setFixedSize(30, 30)
        self.setCursor(cursor_theme.hand())

    def set_palette(self, pal):
        self._pal = pal
        self.update()

    def enterEvent(self, event):
        self._hover = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event):
        self._hover = False
        self.update()
        super().leaveEvent(event)

    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        if self.isChecked():
            painter.setPen(QPen(QColor(self._pal["text"]), 2.2))
        elif self._hover:
            painter.setPen(QPen(QColor(self._pal["text_dim"]), 1.5))
        else:
            painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawEllipse(QRectF(2.5, 2.5, 25, 25))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(self._color))
        painter.drawEllipse(QRectF(6.5, 6.5, 17, 17))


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


class ThemeVeil(QWidget):
    """盖住旧界面，靠圆形区域扩散/收回来完成主题切换。"""

    def __init__(self, parent, pixmap, center, to_dark):
        super().__init__(parent)
        self._pixmap = pixmap
        self._center = QPointF(center)
        self._radius = 0.0
        self._to_dark = to_dark
        self._animation = None
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)
        self.setGeometry(parent.rect())

    def set_radius(self, value):
        self._radius = float(value)
        self.update()

    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        path = QPainterPath()
        if self._to_dark:
            path.addRect(QRectF(self.rect()))
            path.addEllipse(self._center, self._radius, self._radius)
            path.setFillRule(Qt.FillRule.OddEvenFill)
        else:
            path.addEllipse(self._center, self._radius, self._radius)
        painter.setClipPath(path)
        painter.drawPixmap(self.rect(), self._pixmap)


def frame_interval(parent=None):
    """一帧的毫秒数：跟随所在屏幕的刷新率（144Hz 约 7ms），拿不到时按 60 帧算。"""
    screen = None
    if parent is not None:
        try:
            screen = parent.screen()
        except (AttributeError, RuntimeError):
            screen = None
    if screen is None:
        screen = QGuiApplication.primaryScreen()
    rate = 0.0
    try:
        rate = float(screen.refreshRate()) if screen is not None else 0.0
    except (AttributeError, RuntimeError, TypeError, ValueError):
        rate = 0.0
    if rate < 30.0:
        rate = 60.0
    return max(4, int(round(1000.0 / rate)))


def play_veil(parent, pixmap, center, to_dark, duration=None):
    """盖住旧界面做圆形扩散。

    duration 省略时按扩散半径估算（参照 Steamcommunity 302 的做法：半径越大越久，
    夹在 340-620ms 之间），定时器间隔跟随屏幕刷新率而不是固定的 60 帧。
    """
    veil = ThemeVeil(parent, pixmap, center, to_dark)
    width, height = parent.width(), parent.height()
    cx, cy = center.x(), center.y()
    max_radius = math.hypot(max(cx, width - cx), max(cy, height - cy)) + 24
    if duration is None:
        duration = min(620, max(340, int(max_radius / 2.6)))
    start, end = (0.0, max_radius) if to_dark else (max_radius, 0.0)
    veil.set_radius(start)
    veil.show()
    veil.raise_()
    timer = QTimer(veil)
    timer.setTimerType(Qt.TimerType.PreciseTimer)
    timer.setInterval(frame_interval(parent))
    started = time.monotonic()
    last = [start]

    def tick():
        elapsed = time.monotonic() - started
        progress = min(1.0, elapsed / (duration / 1000.0))
        eased = 1.0 - (1.0 - progress) ** 3
        last[0] = start + (end - start) * eased
        veil.set_radius(last[0])
        if progress >= 1.0:
            timer.stop()
            veil.deleteLater()

    timer.timeout.connect(tick)
    veil._timer = timer
    timer.start()
    return veil
