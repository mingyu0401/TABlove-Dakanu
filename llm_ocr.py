"""可选的 LLM 截图识别：调用 OpenAI 兼容接口读取玩家名。"""
import base64
import json
import re
import time
import urllib.error
import urllib.request
from io import BytesIO

from PIL import Image, ImageDraw

import settings
from recognizer import clean_name

TIMEOUT = 120
TEST_TIMEOUT = 30
# 开启思考强度后思考 token 也算进 completion_tokens，预算给小了输出会被吃光
MAX_TOKENS = 256 * 1024

PROMPT = ("这是一张《卡拉彼丘》对战结算截图。请从上到下依次读出双方 10 名玩家的游戏名"
          "（不要左侧序号），每行一个名字，共 10 行；不要输出解释、编号或标点。"
          "无法辨认的行输出空行。")
TEST_PROMPT = "这是一张测试图片。请只回复 OK，不要输出其他内容。"

NUMBER_PREFIX = re.compile(r"^\s*(?:\d{1,2}\s*[.、:：)）]|[-*•])\s*")


def _config(config=None):
    data = settings.load() if config is None else None
    if data is None:
        data = settings.defaults()
        for key in ("base_url", "api_key", "model", "reasoning"):
            if config.get(key) is not None:
                data[key] = str(config[key]).strip()
    return data


def _apply_reasoning(payload, cfg):
    """按设置发送思考强度；“默认”时不带该字段，保持原有行为。"""
    level = cfg.get("reasoning")
    if level in ("low", "medium", "high"):
        payload["reasoning_effort"] = level


def _record_usage(body):
    usage = body.get("usage") if isinstance(body, dict) else None
    if not isinstance(usage, dict):
        return
    details = usage.get("completion_tokens_details")
    thinking = 0
    if isinstance(details, dict):
        thinking = int(details.get("reasoning_tokens") or 0)
    settings.record_usage(usage.get("prompt_tokens"),
                          (usage.get("completion_tokens") or 0) + thinking)


def _endpoint(base_url, path):
    return base_url.rstrip("/") + path


def _headers(api_key):
    headers = {"Content-Type": "application/json"}
    if api_key:
        headers["Authorization"] = "Bearer " + api_key
    return headers


def _request_json(url, api_key, payload=None, timeout=TIMEOUT, method="POST"):
    data = None
    if payload is not None:
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    request = urllib.request.Request(
        url, data=data, headers=_headers(api_key), method=method)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            raw = response.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as error:
        detail = error.read().decode("utf-8", "replace")[:300]
        raise RuntimeError(f"接口返回 {error.code}：{detail}") from error
    except urllib.error.URLError as error:
        raise RuntimeError(f"无法连接接口：{error.reason}") from error
    except OSError as error:
        raise RuntimeError(f"无法连接接口：{error}") from error
    try:
        return json.loads(raw)
    except ValueError as error:
        raise RuntimeError(f"接口返回的不是 JSON：{raw[:160]}") from error


def _message_text(body):
    try:
        message = body["choices"][0]["message"]
    except (KeyError, IndexError, TypeError) as error:
        raise RuntimeError("接口返回格式异常，缺少 choices[0].message") from error
    content = message.get("content")
    if content is None:
        # 模型被思考 token 吃光预算时 content 会是 null，不能变成字符串 "None"
        return ""
    if isinstance(content, list):
        content = "".join(part.get("text", "") for part in content
                          if isinstance(part, dict) and part.get("text"))
    return str(content)


def _image_data_url(source):
    image = source if isinstance(source, Image.Image) else Image.open(source)
    image = image.convert("RGB")
    buffer = BytesIO()
    image.save(buffer, format="JPEG", quality=90)
    return "data:image/jpeg;base64," + base64.b64encode(buffer.getvalue()).decode("ascii")


def _test_image_data_url():
    image = Image.new("RGB", (48, 48), (255, 255, 255))
    ImageDraw.Draw(image).rectangle((14, 14, 33, 33), fill=(20, 20, 20))
    buffer = BytesIO()
    image.save(buffer, format="PNG")
    return "data:image/png;base64," + base64.b64encode(buffer.getvalue()).decode("ascii")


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


def list_models(config=None):
    cfg = _config(config)
    body = _request_json(
        _endpoint(cfg["base_url"], "/models"), cfg["api_key"], timeout=20, method="GET")
    data = body.get("data") if isinstance(body, dict) else body
    if not isinstance(data, list):
        raise RuntimeError("接口没有返回模型列表")
    models = []
    for item in data:
        if isinstance(item, dict):
            model_id = item.get("id") or item.get("name")
        else:
            model_id = item
        if model_id:
            models.append(str(model_id))
    return sorted(set(models))


def test_connection(config=None):
    """发一张小图测试接口与模型是否可用。"""
    cfg = _config(config)
    payload = {
        "model": cfg["model"],
        "temperature": 0,
        "max_tokens": MAX_TOKENS,
        "messages": [{"role": "user", "content": [
            {"type": "text", "text": TEST_PROMPT},
            {"type": "image_url", "image_url": {"url": _test_image_data_url()}},
        ]}],
    }
    _apply_reasoning(payload, cfg)
    start = time.monotonic()
    body = _request_json(
        _endpoint(cfg["base_url"], "/chat/completions"), cfg["api_key"],
        payload, timeout=TEST_TIMEOUT)
    _record_usage(body)
    reply = _message_text(body).strip()
    if not reply:
        raise RuntimeError("模型没有返回内容")
    return {"elapsed": time.monotonic() - start, "reply": reply[:40]}


def complete(prompt, config=None, timeout=TIMEOUT, max_tokens=MAX_TOKENS):
    """纯文字提问，用于胜率分析；返回模型的回答文本。"""
    cfg = _config(config)
    payload = {
        "model": cfg["model"],
        "temperature": 0.3,
        "max_tokens": max_tokens,
        "messages": [{"role": "user", "content": prompt}],
    }
    _apply_reasoning(payload, cfg)
    try:
        body = _request_json(
            _endpoint(cfg["base_url"], "/chat/completions"), cfg["api_key"],
            payload, timeout=timeout)
    except RuntimeError as error:
        raise RuntimeError(f"LLM {error}") from error
    _record_usage(body)
    reply = _message_text(body).strip()
    if not reply:
        raise RuntimeError("模型没有返回内容")
    return reply


def recognize(source, config=None):
    cfg = _config(config)
    payload = {
        "model": cfg["model"],
        "temperature": 0,
        "max_tokens": MAX_TOKENS,
        "messages": [{"role": "user", "content": [
            {"type": "text", "text": PROMPT},
            {"type": "image_url", "image_url": {"url": _image_data_url(source)}},
        ]}],
    }
    _apply_reasoning(payload, cfg)
    try:
        body = _request_json(
            _endpoint(cfg["base_url"], "/chat/completions"), cfg["api_key"],
            payload, timeout=TIMEOUT)
    except RuntimeError as error:
        raise RuntimeError(f"LLM {error}") from error
    _record_usage(body)
    names = parse_names(_message_text(body))
    if not any(names):
        raise RuntimeError("LLM 没有从截图里读到玩家名")
    return names
