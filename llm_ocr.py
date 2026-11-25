"""可选的 LLM 截图识别：调用 OpenAI 兼容的 /chat/completions 接口读取玩家名。"""
import base64
import json
import os
import re
import urllib.error
import urllib.request
from io import BytesIO

from PIL import Image

from recognizer import clean_name

BASE_URL = os.environ.get("DAKANU_LLM_BASE_URL", "http://127.0.0.1:3425/v1")
MODEL = os.environ.get("DAKANU_LLM_MODEL", "auto/glm-5.3-flash")
TIMEOUT = 120

PROMPT = ("这是一张《卡拉彼丘》对战结算截图。请从上到下依次读出双方 10 名玩家的游戏名"
          "（不要左侧序号），每行一个名字，共 10 行；不要输出解释、编号或标点。"
          "无法辨认的行输出空行。")

NUMBER_PREFIX = re.compile(r"^\s*(?:\d{1,2}\s*[.、:：)）]|[-*•])\s*")


def _image_data_url(source):
    image = source if isinstance(source, Image.Image) else Image.open(source)
    image = image.convert("RGB")
    buffer = BytesIO()
    image.save(buffer, format="JPEG", quality=90)
    return "data:image/jpeg;base64," + base64.b64encode(buffer.getvalue()).decode("ascii")


def parse_names(text):
    """把模型回答整理成名字列表；空行保留为占位，保证与表格行号对齐。"""
    text = text.strip()
    lines = [line for line in text.splitlines() if not line.strip().startswith("```")]
    joined = "\n".join(lines).strip()
    try:
        data = json.loads(joined)
    except ValueError:
        data = None
    if isinstance(data, list):
        raw = data
    elif isinstance(data, dict) and isinstance(data.get("names"), list):
        raw = data["names"]
    else:
        raw = lines
    names = []
    for item in raw:
        line = NUMBER_PREFIX.sub("", str(item).strip().strip('"\'`“”')).strip()
        line = clean_name(line)
        if line in ("", "玩家名", "游戏名"):
            names.append("")
        else:
            names.append(line)
    while names and not names[-1]:
        names.pop()
    return names[:10]


def recognize(source):
    payload = {
        "model": MODEL,
        "temperature": 0,
        "max_tokens": 800,
        "messages": [{"role": "user", "content": [
            {"type": "text", "text": PROMPT},
            {"type": "image_url", "image_url": {"url": _image_data_url(source)}},
        ]}],
    }
    request = urllib.request.Request(
        BASE_URL.rstrip("/") + "/chat/completions",
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
            body = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as error:
        detail = error.read().decode("utf-8", "replace")[:300]
        raise RuntimeError(f"LLM 接口返回 {error.code}：{detail}") from error
    except urllib.error.URLError as error:
        raise RuntimeError(f"无法连接 LLM 接口 {BASE_URL}：{error.reason}") from error
    except ValueError as error:
        raise RuntimeError(f"LLM 返回内容不是 JSON：{error}") from error
    try:
        message = body["choices"][0]["message"]
    except (KeyError, IndexError, TypeError) as error:
        raise RuntimeError("LLM 返回格式异常") from error
    content = message.get("content", "")
    if isinstance(content, list):
        content = "".join(part.get("text", "") for part in content if isinstance(part, dict))
    names = parse_names(str(content))
    if not any(names):
        raise RuntimeError("LLM 没有从截图里读到玩家名")
    return names
