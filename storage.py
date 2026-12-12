"""本地数据目录：放在「文档」下的 KLBQ赛前分析 文件夹，打包产物不带个人数据。

优先使用 Windows 的「文档」已知文件夹（用户可能把文档目录重定向到 OneDrive），
拿不到时退回 ~/Documents。旧版本留在程序目录和 %APPDATA% 的数据会在首次运行时搬过来。
"""
import os
import shutil
import sys
from pathlib import Path

FOLDER_NAME = "KLBQ赛前分析"
DATA_FILES = ("history.json", "cache.json", "settings.json")
BACKGROUND_PREFIX = "background."


def _documents():
    """Windows「文档」目录，跟随用户的桌面/OneDrive 重定向。"""
    try:
        import ctypes
        from ctypes import wintypes

        class GUID(ctypes.Structure):
            _fields_ = [("data", ctypes.c_ubyte * 16)]

        # FOLDERID_Documents = {FDD39AD0-238F-46AF-ADB4-6C85480369C7}
        guid = GUID()
        ctypes.memmove(ctypes.byref(guid), bytes.fromhex(
            "d09ad3fd8f23af46adb46c85480369c7"), 16)
        path_ptr = ctypes.c_wchar_p()
        shell32 = ctypes.windll.shell32
        ole32 = ctypes.windll.ole32
        result = shell32.SHGetKnownFolderPath(
            ctypes.byref(guid), 0, None, ctypes.byref(path_ptr))
        if result == 0 and path_ptr.value:
            folder = Path(path_ptr.value)
            ole32.CoTaskMemFree(path_ptr)
            if folder.is_dir():
                return folder
    except (AttributeError, OSError, ValueError):
        pass
    return Path.home() / "Documents"


def data_folder():
    folder = _documents() / FOLDER_NAME
    try:
        folder.mkdir(parents=True, exist_ok=True)
        return folder
    except OSError:
        fallback = Path(os.environ.get("APPDATA") or Path.home()) / "DakanuQuery"
        fallback.mkdir(parents=True, exist_ok=True)
        return fallback


def _program_dir():
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


def legacy_folders():
    """旧版本可能存放数据的目录：程序目录的 DakanuQuery_data 和 %APPDATA%\\DakanuQuery。"""
    return [
        _program_dir() / "DakanuQuery_data",
        Path(os.environ.get("APPDATA") or Path.home()) / "DakanuQuery",
    ]


def migrate():
    """把旧目录里的历史、缓存、设置和背景图搬到新目录（只在目标缺失时复制）。"""
    target = data_folder()
    for source in legacy_folders():
        try:
            if source.resolve() == target.resolve() or not source.is_dir():
                continue
        except OSError:
            continue
        names = list(DATA_FILES)
        try:
            names += [p.name for p in source.glob(BACKGROUND_PREFIX + "*")]
        except OSError:
            pass
        for name in names:
            src = source / name
            dst = target / name
            if not src.is_file() or dst.exists():
                continue
            try:
                shutil.copy2(src, dst)
            except OSError:
                pass
