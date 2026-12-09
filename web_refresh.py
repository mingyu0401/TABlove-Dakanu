"""内置浏览器刷新：用 WebView2（Edge 内核）打开 dakanu.cn，让网站自己把战绩刷进缓存。

为什么要浏览器：站点的 refresh 接口有客户端判定，实测只有真实浏览器内核能触发刷新
（WebView2 可以，QtWebEngine 和 Python http.client 都会被判成 session_required）。
所以单独起一个进程跑浏览器，窗口默认可见，能看到搜索过程。

用法：python web_refresh.py --name 名字1 --name 名字2 [--hidden]
每处理完一个名字向 stdout 打印一行 JSON，退出码 0 表示流程跑完（不代表每个都成功）。
"""
import json
import sys
import time
from urllib.parse import quote

import dakanu_api
import storage

HOME = "https://dakanu.cn/"
READY_WAIT = 6.0  # 首页 SPA 就绪时间
REFRESH_WAIT = 75.0  # 单个玩家最多等多久；网站前端自己等 90 秒
POLL_SECONDS = 3.0

# 把名字填进右上角搜索框（视觉上就是“在搜索框里输入”）
FILL_JS = """
(() => {
  const el = document.querySelector('.player-search__input');
  if (!el) return '';
  el.focus();
  const setter = Object.getOwnPropertyDescriptor(
      window.HTMLInputElement.prototype, 'value').set;
  setter.call(el, %s);
  el.dispatchEvent(new Event('input', {bubbles: true}));
  return el.value;
})()
"""

# 用网站自己的搜索接口拿候选（同源请求，带上站点下发的 cookie 和 visitor-id）
SEARCH_JS = """
(() => {
  try {
    const xhr = new XMLHttpRequest();
    xhr.open('GET', '/api/search/players?q=' + encodeURIComponent(%s), false);
    xhr.setRequestHeader('x-karabi-region', 'cn');
    xhr.send();
    return xhr.responseText;
  } catch (error) {
    return '';
  }
})()
"""

GOTO_JS = "location.href = '/summoner/' + %s; 'ok'"


def _emit(payload):
    line = json.dumps(payload, ensure_ascii=False)
    try:  # 主程序按 UTF-8 读管道，别让系统默认编码把中文弄成乱码
        sys.stdout.reconfigure(encoding="utf-8")
    except (AttributeError, ValueError):
        pass
    try:
        print(line, flush=True)
    except (OSError, ValueError):
        pass


def _pick(name, suggestions):
    """优先完全同名，其次大小写一致，最后退回第一个候选。"""
    exact = [item for item in suggestions
             if item.get("exact") and item.get("nickname") == name]
    if exact:
        return exact[0]
    same_case = [item for item in suggestions
                 if (item.get("nickname") or "").lower() == name.lower()]
    if same_case:
        return same_case[0]
    return suggestions[0] if suggestions else None


def _search(window, name):
    try:
        raw = window.evaluate_js(SEARCH_JS % json.dumps(name))
    except Exception:
        return None
    if not raw:
        return None
    try:
        return _pick(name, json.loads(raw).get("suggestions") or [])
    except (ValueError, AttributeError):
        return None


def _wait_cached(client, uid, deadline):
    """轮询服务器缓存，直到有数据或超时。"""
    while time.monotonic() < deadline:
        try:
            if client.get(f"/api/summoner/{uid}/cache").status_code == 200:
                return True
        except dakanu_api.NetworkError:
            pass
        time.sleep(POLL_SECONDS)
    return False


def _run(window, names):
    time.sleep(READY_WAIT)
    results = []
    try:
        client = dakanu_api.new_client()
    except Exception as error:  # 拿不到连接也不该让浏览器卡死
        _emit({"event": "error", "message": f"网络初始化失败：{error}"})
        return results
    try:
        for name in names:
            if not name:
                continue
            window.evaluate_js(FILL_JS % json.dumps(name))
            time.sleep(0.6)
            picked = _search(window, name)
            if picked is None:
                _emit({"event": "item", "name": name, "ok": False,
                       "reason": "网站搜不到这个名字"})
                continue
            uid = str(picked.get("playerId"))
            window.evaluate_js(GOTO_JS % json.dumps(uid))
            time.sleep(2.0)
            ok = _wait_cached(client, uid, time.monotonic() + REFRESH_WAIT)
            _emit({"event": "item", "name": name, "uid": uid, "ok": ok,
                   "reason": "" if ok else "服务器没有返回数据"})
            results.append((name, uid, ok))
    finally:
        client.close()
    return results


def main(argv):
    names = []
    hidden = False
    index = 1
    while index < len(argv):
        if argv[index] == "--name" and index + 1 < len(argv):
            names.append(argv[index + 1])
            index += 2
        elif argv[index] == "--hidden":
            hidden = True
            index += 1
        else:
            index += 1
    names = [name.strip() for name in names]
    if not names:
        _emit({"event": "error", "message": "没有要刷新的名字"})
        return 1

    try:
        import webview
    except ImportError:
        _emit({"event": "error", "message": "内置浏览器组件缺失（pywebview）"})
        return 1

    holder = {}
    window = webview.create_window("KLBQ赛前分析 · 内置浏览器", HOME,
                                   width=1180, height=820, hidden=hidden)
    holder["window"] = window

    def worker():
        try:
            _run(window, names)
        except Exception as error:  # 浏览器里出任何岔子都要能正常收尾
            _emit({"event": "error", "message": f"{type(error).__name__}: {error}"})
        finally:
            _emit({"event": "done"})
            try:
                window.destroy()
            except Exception:
                pass

    webview.start(worker, storage_path=str(storage.data_folder() / "webview"))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
