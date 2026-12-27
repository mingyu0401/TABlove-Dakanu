"""dakanu.cn 战绩查询：游戏名 → UID，再拉取战绩摘要。

站点已从 www.dakanu.com 迁移到 dakanu.cn（不带 www，www.dakanu.cn 不存在），
新站挂在腾讯云 EdgeOne 上，握手正常，不再需要旧站那套「连 IP + 不带 SNI」的绕行方式。
这里仍然保留「连 IP + Host 头指明站点」的形式（EdgeOne 同样接受），并且同一个 Client
会复用一条 keep-alive 连接，避免每个请求重新握手。
这条通道只取公开战绩，不发送任何凭据。
"""
import gzip
import http.client
import json
import re
import socket
import ssl
import time
import unicodedata
from datetime import datetime
from urllib.parse import quote

BASE = "https://dakanu.cn"
HOST = "dakanu.cn"
# 新站是 EdgeOne 节点，IP 会随调度变化；解析失败时用最近一次实测可达的节点兜底
FALLBACK_IPS = ["39.173.157.75", "117.148.171.197", "112.13.210.221"]
# 旧站（dakanu.com）节点，迁移后已不再服务，不要再参与请求
IGNORED_IPS = {"43.169.13.133", "43.169.14.133", "43.174.246.41", "43.174.247.41"}
HEADERS = {
    "Host": HOST,
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36",
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "zh-CN,zh;q=0.9",
    "Accept-Encoding": "gzip",  # 战绩 JSON 压缩后只有原来的 1/6，这条线路很需要
    "X-Karabi-Region": "cn",  # 新站前端所有接口都带这个头，缺了会被当成未指定大区
}
REQUEST_TIMEOUT = 8  # 这条线路握手经常直接超时，短超时+多试几次比一次等 30 秒有效得多
REQUEST_ATTEMPTS = 3
IP_CACHE_SECONDS = 600

_SSL = ssl.create_default_context()
_SSL.check_hostname = False
_SSL.verify_mode = ssl.CERT_NONE
_ip_cache = {"at": 0.0, "ips": []}
ID_INTERVAL = 5.0  # 两个 ID 之间至少间隔（秒）
POLL_INTERVAL = 1.5  # 服务器刷新数据时的轮询间隔，和网页端一致
POLL_TIMEOUT = 90.0  # 网页端等待上限就是 90 秒，短了会在服务端还在跑时就放弃
REFRESH_TIMEOUT = 20  # 触发刷新这一个请求单独放宽，它比普通读取慢得多
RETRYABLE_STATUS = (429, 500, 502, 503, 504)
RANKED_MODE = "RoomMode_RANK_BOMB"  # 网站「排位」页签对应的模式
# 服务器缓存超过 3 天就当作过期：数据太旧，列进重查列表
STALE_CACHE_SECONDS = 3 * 24 * 3600

# (起始段位, 结束段位, 名称, 小段位)，与网站段位表一致
TIERS = [
    (1, 3, "至纯", ["III", "II", "I"]),
    (4, 6, "分子", ["III", "II", "I"]),
    (7, 10, "原子", ["IV", "III", "II", "I"]),
    (11, 14, "质子", ["IV", "III", "II", "I"]),
    (15, 18, "中子", ["IV", "III", "II", "I"]),
    (19, 23, "电子", ["V", "IV", "III", "II", "I"]),
    (24, 28, "夸克", ["V", "IV", "III", "II", "I"]),
    (29, 29, "超弦", []),
    (30, 30, "奇点", []),
]


class QueryError(Exception):
    def __init__(self, message, retryable=False):
        super().__init__(message)
        self.retryable = retryable


class NetworkError(Exception):
    pass


class Response:
    def __init__(self, status_code, body):
        self.status_code = status_code
        self.text = body.decode("utf-8", "replace")

    def json(self):
        return json.loads(self.text)


def _site_ips():
    now = time.monotonic()
    if _ip_cache["ips"] and now - _ip_cache["at"] < IP_CACHE_SECONDS:
        return _ip_cache["ips"]
    try:
        ips = sorted({item[4][0] for item in socket.getaddrinfo(HOST, 443, socket.AF_INET)})
    except OSError:
        ips = []
    ips = [ip for ip in ips if ip not in IGNORED_IPS]
    if not ips:
        ips = FALLBACK_IPS
    _ip_cache.update(at=now, ips=ips)
    return ips


