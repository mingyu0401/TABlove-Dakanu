"""本地数据目录：优先放在程序所在目录，不可写时回退到 %APPDATA%。"""
import os
import sys
from pathlib import Path

FOLDER_NAME = "DakanuQuery_data"


def data_folder():
    base = Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) \
        else Path(__file__).resolve().parent
    folder = base / FOLDER_NAME
    try:
        folder.mkdir(parents=True, exist_ok=True)
        return folder
    except OSError:
        fallback = Path(os.environ.get("APPDATA") or Path.home()) / "DakanuQuery"
        fallback.mkdir(parents=True, exist_ok=True)
        return fallback
