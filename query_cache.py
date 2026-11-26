"""按游戏名缓存查询结果，默认 12 小时内直接复用。"""
import json
from datetime import datetime, timedelta

import storage

CACHE_HOURS = 12
MAX_ITEMS = 500
CACHE_VERSION = 3  # 3 起不缓存网站资料不完整的查询结果
FILE_NAME = "cache.json"


def _now():
    return datetime.now()


def _file():
    return storage.data_folder() / FILE_NAME


def _load():
    try:
        data = json.loads(_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def get(name, uid=None):
    name = (name or "").strip()
    if not name:
        return None
    entry = _load().get(name)
    if not isinstance(entry, dict) or entry.get("version") != CACHE_VERSION:
        return None
    try:
        saved = datetime.fromisoformat(entry.get("time") or "")
    except (TypeError, ValueError):
        return None
    if _now() - saved > timedelta(hours=CACHE_HOURS):
        return None
    row = entry.get("row")
    if not isinstance(row, dict) or row.get("error"):
        return None
    if uid and str(row.get("uid") or "") != str(uid):
        return None
    return row


def put(name, row):
    name = (name or "").strip()
    if not name or not isinstance(row, dict) or row.get("error"):
        return
    data = _load()
    data[name] = {"version": CACHE_VERSION,
                  "time": _now().isoformat(timespec="seconds"), "row": row}
    _prune(data)
    try:
        _file().write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    except OSError:
        pass


def _prune(data):
    limit = _now() - timedelta(hours=CACHE_HOURS)
    stale = []
    for key, entry in data.items():
        if entry.get("version") != CACHE_VERSION:
            stale.append(key)
            continue
        try:
            saved = datetime.fromisoformat(entry.get("time") or "")
        except (AttributeError, TypeError, ValueError):
            stale.append(key)
            continue
        if saved < limit:
            stale.append(key)
    for key in stale:
        data.pop(key, None)
    if len(data) > MAX_ITEMS:
        newest = sorted(data.items(), key=lambda item: item[1].get("time", ""),
                        reverse=True)[:MAX_ITEMS]
        data.clear()
        data.update(newest)
