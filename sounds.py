"""查询完成提示音：使用 Windows 自带的 Media 音频。"""
import os
from pathlib import Path

DEFAULT = "notify"

# (设置值, 界面名称, Windows\Media 下的文件名)
OPTIONS = (
    ("notify", "系统通知（推荐）", "Windows Notify System Generic.wav"),
    ("ding", "提示音", "notify.wav"),
    ("chime", "完成", "chimes.wav"),
    ("tada", "欢快", "tada.wav"),
    ("message", "消息", "Windows Notify Messaging.wav"),
    ("off", "不播放", None),
)
_KEYS = {key for key, _label, _file in OPTIONS}


def media_path(key):
    for option, _label, filename in OPTIONS:
        if option == key and filename:
            root = os.environ.get("WINDIR") or os.environ.get("SystemRoot") or r"C:\Windows"
            return Path(root) / "Media" / filename
    return None


def options():
    """返回当前系统上可用的提示音，供设置页选择。"""
    available = []
    for key, label, filename in OPTIONS:
        if key == "off" or (filename and media_path(key).exists()):
            available.append((key, label))
    return available


def normalize(key):
    return key if key in _KEYS else DEFAULT


def play(key):
    """异步播放，不阻塞界面；设置无效或文件缺失时退回系统提示音。"""
    key = normalize(key)
    if key == "off":
        return False
    try:
        import winsound
    except ImportError:
        return False
    path = media_path(key)
    try:
        if path is not None and path.exists():
            winsound.PlaySound(
                str(path), winsound.SND_FILENAME | winsound.SND_ASYNC | winsound.SND_NODEFAULT)
        else:
            winsound.MessageBeep(winsound.MB_ICONASTERISK)
    except (OSError, RuntimeError):
        return False
    return True
