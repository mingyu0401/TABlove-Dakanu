"""交互反馈和可中断的界面过渡。"""
import ctypes
import math
import sys
import time
from functools import lru_cache

from PySide6.QtCore import QEasingCurve, QEvent, QRectF, Qt, QTimer, QVariantAnimation
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QPushButton, QStackedWidget, QWidget


@lru_cache(maxsize=1)
def motion_enabled():
    if sys.platform == "win32":
        enabled = ctypes.c_int(1)
        if ctypes.windll.user32.SystemParametersInfoW(0x1042, 0, ctypes.byref(enabled), 0):
            return bool(enabled.value)
    return True


def tween(animation, start, end, duration):
    animation.stop()
    animation.setStartValue(start)
    animation.setEndValue(end)
    animation.setDuration(duration)
    animation.setEasingCurve(QEasingCurve.Type.OutCubic)
    animation.start()


class AnimatedButton(QPushButton):
    """保留 Qt 的键盘、焦点和无障碍行为，单独绘制悬停反馈。"""

    def __init__(self, text="", parent=None):
        super().__init__(text, parent)
        self._hover = 0.0
        self._motion = QVariantAnimation(self)
        self._motion.valueChanged.connect(self._set_hover)

    def _set_hover(self, value):
        self._hover = value
        self.update()

    def _move_hover(self, target):
        if motion_enabled() and self.isVisible():
            tween(self._motion, self._hover, target, 150)
        else:
            self._set_hover(target)

    def enterEvent(self, event):
        super().enterEvent(event)
        self._move_hover(1.0)

    def leaveEvent(self, event):
        super().leaveEvent(event)
        self._move_hover(0.0)

    def paintEvent(self, event):
        super().paintEvent(event)
        if not self.isEnabled() or not (self._hover or self.hasFocus()):
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        color = QColor(self.palette().link().color())
        if self.property("kind") == "primary":
            color = self.palette().buttonText().color()
        color.setAlphaF(0.82 if self.hasFocus() else 0.38 * self._hover)
        painter.setPen(QPen(color, 1.2))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRoundedRect(QRectF(self.rect()).adjusted(1, 1, -1, -1), 7, 7)


def _refresh_rate(screen):
    rate = screen.refreshRate() if screen is not None else 0
    return min(rate, 240.0) if math.isfinite(rate) and rate > 0 else 60.0


class SnapshotTransition(QWidget):
    """绘制上一画面的快照。当前组件保持可直接交互。"""

    def __init__(self, parent, snapshot, center=None):
        super().__init__(parent)
        self.snapshot = snapshot
        self.center = center
        self.progress = 0.0
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground)
        self.setGeometry(parent.rect())
        parent.installEventFilter(self)
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._timer.timeout.connect(self._frame)
        self._rate = 0.0
        if center is not None:
            dx = max(center.x(), self.width() - center.x())
            dy = max(center.y(), self.height() - center.y())
            self._radius = math.hypot(dx, dy)

    def start(self, duration):
        self._duration = duration / 1000
        self._started = time.perf_counter()
        self.show()
        self.raise_()
        self._frame()

    def stop(self):
        self._timer.stop()
        self.hide()
        self.deleteLater()

    def eventFilter(self, watched, event):
        if event.type() in (QEvent.Type.Resize, QEvent.Type.Hide):
            self.stop()
        return False

    def _frame(self):
        now = time.perf_counter()
        elapsed = now - self._started
        if elapsed >= self._duration:
            self.stop()
            return
        rate = _refresh_rate(self.screen()) if self.center is not None else 60.0
        if rate != self._rate:
            self._rate = rate
            self._frame_epoch = now
            self._next_frame = 0

        frame_time = self._frame_epoch + self._next_frame / rate
        if now >= frame_time:
            progress = elapsed / self._duration
            self.progress = 1.0 - (1.0 - progress) ** 3
            self.update()
            # 按绝对时间对齐下一帧，错过的帧直接跳过。
            current_frame = math.floor((now - self._frame_epoch) * rate)
            self._next_frame = max(self._next_frame, current_frame) + 1
            frame_time = self._frame_epoch + self._next_frame / rate

        deadline = min(self._started + self._duration, frame_time)
        self._timer.start(max(1, math.ceil((deadline - time.perf_counter()) * 1000)))

    def paintEvent(self, event):
        painter = QPainter(self)
        target = QRectF(self.rect())
        if self.center is None:
            painter.setOpacity(1.0 - self.progress)
            target.translate(-14 * self.progress, 0)
        else:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            radius = self._radius * self.progress
            clip = QPainterPath()
            clip.addRect(target)
            clip.addEllipse(self.center, radius, radius)
            clip.setFillRule(Qt.FillRule.OddEvenFill)
            painter.setClipPath(clip)
        painter.drawPixmap(target, self.snapshot, QRectF(self.snapshot.rect()))


def transition(parent, snapshot, duration, center=None):
    for previous in parent.findChildren(
            SnapshotTransition, options=Qt.FindChildOption.FindDirectChildrenOnly):
        previous.stop()
    if snapshot is not None and not snapshot.isNull() and motion_enabled():
        SnapshotTransition(parent, snapshot, center).start(duration)


class AnimatedStack(QStackedWidget):
    def setCurrentIndex(self, index):
        if not 0 <= index < self.count() or index == self.currentIndex():
            return
        snapshot = self.grab() if self.isVisible() and motion_enabled() else None
        super().setCurrentIndex(index)
        transition(self, snapshot, 215)


class ActivityMeter(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize(88, 8)
        self.setAccessibleName("任务进度")
        self.hide()
        self._value = None
        self._display = 0.0
        self._color = QColor()
        self._animation = QVariantAnimation(self)
        self._animation.valueChanged.connect(self._set_value)
        self._timer = QTimer(self)
        self._timer.setInterval(16)
        self._timer.timeout.connect(self.update)

    def set_activity(self, active, value, color):
        self._color = QColor(color)
        previous = self._value
        self._value = value
        self.setVisible(active)
        if not active:
            self._animation.stop()
            self._timer.stop()
            self._display = 0.0
        elif value is None:
            self._animation.stop()
            if motion_enabled() and self.isVisible() and not self._timer.isActive():
                self._timer.start()
        else:
            self._timer.stop()
            value = max(0.0, min(1.0, value))
            if motion_enabled() and value != previous:
                tween(self._animation, self._display, value, 180)
            elif not motion_enabled():
                self._display = value
        self.update()

    def showEvent(self, event):
        super().showEvent(event)
        if self._value is None and motion_enabled():
            self._timer.start()

    def hideEvent(self, event):
        self._timer.stop()
        super().hideEvent(event)

    def _set_value(self, value):
        self._display = value
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        track = QColor(self._color)
        track.setAlphaF(0.20)
        painter.setBrush(track)
        painter.drawRoundedRect(QRectF(0, 2, self.width(), 4), 2, 2)
        painter.setBrush(self._color)
        if self._value is not None:
            painter.drawRoundedRect(QRectF(0, 2, self.width() * self._display, 4), 2, 2)
        else:
            phase = (time.monotonic() % 1.3) / 1.3 if motion_enabled() else 0.5
            position = (self.width() - 26) * (0.5 - math.cos(phase * math.tau) / 2)
            painter.drawRoundedRect(QRectF(position, 2, 26, 4), 2, 2)