class Client:
    """一个 Client 复用一条 keep-alive 连接，握手只做一次。"""

    def __init__(self, timeout=REQUEST_TIMEOUT):
        self.timeout = timeout
        self._search_cache = {}
        self._connections = {}  # IP -> 已建立的连接

    def close(self):
        for connection in self._connections.values():
            try:
                connection.close()
            except OSError:
                pass
        self._connections.clear()
        self._search_cache.clear()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    def _connect(self, ip, timeout):
        connection = self._connections.get(ip)
        if connection is None:
            connection = http.client.HTTPSConnection(ip, 443, timeout=timeout, context=_SSL)
            self._connections[ip] = connection
        return connection

    def _drop(self, ip):
        connection = self._connections.pop(ip, None)
        if connection is not None:
            try:
                connection.close()
            except OSError:
                pass

    def _send(self, ip, method, path, timeout):
        connection = self._connect(ip, timeout)
        connection.request(method, path, headers=HEADERS)
        response = connection.getresponse()
        body = response.read()
        will_close = response.will_close
        compressed = (response.getheader("Content-Encoding") or "").lower() == "gzip"
        if will_close:
            self._drop(ip)  # 服务器要求关闭时丢掉这条，下次重新握手
        if compressed:
            body = gzip.decompress(body)
        return response.status, body

    def _request(self, method, path, timeout=None):
        timeout = timeout or self.timeout
        errors = []
        fallback = None
        for ip in _site_ips():
            for attempt in range(REQUEST_ATTEMPTS):
                reused = ip in self._connections
                try:
                    status, body = self._send(ip, method, path, timeout)
                except Exception as error:
                    self._drop(ip)
                    errors.append(error)
                    # 复用的连接可能已被服务器悄悄关掉：立刻换新连接再试
                    if reused or attempt + 1 < REQUEST_ATTEMPTS:
                        continue
                    break
                if status < 500:
                    return Response(status, body)
                fallback = (status, body)
                break
        if fallback is not None:
            return Response(*fallback)
        raise NetworkError(str(errors[-1]) if errors else "请求失败")

    def get(self, path, timeout=None):
        if path.startswith("/api/search/players"):
            cached = self._search_cache.get(path)
            if cached and time.monotonic() - cached[0] < 600:
                return cached[1]
            response = self._request("GET", path, timeout)
            if response.status_code == 200:
                self._search_cache[path] = (time.monotonic(), response)
            return response
        return self._request("GET", path, timeout)

    def post(self, path, timeout=None):
        return self._request("POST", path, timeout)


def tier_label(segment):
    if segment is None:
        return "未定级"
    for low, high, name, divisions in TIERS:
        if low <= segment <= high:
            return f"{name}{divisions[segment - low]}" if divisions else name
    return "未定级"


_TIER_SEGMENTS = {tier_label(segment): segment for segment in range(1, TIERS[-1][1] + 1)}
_RANK_POINTS = re.compile(r"(-?\d+)\s*分")
_RANK_POSITION = re.compile(r"\btop\s*(\d+)\b", re.IGNORECASE)


def rank_order(label):
    """从显示文本恢复段位顺序，历史记录与新结果均可比较。"""
    if not isinstance(label, str) or not label.strip():
        return None
    tier, *tail = unicodedata.normalize("NFKC", label).strip().split(maxsplit=1)
    segment = _TIER_SEGMENTS.get(tier)
    if segment is None:
        return None
    detail = tail[0] if tail else ""
    points = _RANK_POINTS.search(detail)
    match = _RANK_POSITION.search(detail)
    position = int(match[1]) if match else 0
    return (segment, int(points[1]) if points else float("-inf"),
            -position if position else float("-inf"))


def current_rank_label(rank):
    """当前段位：普通段位只显示简称，超弦/奇点带分数和全服排名。"""
    segment = rank.get("segment")
    if segment is None:
        return "未定级"
    label = tier_label(segment)
    if segment not in (29, 30):
        return label
    score = rank.get("divisionScore")
    if score is None:
        score = rank.get("gradeScore")
    parts = [label]
    if score is not None:
        parts.append(f"{int(round(score))}分")
    position = rank.get("rankPos")
    if position:
        parts.append(f"top{position}")
    return " ".join(parts)


def profile_incomplete(profile):
    """网站自己声明资料不完整（上游异常，用本站历史对局重建）时返回 True。"""
    meta = profile.get("meta") or {}
    return bool(meta.get("stale")) or bool(meta.get("warnings"))


