"""用户设置（LLM 接口与窗口行为）的持久化。"""
import json
import os
import threading
import time
from pathlib import Path

import sounds

APP_DIR = Path(os.environ.get("APPDATA") or Path.home()) / "DakanuQuery"
PATH = APP_DIR / "settings.json"

DEFAULT_BASE_URL = "http://127.0.0.1:3425/v1"
DEFAULT_MODEL = "auto/glm-5.3-flash"
DEFAULT_THEME_MODE = "system"
DEFAULT_ACCENT = "cyan"
DEFAULT_BACKGROUND_BLUR = 20  # 主页背景模糊度，百分比
DEFAULT_BACKGROUND_DIM = 20  # 主页背景加暗程度，百分比
REASONING_LEVELS = ("default", "low", "medium", "high")
REASONING_LABELS = {"default": "默认（不额外设置）", "low": "低", "medium": "中", "high": "高"}
USAGE_LOCK = threading.Lock()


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


def _clean_usage(value):
    """LLM 用量：只保留当天的调用次数和 token 数。"""
    if not isinstance(value, dict):
        return {}
    usage = {}
    if isinstance(value.get("day"), str) and len(value["day"]) == 10:
        usage["day"] = value["day"]
    for key in ("calls", "prompt", "completion"):
        item = value.get(key)
        if isinstance(item, int) and item >= 0:
            usage[key] = item
    return usage


def _clean_layout(value):
    """界面布局：窗口几何、分隔条位置、列宽和主页勾选状态。"""
    if not isinstance(value, dict):
        return {}
    layout = {}
    geometry = value.get("window")
    if isinstance(geometry, list) and len(geometry) == 4:
        if all(isinstance(item, int) for item in geometry):
            layout["window"] = geometry
    if isinstance(value.get("maximized"), bool):
        layout["maximized"] = value["maximized"]
    for key in ("body", "main", "analysis"):
        sizes = value.get(key)
        if isinstance(sizes, list) and len(sizes) == 2:
            if all(isinstance(item, int) and item >= 0 for item in sizes):
                layout[key] = sizes
    columns = value.get("columns")
    if isinstance(columns, list) and columns:
        if all(isinstance(item, int) and item > 0 for item in columns):
            layout["columns"] = columns
    checks = value.get("checks")
    if isinstance(checks, dict):
        clean = {key: item for key, item in checks.items()
                 if isinstance(key, str) and isinstance(item, bool)}
        if clean:
            layout["checks"] = clean
    return layout


def defaults():
    return {
        "base_url": os.environ.get("DAKANU_LLM_BASE_URL", DEFAULT_BASE_URL),
        "api_key": os.environ.get("DAKANU_LLM_API_KEY", ""),
        "model": os.environ.get("DAKANU_LLM_MODEL", DEFAULT_MODEL),
        "reasoning": "default",
        "minimize_to_tray": False,
        "success_sound": sounds.DEFAULT,
        "theme_mode": DEFAULT_THEME_MODE,
        "accent": DEFAULT_ACCENT,
        "background_blur": DEFAULT_BACKGROUND_BLUR,
        "background_dim": DEFAULT_BACKGROUND_DIM,
        "ocr_fixes": {},
        "layout": {},
        "llm_usage": {},
    }


def _percent(value, default):
    """0-100 的整数百分比，其它取值退回默认值。"""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return default
    return max(0, min(100, int(value)))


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
    if stored.get("reasoning") in REASONING_LEVELS:
        data["reasoning"] = stored["reasoning"]
    if isinstance(stored.get("minimize_to_tray"), bool):
        data["minimize_to_tray"] = stored["minimize_to_tray"]
    if isinstance(stored.get("success_sound"), str):
        data["success_sound"] = sounds.normalize(stored["success_sound"])
    if stored.get("theme_mode") in ("system", "light", "dark"):
        data["theme_mode"] = stored["theme_mode"]
    if isinstance(stored.get("accent"), str) and stored["accent"]:
        data["accent"] = stored["accent"]
    data["background_blur"] = _percent(
        stored.get("background_blur"), DEFAULT_BACKGROUND_BLUR)
    data["background_dim"] = _percent(
        stored.get("background_dim"), DEFAULT_BACKGROUND_DIM)
    data["ocr_fixes"] = _clean_ocr_fixes(stored.get("ocr_fixes"))
    data["layout"] = _clean_layout(stored.get("layout"))
    data["llm_usage"] = _clean_usage(stored.get("llm_usage"))
    return data


def save(config):
    layout = config.get("layout")
    if not isinstance(layout, dict):
        # 设置页保存时不带 layout，保留上次退出时记下的界面布局
        layout = load().get("layout") or {}
    usage = config.get("llm_usage")
    if not isinstance(usage, dict):
        usage = load().get("llm_usage") or {}
    reasoning = config.get("reasoning")
    if reasoning not in REASONING_LEVELS:
        reasoning = load().get("reasoning", "default")
    data = {
        "base_url": str(config.get("base_url", "")).strip(),
        "api_key": str(config.get("api_key", "")).strip(),
        "model": str(config.get("model", "")).strip(),
        "reasoning": reasoning,
        "minimize_to_tray": bool(config.get("minimize_to_tray", False)),
        "success_sound": sounds.normalize(str(config.get("success_sound", sounds.DEFAULT))),
        "theme_mode": str(config.get("theme_mode", DEFAULT_THEME_MODE)),
        "accent": str(config.get("accent", DEFAULT_ACCENT)),
        "background_blur": _percent(config.get("background_blur"), DEFAULT_BACKGROUND_BLUR),
        "background_dim": _percent(config.get("background_dim"), DEFAULT_BACKGROUND_DIM),
        "ocr_fixes": _clean_ocr_fixes(config.get("ocr_fixes")),
        "layout": _clean_layout(layout),
        "llm_usage": _clean_usage(usage),
    }
    APP_DIR.mkdir(parents=True, exist_ok=True)
    PATH.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    return data


def today():
    return time.strftime("%Y-%m-%d")


def record_usage(prompt_tokens, completion_tokens):
    """把一次 LLM 调用的 token 数累加到当天用量里（在后台线程调用）。"""
    with USAGE_LOCK:
        config = load()
        usage = config.get("llm_usage") or {}
        if usage.get("day") != today():
            usage = {"day": today(), "calls": 0, "prompt": 0, "completion": 0}
        usage["calls"] = usage.get("calls", 0) + 1
        usage["prompt"] = usage.get("prompt", 0) + max(0, int(prompt_tokens or 0))
        usage["completion"] = usage.get("completion", 0) + max(0, int(completion_tokens or 0))
        config["llm_usage"] = usage
        try:
            save(config)
        except OSError:
            return usage
    return usage


def _compact(value):
    if value >= 10000:
        return f"{value / 1000:.0f}k"
    if value >= 1000:
        return f"{value / 1000:.1f}k"
    return str(value)


def usage_text(usage=None):
    """设置页显示的一行用量说明。"""
    usage = load().get("llm_usage") if usage is None else usage
    if not usage or usage.get("day") != today() or not usage.get("calls"):
        return "今天还没调用过 LLM 接口"
    return (f"今天 {usage['calls']} 次调用 · 输入 {_compact(usage.get('prompt', 0))}"
            f" / 输出 {_compact(usage.get('completion', 0))} tokens")
