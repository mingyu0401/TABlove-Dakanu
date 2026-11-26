"""主题相关的选择控件：首页三态开关、设置页模式卡片与颜色圆点。"""
from PySide6.QtCore import QEasingCurve, QPropertyAnimation, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import (
    QAbstractButton, QButtonGroup, QFrame, QHBoxLayout, QLabel, QPushButton,
    QVBoxLayout, QWidget,
)

import cursor_theme
import theme


class ThemeSwitch(QWidget):
    """浅色 / 跟随系统 / 深色 的三段开关。"""
    modeChanged = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize(104, 32)
        self._mode = "system"
        self._pal = theme.palette("system", theme.DEFAULT_ACCENT)

        self.frame = QFrame(self)
        self.frame.setObjectName("themeSwitchFrame")
        self.frame.setGeometry(0, 0, 104, 32)
        self.indicator = QFrame(self.frame)
        self.indicator.setObjectName("themeSwitchIndicator")
        self.indicator.lower()

        layout = QHBoxLayout(self.frame)
        layout.setContentsMargins(3, 3, 3, 3)
        layout.setSpacing(0)
        self.buttons = []
        for mode, tip in (("light", "浅色"), ("system", "跟随系统"), ("dark", "深色")):
            button = QPushButton(self.frame)
            button.setFixedSize(32, 26)
            button.setFlat(True)
            button.setStyleSheet(
                "QPushButton { background: transparent; border: 0; padding: 0;"
                " min-height: 0; }")
            button.setCursor(cursor_theme.hand())
            button.setToolTip(tip)
            button.setProperty("mode", mode)
            button.clicked.connect(
                lambda _=False, value=mode: self.set_mode(value, emit=True))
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
            "QFrame#themeSwitchFrame { background: %s; border: 1px solid %s;"
            " border-radius: 9px; }" % (pal["segment_bg"], pal["card_border"]))
        self.indicator.setStyleSheet(
            "QFrame#themeSwitchIndicator { background: %s; border: 0;"
            " border-radius: 7px; }" % pal["segment_indicator"])
        for button in self.buttons:
            active = button.property("mode") == self._mode
            button.setIcon(self._icon(button.property("mode"), active))
            button.setIconSize(QSize(17, 17))

    def _move(self, animate):
        target = None
        for button in self.buttons:
            if button.property("mode") == self._mode:
                target = button
                break
        if target is None:
            return
        geometry = target.geometry()
        if animate:
            self._anim.stop()
            self._anim.setStartValue(self.indicator.geometry())
            self._anim.setEndValue(geometry)
            self._anim.start()
        else:
            self.indicator.setGeometry(geometry)

    def _icon(self, mode, active):
        color = self._pal["title"] if active else self._pal["text_dim"]
        return QIcon(_draw_mode_icon(mode, color))


def _draw_mode_icon(mode, color):
    pixmap = QPixmap(36, 36)
    pixmap.setDevicePixelRatio(2)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    pen = QPen(QColor(color), 1.5)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    painter.setPen(pen)
    if mode == "light":
        painter.drawEllipse(QRectF(5.5, 5.5, 7, 7))
        for x1, y1, x2, y2 in ((9, 1.8, 9, 3.4), (9, 14.6, 9, 16.2),
                               (1.8, 9, 3.4, 9), (14.6, 9, 16.2, 9),
                               (3.9, 3.9, 5.0, 5.0), (13.0, 13.0, 14.1, 14.1),
                               (3.9, 14.1, 5.0, 13.0), (13.0, 5.0, 14.1, 3.9)):
            painter.drawLine(x1, y1, x2, y2)
    elif mode == "dark":
        outer = QPainterPath()
        outer.addEllipse(QRectF(3.2, 3.2, 11.6, 11.6))
        cut = QPainterPath()
        cut.addEllipse(QRectF(7.6, 1.6, 10.4, 10.4))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(color))
        painter.drawPath(outer.subtracted(cut))
    else:
        painter.drawRoundedRect(QRectF(2.2, 3.6, 13.6, 9.4), 1.7, 1.7)
        painter.drawLine(6.2, 15.2, 11.8, 15.2)
        painter.drawLine(9, 13.0, 9, 15.2)
    painter.end()
    return pixmap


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
