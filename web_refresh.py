"""内置浏览器（常驻进程）：用 WebView2（Edge 内核）打开 dakanu.cn，让网站自己把战绩刷进缓存。

为什么要浏览器：站点的 refresh 接口有客户端判定，实测只有真实浏览器内核能触发刷新
（WebView2 可以，QtWebEngine 和 Python http.client 都会被判成 session_required）。

这里是一个常驻进程：主程序通过 stdin 发 JSON 指令，浏览器通过 stdout 回 JSON 事件。
刷新完成后自动隐藏窗口，浏览器继续常驻；点窗口的关闭按钮也只会隐藏。

指令（stdin，每行一个 JSON）：
  {"cmd": "refresh", "names": ["名字1", "名字2"]}  逐个站内搜索，等网站把战绩刷进缓存
  {"cmd": "show"} / {"cmd": "hide"}                 切换显示
  {"cmd": "quit"}                                   关掉浏览器并退出进程
事件（stdout，每行一个 JSON）：
  {"event": "ready"}                                首页就绪，可以接收指令
  {"event": "item", "name", "uid", "ok", "reason"}  单个名字处理完
  {"event": "done", "ok": true}                     一批 refresh 跑完，窗口已隐藏
  {"event": "error", "message"}                     出错
  {"event": "shown"} / {"event": "hidden"}          窗口显示状态变化
  {"event": "exit"}                                 进程即将退出

兼容一次性用法：python web_refresh.py --name 名字1 --name 名字2 [--hidden]
"""
import json
import os
import sys
import threading
import time
from urllib.parse import quote

import dakanu_api
import storage

HOME = "https://dakanu.cn/"
TITLE = "KLBQ赛前分析 · 内置浏览器"
READY_WAIT = 6.0  # 首页 SPA 就绪时间
REFRESH_WAIT = 75.0  # 单个玩家最多等多久；网站前端自己等 90 秒
POLL_SECONDS = 3.0
DISMISS_ROUNDS = 8  # 公告可能晚于首页出现，多试几轮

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

# 公告弹窗：遮罩会挡住搜索框和页面交互，查询前必须先点掉
DISMISS_JS = """
(() => {
  const clicked = [];
  const press = (selector) => {
    const el = document.querySelector(selector);
    if (!el) return;
    try { el.click(); clicked.push(selector); } catch (error) {}
  };
  press('.announcement-lightbox__close');
  press('.notice__close');
  press('.notice__ok');
  if (!clicked.length) {
    // 找不到关闭按钮时点遮罩本身，网站绑的是 self 点击关闭
    const mask = document.querySelector('.notice-mask');
    if (mask) {
      try { mask.click(); clicked.push('.notice-mask'); } catch (error) {}
    }
  }
  return clicked.join(',');
})()
"""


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


def _dismiss(window, rounds=DISMISS_ROUNDS):
    """把可能弹出的公告页点掉，返回关掉了几个。"""
    closed = 0
    for _ in range(rounds):
        try:
            hit = window.evaluate_js(DISMISS_JS)
        except Exception:
            break
        if not hit:
            break
        closed += 1
        time.sleep(0.4)  # 关掉一个可能还跟着下一个
    return closed


def _dismiss_patient(window, seconds=6.0):
    """公告是异步弹出来的，首页加载完先耐心等一会儿再点。"""
    deadline = time.monotonic() + seconds
    closed = 0
    while time.monotonic() < deadline:
        closed += _dismiss(window, rounds=2)
        if closed:
            # 关掉之后再盯一会儿，网站可能连着弹第二条
            deadline = min(deadline, time.monotonic() + 2.0)
        time.sleep(0.5)
    return closed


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
            _dismiss(window)  # 每次搜索前都确认公告已经点掉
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
            _dismiss(window)  # 玩家页上也可能再弹一次
            ok = _wait_cached(client, uid, time.monotonic() + REFRESH_WAIT)
            _emit({"event": "item", "name": name, "uid": uid, "ok": ok,
                   "reason": "" if ok else "服务器没有返回数据"})
            results.append((name, uid, ok))
    finally:
        client.close()
    return results


