"""主页背景图：按「铺满不拉伸」的方式绘制，并支持模糊和加暗。

背景图存在「文档」下的 KLBQ赛前分析 文件夹里（background.<扩展名>），换图只需要重新选一次文件。
模糊后的图只按 1920x1080 渲染一次并缓存，窗口缩放时直接铺满，不再重算。
"""
import shutil
from pathlib import Path

from PIL import Image, ImageFilter
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QImage, QPainter, QPixmap

import storage

NAME = "background"
SUFFIXES = (".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif")
REF_SIZE = (1920, 1080)  # 模糊图只按这个尺寸渲染一次，绘制时再铺满窗口
BLUR_DIVISOR = 32.0  # 100% 模糊 = 短边 / 32 像素
FILE_FILTER = "图片 (%s);;所有文件 (*.*)" % " ".join("*" + suffix for suffix in SUFFIXES)

_state = {"key": None, "pixmap": None, "cover_key": None, "cover": None}


def image_path():
    """当前背景图在数据目录里的路径，没有背景图时返回 None。"""
    folder = storage.data_folder()
    for suffix in SUFFIXES:
        candidate = folder / (NAME + suffix)
        if candidate.exists():
            return candidate
    return None


def has_background():
    return image_path() is not None


def clear():
    """删掉当前背景图。"""
    path = image_path()
    if path is not None:
        try:
            path.unlink()
        except OSError:
            return False
    _reset()
    return True


def store(source):
    """把选中的图片复制进数据目录，返回保存后的文件名；失败返回 None。"""
    source = Path(source)
    target = storage.data_folder() / (NAME + source.suffix.lower())
    try:
        if source.resolve() != target.resolve():
            shutil.copyfile(source, target)
    except OSError:
        return None
    _reset()
    return target.name


def snapshot():
    """记下当前背景图，取消设置时据此还原。"""
    path = image_path()
    if path is None:
        return None
    try:
        return path.suffix.lower(), path.read_bytes()
    except OSError:
        return None


def restore(saved):
    """还原成 snapshot() 记下的样子。"""
    clear()
    if saved is None:
        return
    suffix, data = saved
    try:
        (storage.data_folder() / (NAME + suffix)).write_bytes(data)
    except OSError:
        pass
    _reset()


def _reset():
    _state["key"] = None
    _state["pixmap"] = None
    _state["cover_key"] = None
    _state["cover"] = None


def _empty():
    """没有背景图时的空位图。必须在 QApplication 建好之后才能调用。"""
    if _state["pixmap"] is None:
        _state["pixmap"] = QPixmap()
    return _state["pixmap"]


def render(blur):
    """返回模糊后的背景 QPixmap（按 REF_SIZE 铺满裁切）；没有背景图时是空图。"""
    path = image_path()
    if path is None:
        _reset()
        return _empty()
    try:
        key = (str(path), path.stat().st_mtime, int(blur))
    except OSError:
        return _empty()
    if _state["key"] == key:
        return _state["pixmap"]

    ref_w, ref_h = REF_SIZE
    try:
        with Image.open(path) as source:
            image = source.convert("RGB")
    except (OSError, ValueError):
        return _empty()
    scale = max(ref_w / image.width, ref_h / image.height)
    image = image.resize((max(1, round(image.width * scale)),
                          max(1, round(image.height * scale))), Image.LANCZOS)
    left = (image.width - ref_w) // 2
    top = (image.height - ref_h) // 2
    image = image.crop((left, top, left + ref_w, top + ref_h))

    sigma = max(0.0, min(100, int(blur))) / 100.0 * min(ref_w, ref_h) / BLUR_DIVISOR
    if sigma >= 0.5:
        # 先缩小再模糊，模糊半径也跟着缩小，速度快一个量级且看不出差别
        factor = int(min(8, max(1, sigma / 2)))
        if factor > 1:
            small = image.resize((ref_w // factor, ref_h // factor), Image.BILINEAR)
            small = small.filter(ImageFilter.GaussianBlur(sigma / factor))
            image = small.resize((ref_w, ref_h), Image.BICUBIC)
        else:
            image = image.filter(ImageFilter.GaussianBlur(sigma))

    data = image.tobytes("raw", "RGB")
    pixmap = QPixmap.fromImage(
        QImage(data, ref_w, ref_h, ref_w * 3, QImage.Format.Format_RGB888).copy())
    _state["key"] = key
    _state["pixmap"] = pixmap
    _state["cover_key"] = None
    _state["cover"] = None
    return pixmap


def paint(widget, blur, dim):
    """在 widget 上铺满绘制背景图（等比放大盖住窗口，多余部分居中裁掉），再叠一层加暗。"""
    pixmap = render(blur)
    if pixmap.isNull():
        return
    size = widget.size()
    key = (_state["key"], size.width(), size.height())
    cover = _state["cover"]
    if _state["cover_key"] != key:
        cover = pixmap.scaled(size, Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                              Qt.TransformationMode.SmoothTransformation)
        _state["cover_key"] = key
        _state["cover"] = cover
    painter = QPainter(widget)
    painter.drawPixmap((size.width() - cover.width()) // 2,
                       (size.height() - cover.height()) // 2, cover)
    if dim > 0:
        painter.fillRect(widget.rect(), QColor(0, 0, 0, round(min(100, max(0, dim)) * 2.55)))
    painter.end()


def preview(width, height, blur, dim):
    """设置页里的预览小图：铺满裁切后的效果。"""
    pixmap = render(blur)
    if pixmap.isNull():
        return QPixmap()
    scaled = pixmap.scaled(width, height, Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                           Qt.TransformationMode.SmoothTransformation)
    scaled = scaled.copy((scaled.width() - width) // 2, (scaled.height() - height) // 2,
                         width, height)
    painter = QPainter(scaled)
    if dim > 0:
        painter.fillRect(scaled.rect(), QColor(0, 0, 0, round(min(100, max(0, dim)) * 2.55)))
    painter.end()
    return scaled
