"""用户设置（LLM 接口与窗口行为）的持久化。"""
import json
import os
from pathlib import Path

import sounds

APP_DIR = Path(os.environ.get("APPDATA") or Path.home()) / "DakanuQuery"
PATH = APP_DIR / "settings.json"

DEFAULT_BASE_URL = "http://127.0.0.1:3425/v1"
DEFAULT_MODEL = "auto/glm-5.3-flash"
DEFAULT_THEME_MODE = "system"
DEFAULT_ACCENT = "cyan"


def _clean_ocr_fixes(value):
    """OCR 近似修正规则：只接受单字符到单字符的映射。"""
    if not isinstance(value, dict):
        return {}
    fixes = {}
    for source, target in value.items():
        if isinstance(source, str) and isinstance(target, str):
            if len(source) == 1 and len(target) == 1:
                fixes[source] = target
    return fixes


def _clean_layout(value):
    """界面布局：窗口几何和两条分隔条的位置，只接受整数列表。"""
    if not isinstance(value, dict):
        return {}
    layout = {}
    geometry = value.get("window")
    if isinstance(geometry, list) and len(geometry) == 4:
        if all(isinstance(item, int) for item in geometry):
            layout["window"] = geometry
    if isinstance(value.get("maximized"), bool):
        layout["maximized"] = value["maximized"]
    for key in ("body", "main"):
        sizes = value.get(key)
        if isinstance(sizes, list) and len(sizes) == 2:
            if all(isinstance(item, int) and item >= 0 for item in sizes):
                layout[key] = sizes
    return layout


def defaults():
    return {
        "base_url": os.environ.get("DAKANU_LLM_BASE_URL", DEFAULT_BASE_URL),
        "api_key": os.environ.get("DAKANU_LLM_API_KEY", ""),
        "model": os.environ.get("DAKANU_LLM_MODEL", DEFAULT_MODEL),
        "minimize_to_tray": False,
        "success_sound": sounds.DEFAULT,
        "theme_mode": DEFAULT_THEME_MODE,
        "accent": DEFAULT_ACCENT,
        "ocr_fixes": {},
        "layout": {},
    }


def load():
    data = defaults()
    try:
        stored = json.loads(PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return data
    if not isinstance(stored, dict):
        return data
    for key in ("base_url", "api_key", "model"):
        value = stored.get(key)
        if isinstance(value, str):
            data[key] = value.strip()
    if isinstance(stored.get("minimize_to_tray"), bool):
        data["minimize_to_tray"] = stored["minimize_to_tray"]
    if isinstance(stored.get("success_sound"), str):
        data["success_sound"] = sounds.normalize(stored["success_sound"])
    if stored.get("theme_mode") in ("system", "light", "dark"):
        data["theme_mode"] = stored["theme_mode"]
    if isinstance(stored.get("accent"), str) and stored["accent"]:
        data["accent"] = stored["accent"]
    data["ocr_fixes"] = _clean_ocr_fixes(stored.get("ocr_fixes"))
    data["layout"] = _clean_layout(stored.get("layout"))
    return data


def save(config):
    layout = config.get("layout")
    if not isinstance(layout, dict):
        # 设置页保存时不带 layout，保留上次退出时记下的界面布局
        layout = load().get("layout") or {}
    data = {
        "base_url": str(config.get("base_url", "")).strip(),
        "api_key": str(config.get("api_key", "")).strip(),
        "model": str(config.get("model", "")).strip(),
        "minimize_to_tray": bool(config.get("minimize_to_tray", False)),
        "success_sound": sounds.normalize(str(config.get("success_sound", sounds.DEFAULT))),
        "theme_mode": str(config.get("theme_mode", DEFAULT_THEME_MODE)),
        "accent": str(config.get("accent", DEFAULT_ACCENT)),
        "ocr_fixes": _clean_ocr_fixes(config.get("ocr_fixes")),
        "layout": _clean_layout(layout),
    }
    APP_DIR.mkdir(parents=True, exist_ok=True)
    PATH.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    return data