def _attach_windows_pipes():
    """Windows 打包版的无控制台入口需要重新连接父进程传入的标准管道。"""
    if sys.platform != "win32" or (sys.stdin is not None and sys.stdout is not None):
        return
    import ctypes
    import msvcrt

    handle_for = ctypes.windll.kernel32.GetStdHandle
    handle_for.argtypes = (ctypes.c_int,)
    handle_for.restype = ctypes.c_void_p
    for name, number, direction, flags in (
            ("stdin", -10, "r", os.O_RDONLY), ("stdout", -11, "w", os.O_WRONLY)):
        if getattr(sys, name) is not None:
            continue
        handle = handle_for(number)
        if handle in (None, ctypes.c_void_p(-1).value):
            continue
        fd = msvcrt.open_osfhandle(handle, flags | os.O_BINARY)
        setattr(sys, name, os.fdopen(fd, direction, encoding="utf-8", errors="replace"))


def _show_window(window, visible):
    try:
        if visible:
            window.show()
        else:
            window.hide()
    except Exception as error:
        action = "显示" if visible else "隐藏"
        _emit({"event": "error", "message": f"{action}窗口失败：{error}"})
        return False
    _emit({"event": "shown" if visible else "hidden"})
    return True


def _serve(window, state):
    """常驻模式：读 stdin 指令，刷新结束后隐藏窗口。"""
    try:
        sys.stdin.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass
    _emit({"event": "ready"})
    while True:
        line = sys.stdin.readline()
        if not line:  # 主程序退出了，管道关闭
            break
        line = line.strip()
        if not line:
            continue
        try:
            command = json.loads(line)
        except ValueError:
            continue
        action = command.get("cmd")
        if action == "quit":
            break
        if action in ("show", "hide"):
            _show_window(window, action == "show")
        elif action == "refresh":
            ok = False
            _show_window(window, True)
            try:
                _run(window, command.get("names") or [])
                ok = True
            except Exception as error:
                _emit({"event": "error", "message": f"{type(error).__name__}: {error}"})
            finally:
                hidden = _show_window(window, False)
                _emit({"event": "done", "ok": ok, "hidden": hidden})
            if not hidden:
                break  # 隐藏失败时销毁窗口，下一次可重启浏览器
    state["closing"] = True
    try:
        window.destroy()
    except Exception:
        pass


def _batch(window, names):
    """一次性模式：跑完这一批就关窗口。"""
    _emit({"event": "ready"})
    try:
        _run(window, names)
    except Exception as error:
        _emit({"event": "error", "message": f"{type(error).__name__}: {error}"})
    _emit({"event": "done"})
    try:
        window.destroy()
    except Exception:
        pass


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
    if "--web-refresh" not in argv and not names:
        _emit({"event": "error", "message": "没有要刷新的名字"})
        return 1

    try:
        import webview
    except ImportError:
        _emit({"event": "error", "message": "内置浏览器组件缺失（pywebview）"})
        return 1

    if not names:
        _attach_windows_pipes()
        if sys.stdin is None or sys.stdout is None:
            return 1

    state = {"closing": False}
    window = webview.create_window(TITLE, HOME, width=1180, height=820, hidden=hidden)

    def on_closing():
        """点窗口的关闭按钮只是隐藏，浏览器保持常驻。"""
        if state["closing"]:
            return True
        _emit({"event": "hidden"})
        threading.Timer(0.05, _quiet_hide).start()
        return False  # 返回 False 取消这次关闭

    def _quiet_hide():
        try:
            window.hide()
        except Exception:
            pass

    try:
        window.events.closing += on_closing
    except Exception:
        pass

    def worker():
        try:
            window.events.loaded.wait(30)
        except Exception:
            pass
        time.sleep(READY_WAIT)
        _dismiss_patient(window)  # 首页公告先点掉，免得挡住后面的搜索
        if names:
            _batch(window, names)
        else:
            _serve(window, state)

    webview.start(worker, storage_path=str(storage.data_folder() / "webview"))
    _emit({"event": "exit"})
    if sys.stdout is not None:
        sys.stdout.flush()
    os._exit(0)  # 读 stdin 的线程可能还阻塞着，直接结束进程


if __name__ == "__main__":
    sys.exit(main(sys.argv))
