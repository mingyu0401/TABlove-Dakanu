"""用户设置（LLM 接口与窗口行为）的持久化。"""
import json
import os
from pathlib import Path

APP_DIR = Path(os.environ.get("APPDATA") or Path.home()) / "DakanuQuery"
PATH = APP_DIR / "settings.json"

DEFAULT_BASE_URL = "http://127.0.0.1:3425/v1"
DEFAULT_MODEL = "auto/glm-5.3-flash"


def defaults():
    return {
        "base_url": os.environ.get("DAKANU_LLM_BASE_URL", DEFAULT_BASE_URL),
        "api_key": os.environ.get("DAKANU_LLM_API_KEY", ""),
        "model": os.environ.get("DAKANU_LLM_MODEL", DEFAULT_MODEL),
        "minimize_to_tray": False,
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
    return data


def save(config):
    data = {
        "base_url": str(config.get("base_url", "")).strip(),
        "api_key": str(config.get("api_key", "")).strip(),
        "model": str(config.get("model", "")).strip(),
        "minimize_to_tray": bool(config.get("minimize_to_tray", False)),
    }
    APP_DIR.mkdir(parents=True, exist_ok=True)
    PATH.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    return data
