"""主页背景的预览、保存和等比裁切。"""
import io
import os
import tempfile
from pathlib import Path

from PIL import Image, ImageFilter, ImageOps
from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QImage, QPainter, QPixmap

import storage

SUFFIXES = (".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif")
FILE_FILTER = "图片 (%s);;所有文件 (*.*)" % " ".join("*" + suffix for suffix in SUFFIXES)
MAX_IMAGE_SIZE = (2560, 2560)
_UNCHANGED = object()
_pending = _UNCHANGED
_source_key = None
_source = None
_rendered = {}


def _path():
    folder = storage.data_folder()
    current = folder / "background.image"
    if current.is_file():
        return current
    return next((folder / f"background{suffix}" for suffix in SUFFIXES
                 if (folder / f"background{suffix}").is_file()), None)


def _read(data):
    with Image.open(io.BytesIO(data)) as image:
        image.draft("RGB", MAX_IMAGE_SIZE)
        transformed = ImageOps.exif_transpose(image)
        transformed.thumbnail(MAX_IMAGE_SIZE, Image.Resampling.LANCZOS)
        return transformed.convert("RGB")


def _current():
    global _source_key, _source
    if _pending is not _UNCHANGED:
        return _pending[1] if _pending else None
    path = _path()
    try:
        info = path.stat() if path is not None else None
        key = (path, info.st_mtime_ns, info.st_size) if info else None
        if key != _source_key:
            _source_key = key
            _source = None
            _rendered.clear()
            if info and info.st_size:
                _source = _read(path.read_bytes())
    except (OSError, ValueError, Image.DecompressionBombError):
        _source = None
    return _source


def has_background():
    return _current() is not None


def stage(source):
    """只在内存中加载背景，设置保存时才提交到数据目录。"""
    global _pending
    try:
        data = Path(source).read_bytes()
        decoded = _read(data)
    except (OSError, ValueError, Image.DecompressionBombError):
        return False
    _pending = data, decoded
    _rendered.clear()
    return True


def stage_clear():
    global _pending
    _pending = None
    _rendered.clear()


def discard():
    global _pending
    if _pending is not _UNCHANGED:
        _pending = _UNCHANGED
        _rendered.clear()


def commit():
    if _pending is _UNCHANGED:
        return
    target = storage.data_folder() / "background.image"
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(dir=target.parent, delete=False) as output:
            temporary = Path(output.name)
            # 空文件表示已移除背景，避免下次迁移时读回旧版的同名图片。
            output.write(_pending[0] if _pending else b"")
        os.replace(temporary, target)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
    discard()


def render(blur):
    source = _current()
    if source is None:
        return QPixmap()
    blur = max(0, min(100, int(blur)))
    if blur not in _rendered:
        sigma = blur / 100 * min(source.size) / 32
        factor = min(8, max(1, int(sigma / 2)))
        image = source
        if factor > 1:
            image = image.resize(tuple(max(1, side // factor) for side in source.size),
                                 Image.Resampling.BILINEAR)
        if sigma >= 0.5:
            image = image.filter(ImageFilter.GaussianBlur(sigma / factor))
        width, height = image.size
        data = image.tobytes()
        pixmap = QPixmap.fromImage(QImage(data, width, height, width * 3,
                                           QImage.Format.Format_RGB888).copy())
        if len(_rendered) >= 4:
            _rendered.pop(next(iter(_rendered)))
        _rendered[blur] = pixmap
    return _rendered[blur]


def _draw(painter, target, pixmap, dim):
    if pixmap.isNull() or target.isEmpty():
        return
    scale = max(target.width() / pixmap.width(), target.height() / pixmap.height())
    width, height = target.width() / scale, target.height() / scale
    source = QRectF((pixmap.width() - width) / 2, (pixmap.height() - height) / 2,
                    width, height)
    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
    painter.drawPixmap(target, pixmap, source)
    if dim > 0:
        painter.fillRect(target, QColor(0, 0, 0, round(min(100, dim) * 255 / 100)))


def paint(widget, blur, dim):
    painter = QPainter(widget)
    _draw(painter, QRectF(widget.rect()), render(blur), dim)
    painter.end()


def preview(width, height, blur, dim, scale=1.0):
    pixmap = render(blur)
    if pixmap.isNull() or min(width, height) <= 0:
        return QPixmap()
    output = QPixmap(round(width * scale), round(height * scale))
    output.setDevicePixelRatio(scale)
    output.fill(Qt.GlobalColor.transparent)
    painter = QPainter(output)
    _draw(painter, QRectF(0, 0, width, height), pixmap, dim)
    painter.end()
    return output
