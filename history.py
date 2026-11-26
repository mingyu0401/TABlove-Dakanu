"""查询历史，保存在程序目录的 DakanuQuery_data\\history.json。"""
import json
import os
import shutil
from datetime import datetime
from pathlib import Path

import storage

MAX_ITEMS = 200
LEGACY = Path(os.environ.get("APPDATA") or Path.home()) / "DakanuQuery" / "history.json"


def _file():
    path = storage.data_folder() / "history.json"
    if not path.exists():
        _migrate_legacy(path)
    return path


def _migrate_legacy(target):
    """首次使用新目录时，把原来 %APPDATA% 里的历史搬过来。"""
    try:
        if not LEGACY.exists() or LEGACY.resolve() == target.resolve():
            return
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(LEGACY, target)
    except OSError:
        try:
            target.unlink()
        except OSError:
            pass
        return
    try:
        LEGACY.unlink()
    except OSError:
        pass


def load():
    path = _file()
    if not path.exists():
        return []
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []


def save(entries):
    _file().write_text(json.dumps(entries[:MAX_ITEMS], ensure_ascii=False, indent=2), encoding="utf-8")


def save_run(rows, time_text=None, replace=False):
    """保存一次查询。replace=True 时若最近一条是同一时间则覆盖（用于重试/补查后更新）。"""
    entries = load()
    if replace and entries and entries[0].get("time") == time_text:
        entries[0]["rows"] = rows
    elif replace and time_text:
        # 时间被后续批次改写过（如中途新建查询），找不到同时间条目就当新的一条存
        entries.insert(0, {"time": time_text, "rows": rows})
    else:
        entries.insert(0, {"time": time_text or datetime.now().strftime("%Y-%m-%d %H:%M"), "rows": rows})
    save(entries)
    return entries
