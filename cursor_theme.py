"""随程序分发的自定义鼠标指针。"""
import struct
import sys
from functools import lru_cache
from pathlib import Path

from PySide6.QtCore import QEvent, QObject, Qt
from PySide6.QtGui import QCursor, QPixmap
from PySide6.QtWidgets import (
    QAbstractScrollArea, QCheckBox, QLineEdit, QPlainTextEdit, QPushButton,
    QWidget,
)


def _resource(*parts):
    base = getattr(sys, "_MEIPASS", None)
    root = Path(base) if base else Path(__file__).resolve().parent
    return root.joinpath(*parts)


@lru_cache(maxsize=None)
def _load(name, fallback):
    path = _resource("cursors", name)
    try:
        hot_x, hot_y = struct.unpack_from("<HH", path.read_bytes(), 10)
        pixmap = QPixmap(str(path))
        if pixmap.isNull():
            raise ValueError("无法读取指针图片")
        return QCursor(pixmap, hot_x, hot_y)
    except (OSError, ValueError, struct.error):
        return QCursor(fallback)


def arrow():
    return _load("arrow.cur", Qt.CursorShape.ArrowCursor)


def beam():
    return _load("beam.cur", Qt.CursorShape.IBeamCursor)


def hand():
    return _load("hand.cur", Qt.CursorShape.PointingHandCursor)


class CursorTheme(QObject):
    """窗口显示时，把自定义指针应用到窗口和它的子控件。"""

    def __init__(self, app):
        super().__init__(app)
        self._arrow = arrow()
        self._beam = beam()
        self._hand = hand()
        app.installEventFilter(self)

    def eventFilter(self, obj, event):
        if event.type() == QEvent.Type.Show and isinstance(obj, QWidget) and obj.isWindow():
            self.apply(obj)
        return False

    def apply(self, widget):
        widget.setCursor(self._arrow)
        for area in widget.findChildren(QAbstractScrollArea):
            area.setCursor(self._arrow)
            area.viewport().setCursor(self._arrow)
        for edit in widget.findChildren(QLineEdit):
            edit.setCursor(self._beam)
        for edit in widget.findChildren(QPlainTextEdit):
            edit.setCursor(self._beam)
            edit.viewport().setCursor(self._beam)
        for button in widget.findChildren(QPushButton):
            button.setCursor(self._hand)
        for box in widget.findChildren(QCheckBox):
            box.setCursor(self._hand)