# 表格里英雄全名太长，显示成社区常用的简称（网站名字可能带“·外文名”后缀）
HERO_NICKNAMES = {"加拉蒂亚": "卡牌", "芙拉薇娅": "蝴蝶"}


def short_hero(name):
    """有对应简称时换成简称，否则保持原名。"""
    if not name:
        return name
    return HERO_NICKNAMES.get(name.split("·")[0].strip(), name)


def _hero_from_matches(profile):
    """按排位爆破对局记录统计最常用英雄，名字从 roles 里取。"""
    names = {
        role["roleId"]: role["name"]
        for role in profile.get("roles") or []
        if isinstance(role, dict) and role.get("roleId") and role.get("name")
    }
    counts = {}
    for item in (profile.get("matches") or []) + (profile.get("historyMatches") or []):
        if not isinstance(item, dict) or item.get("mode") != RANKED_MODE:
            continue
        role_id = item.get("roleId")
        if role_id in names and 0 < role_id < 300:
            counts[role_id] = counts.get(role_id, 0) + 1
    if not counts:
        return None
    role_id, count = max(counts.items(), key=lambda item: item[1])
    return f"{short_hero(names[role_id])} {count}场"


def _most_used_hero(profile):
    """最常用英雄取网站“角色使用”列表里场次最高的一项（排除 PVE 怪物角色）。

    上游资料不完整时，网站给出的 roles 可能只由少量对局重建（例如只统计到 3 场，
    算出来是另一个英雄），而对局记录本身是完整的，这时改用对局记录统计。
    """
    if profile_incomplete(profile):
        hero = _hero_from_matches(profile)
        if hero:
            return hero
    roles = profile.get("roles") or []
    playable = [
        role for role in roles
        if (isinstance(role, dict) and 0 < (role.get("roleId") or 0) < 300
                and role.get("count"))
    ]
    if not playable:
        return None
    role = max(playable, key=lambda item: item.get("count") or 0)
    name = short_hero(role.get("name"))
    return f"{name} {role['count']}场" if name else None


def privacy_label(status):
    return {"open": "否", "hidden": "是"}.get(status, "未知")


def _cache_ms(value):
    if isinstance(value, (int, float)) and value > 0:
        return value
    return None


def cache_age_text(fetched_at):
    """缓存时间（毫秒时间戳）距现在多久，用于状态列。"""
    fetched_at = _cache_ms(fetched_at)
    if fetched_at is None:
        return None
    seconds = max(0, time.time() - fetched_at / 1000)
    if seconds < 60:
        return "刚刚"
    minutes = int(seconds // 60)
    if minutes < 60:
        return f"{minutes}分钟"
    hours = int(seconds // 3600)
    if hours < 24:
        return f"{hours}小时"
    return f"{int(seconds // 86400)}天"


def cache_status_text(fetched_at):
    age = cache_age_text(fetched_at)
    return f"缓存 {age}" if age and age != "刚刚" else "缓存"


def cache_age_seconds(fetched_at):
    """缓存距今多少秒；没有时间戳时返回 None。"""
    fetched_at = _cache_ms(fetched_at)
    if fetched_at is None:
        return None
    return max(0.0, time.time() - fetched_at / 1000)


def cache_is_stale(fetched_at, seconds=STALE_CACHE_SECONDS):
    """服务器缓存是否已经超过期限（默认 3 天），过期就该重新查一遍。"""
    age = cache_age_seconds(fetched_at)
    return age is not None and age > seconds


def cache_detail_text(fetched_at):
    """悬停提示：服务器缓存的具体时间。"""
    fetched_at = _cache_ms(fetched_at)
    if fetched_at is None:
        return None
    try:
        moment = datetime.fromtimestamp(fetched_at / 1000).strftime("%Y-%m-%d %H:%M:%S")
    except (OSError, OverflowError, ValueError):
        return None
    age = cache_age_text(fetched_at)
    suffix = "刚刚" if age == "刚刚" else f"{age}前"
    return f"服务器缓存于 {moment}（{suffix}）"


def _error_text(response):
    try:
        payload = response.json()
    except ValueError:
        return f"HTTP {response.status_code}"
    # 新站把「站点查询会话不可用」单独报出来，这个客户端没法自己建立，翻译成用户能懂的话
    if payload.get("code") == "session_required":
        return "网站查询服务暂时不可用，请稍后重试"
    return payload.get("error") or f"HTTP {response.status_code}"


def _pick_same_name(client, candidates):
    """多个同名玩家时挑一个：有排位战绩的 > 有缓存的 > 等级高的。

    完全分不出高低时报错，让用户自己填 UID，不替用户猜。
    """
    scored = []
    for item in candidates:
        uid = item.get("playerId")
        if not uid:
            continue
        try:
            data = fetch_cache(client, uid)
        except QueryError:
            data = None
        profile = (data or {}).get("profile") or {}
        ranked = bool(_ranked_mode(profile))
        scored.append((ranked, data is not None, item.get("level") or 0, uid))
    if not scored:
        raise QueryError("存在多个同名玩家，请改填 UID")
    scored.sort(reverse=True)
    ranked, cached, level, uid = scored[0]
    if not ranked and not cached and not level:
        raise QueryError("存在多个同名玩家，请改填 UID")
    if len(scored) > 1 and scored[0][:3] == scored[1][:3]:
        raise QueryError("存在多个同名玩家，请改填 UID")
    reason = "有战绩" if ranked else ("有缓存" if cached else "等级更高")
    return uid, f"同名玩家有 {len(scored)} 个，已选{reason}的 UID {uid}"


def resolve_uid(client, name):
    """返回 (uid, 近似说明)。没有精确同名时退回最接近的搜索结果并在说明里注明。"""
    if name.isdigit():
        return name, None
    response = client.get(f"/api/search/players?q={quote(name)}")
    if response.status_code != 200:
        raise QueryError(_error_text(response), retryable=response.status_code in RETRYABLE_STATUS)
    suggestions = response.json().get("suggestions", [])
    exact = [item for item in suggestions if item.get("exact") and item.get("nickname") == name]
    if len(exact) == 1:
        return exact[0]["playerId"], None
    if len(exact) > 1:
        return _pick_same_name(client, exact)
    same_ignoring_case = [
        item for item in suggestions
        if (item.get("nickname") or "").lower() == name.lower()
    ]
    if same_ignoring_case:
        return same_ignoring_case[0]["playerId"], None
    if suggestions:
        top = suggestions[0]
        return top["playerId"], f"按「{name}」近似匹配到「{top['nickname']}」"
    raise QueryError("未找到同名玩家")


def fetch_cache(client, uid):
    """已有缓存返回战绩 JSON，没有缓存（204）返回 None。"""
    response = client.get(f"/api/summoner/{uid}/cache")
    if response.status_code == 204:
        return None
    if response.status_code != 200:
        raise QueryError(_error_text(response), retryable=response.status_code in RETRYABLE_STATUS)
    data = response.json()
    if not data.get("ok"):
        raise QueryError(data.get("error") or "查询失败", retryable=True)
    return data


def _with_warning(data, message):
    data["_warning"] = message
    return data


def query_player(client, uid, name, progress, force=False):
    """读取战绩；force=True 时跳过服务器缓存，主动请求刷新。

    上游服务繁忙时刷新可能不成功，此时若手里有旧数据，就带着提示返回旧数据。
    """
    data = fetch_cache(client, uid)
    if data is not None and not force:
        data["_cache_hit"] = True
        return data

    progress("服务器刷新中")
    response = client.post(f"/api/summoner/{uid}/refresh?nickname={quote(name)}",
                           timeout=REFRESH_TIMEOUT)
    if response.status_code not in (200, 202):
        raise QueryError(_error_text(response),
                         retryable=response.status_code in RETRYABLE_STATUS)

    started = time.monotonic()
    deadline = started + POLL_TIMEOUT
    next_poll = started + POLL_INTERVAL
    next_tick = started + 1.0
    while True:
        now = time.monotonic()
        if now >= next_tick:
            progress(f"刷新中 {int(now - started)}/{int(POLL_TIMEOUT)}s")
            next_tick = now + 1.0
        if now >= next_poll:
            status = client.get(f"/api/summoner/{uid}/refresh?nickname={quote(name)}")
            next_poll = time.monotonic() + POLL_INTERVAL
            if status.status_code not in (200, 202):
                raise QueryError(_error_text(status),
                                 retryable=status.status_code in RETRYABLE_STATUS)
            job = status.json().get("job") or {}
            state = job.get("state")
            if state == "failed":
                # 上游刷新失败通常要过一阵才能再查，交给“重试失败项”，不在这里空等
                error = job.get("error") or {}
                message = error.get("message") or "刷新失败，请稍后重试"
                if error.get("code") == "session_required":
                    message = "网站查询服务暂时不可用，请稍后重试"
                if data is not None:
                    data["_cache_hit"] = True
                    return _with_warning(data, message)
                raise QueryError(message)
            if state == "completed":
                fresh = fetch_cache(client, uid)
                if fresh is None:
                    raise QueryError("刷新完成但没有取到战绩，请稍后重试")
                warning = (job.get("warning") or {}).get("message")
                return _with_warning(fresh, warning) if warning else fresh
        if time.monotonic() > deadline:
            if data is not None:
                data["_cache_hit"] = True
                return _with_warning(data, "服务器刷新超时，显示的仍是之前保存的数据")
            raise QueryError("服务器刷新超时，请稍后点“重试失败项”")
        time.sleep(0.1)


def _highest(*segments):
    known = [segment for segment in segments if segment is not None]
    return max(known) if known else None


def _season_text(season):
    """历史最高所在赛季：接口给数字（如 17 → S17，即 26SP4）。"""
    if isinstance(season, int) and season > 0:
        return f"S{season}"
    return None


def _ranked_mode(profile):
    """网站「排位」页签取的是排位爆破模式，不是全部模式的 summary。"""
    for mode in profile.get("modes") or []:
        if mode.get("mode") == RANKED_MODE and (mode.get("rounds") or 0) > 0:
            return mode
    return None


def to_row(name, data, note=None):
    profile = data["profile"]
    player = profile["player"]
    rank = profile["rank"]
    ranked = _ranked_mode(profile) or {}
    cache_at = _cache_ms((profile.get("meta") or {}).get("fetchedAt"))
    round_damage = ranked.get("roundAveDamage")
    # 接口里历史/赛季最高字段偶尔为空，回退到当前段位
    season = _highest(rank.get("topSegment"), rank.get("segment"))
    best = _highest(rank.get("historicalSegment"), season)
    kd = ranked.get("kd")
    win_rate = ranked.get("winRate")
    headshot = ranked.get("headshotRate")
    # 奇点（segment 30）有全服名次，带上“S几 top几名”
    best_label = tier_label(best)
    pos = rank.get("historicalSegmentPos")
    if best == 30 and pos:
        season_text = _season_text(rank.get("historicalSegmentSeason"))
        best_label = f"{best_label} {season_text or ''} top{pos}".replace("  ", " ").strip()
    return {
        "name": player.get("nickname") or name,
        "uid": player["id"],
        "level": player.get("level"),
        "current_rank": current_rank_label(rank),
        "kd": round(kd, 2) if kd is not None else None,
        "headshot": round(headshot * 100, 1) if headshot is not None else None,
        "round_damage": round(round_damage, 1) if round_damage is not None else None,
        "rounds": ranked.get("rounds"),
        "win_rate": round(win_rate * 100, 1) if win_rate is not None else None,
        "privacy": privacy_label(player.get("privacyStatus")),
        "best": best_label,
        "season_best": tier_label(season),
        "hero": _most_used_hero(profile),
        "note": note,
        "error": None,
        "warning": data.get("_warning"),
        "no_ranked": not ranked,
        "incomplete": profile_incomplete(profile),
        "cache_at": cache_at,
        "cache_hit": bool(data.get("_cache_hit")),
    }


def build_share_text(rows, time_text):
    lines = [f"【KLBQ赛前分析 排位 {time_text}】"]
    for index, row in enumerate(rows, start=1):
        if row.get("error"):
            lines.append(f"{index}. {row['name']}｜查询失败：{row['error']}")
            continue
        if row.get("no_ranked"):
            lines.append(f"{index}. {row['name']}｜UID {row['uid']}｜本赛季无排位爆破数据")
            continue
        damage = row["round_damage"] if row["round_damage"] is not None else "-"
        win_rate = row.get("win_rate")
        win_text = f"{win_rate}%" if win_rate is not None else "-"
        note = f"（{row['note']}）" if row.get("note") else ""
        lines.append(
            f"{index}. {row['name']}{note}｜UID {row['uid']}｜等级 {row['level']}"
            f"｜KD {row.get('kd', '-')}｜回合伤害 {damage}｜场次 {row.get('rounds', '-')}"
            f"｜胜率 {win_text}"
            f"｜隐私保护：{row['privacy']}｜最高段位 {row['best']}｜本赛季 {row['season_best']}"
        )
    return "\n".join(lines)


def new_client():
    return Client()
