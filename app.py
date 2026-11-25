"""对战截图 → 玩家 dakanu 战绩查询工具（tkinter 界面）。"""
import colorsys
import ctypes
import math
import queue
import sys
import threading
import time
import tkinter as tk
from datetime import datetime
from tkinter import filedialog, messagebox, ttk

from PIL import Image, ImageGrab

import dakanu_api
import history
import recognizer

BG = "#0f141f"
PANEL = "#151b29"
CARD = "#1d2538"
LINE = "#222b3f"
TEXT = "#e6eaf2"
MUTED = "#8a93a6"
ACCENT = "#4f7cff"
DANGER = "#ff8a8a"
FONT = ("Microsoft YaHei UI", 10)
FONT_BOLD = ("Microsoft YaHei UI", 10, "bold")
FONT_TITLE = ("Microsoft YaHei UI", 16, "bold")

COLUMNS = [
    ("idx", "#", 34, "center"),
    ("name", "游戏名", 140, "w"),
    ("uid", "UID", 80, "center"),
    ("level", "等级", 50, "center"),
    ("kd", "KD", 50, "center"),
    ("damage", "回合伤害", 75, "center"),
    ("privacy", "隐私保护", 70, "center"),
    ("best", "最高段位", 105, "center"),
    ("season", "本赛季最高", 105, "center"),
    ("rounds", "场次", 50, "center"),
    ("winrate", "胜率", 55, "center"),
    ("status", "状态", 70, "center"),
]
NAME_COLUMN = "#2"
UID_COLUMN = "#3"
RETRY_WAITS = (5, 10, 15)  # 单个玩家失败后的自动重试间隔，长度即重试次数
# 行出现/变更时短暂扫过的背景色（暗彩虹，保证文字可读）
FLASH_COLORS = ["#3b2f6b", "#2c3f8f", "#1f6f6a", "#5c6420", "#8a4322", "#7a2450", "#4d247a"]


def setup_dpi():
    """声明 DPI 感知，避免 Windows 把窗口拉伸导致字体发虚。须在创建窗口前调用。"""
    try:
        ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))  # 每显示器 v2
        return
    except (AttributeError, OSError):
        pass
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except (AttributeError, OSError):
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except (AttributeError, OSError):
            pass


def _text(value):
    return "-" if value is None else str(value)


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.scale = self.winfo_fpixels("1i") / 96.0
        self.tk.call("tk", "scaling", self.winfo_fpixels("1i") / 72.0)
        self.title("dakanu 战绩查询")
        # 按屏幕可用区域限制大小并居中，避免窗口底部被任务栏挡住
        screen_w, screen_h = self.winfo_screenwidth(), self.winfo_screenheight()
        width = min(self._s(1220), screen_w - self._s(40))
        height = min(self._s(780), screen_h - self._s(120))
        self.geometry(f"{width}x{height}+{max(0, (screen_w - width) // 2)}"
                      f"+{max(0, (screen_h - height) // 2 - self._s(30))}")
        self.minsize(min(self._s(1000), width), min(self._s(680), height))
        self.configure(bg=BG)
        self.events = queue.Queue()
        self.stop_event = threading.Event()
        self.busy = False
        self.recognizing = False
        self.rows = {}  # 表格行号 -> 结果
        self.versions = {}  # 表格行号 -> 编辑版本，旧查询结果据此丢弃
        self.query_queue = queue.Queue()
        self.total = 0
        self.done = 0
        self.saved_this_run = False
        self.run_time = ""
        self.entries = []
        self.flash_tokens = {}
        self.active_index = None
        self.active_phase = 0
        self.active_frames = []
        self.active_ticking = False
        self.editor_commit = None

        self._setup_style()
        self._build()
        self._reset_slots(10)
        self._reload_history()
        self._update_buttons()
        threading.Thread(target=self._query_worker, daemon=True).start()
        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self.after(100, self._poll)

    def _s(self, value):
        """把 96 DPI 下的像素值换算到当前屏幕。"""
        return int(round(value * self.scale))

    # 样式与布局 ----------------------------------------------------------
    def _setup_style(self):
        style = ttk.Style(self)
        style.theme_use("clam")
        style.configure("Dark.Treeview", background=PANEL, fieldbackground=PANEL,
                        foreground=TEXT, rowheight=self._s(34), font=FONT, borderwidth=0)
        style.configure("Dark.Treeview.Heading", background=CARD, foreground=MUTED,
                        font=FONT_BOLD, relief="flat", padding=self._s(6))
        style.map("Dark.Treeview", background=[("selected", "#26395f")],
                  foreground=[("selected", "#ffffff")])
        style.map("Dark.Treeview.Heading", background=[("active", CARD)])
        style.configure("Dark.Vertical.TScrollbar", background=CARD, troughcolor=PANEL,
                        bordercolor=PANEL, arrowcolor=MUTED)

    def _button(self, parent, text, command, primary=False, danger=False):
        if primary:
            colors = dict(bg=ACCENT, fg="#ffffff", active="#6389ff")
        else:
            colors = dict(bg=CARD, fg=DANGER if danger else TEXT, active="#26304a")
        return tk.Button(parent, text=text, command=command, font=FONT, relief="flat",
                         bd=0, padx=self._s(14), pady=self._s(7), cursor="hand2",
                         bg=colors["bg"], fg=colors["fg"], activebackground=colors["active"],
                         activeforeground=colors["fg"], disabledforeground="#566077")

    def _build(self):
        header = tk.Frame(self, bg=BG)
        header.pack(fill="x", padx=self._s(20), pady=(self._s(18), self._s(10)))
        titles = tk.Frame(header, bg=BG)
        titles.pack(side="left", fill="x", expand=True)
        tk.Label(titles, text="对战数据查询", font=FONT_TITLE, fg="#ffffff", bg=BG).pack(anchor="w")
        self.status = tk.Label(titles, text="导入截图后会自动识别并开始查询（也可直接粘贴截图）",
                               font=FONT, fg=MUTED, bg=BG)
        self.status.pack(anchor="w", pady=(self._s(2), 0))

        actions = tk.Frame(header, bg=BG)
        actions.pack(side="right")
        self.import_btn = self._button(actions, "导入截图", self._import_file)
        self.paste_btn = self._button(actions, "粘贴截图", self._paste_image)
        self.text_btn = self._button(actions, "粘贴名单", self._import_text)
        self.start_btn = self._button(actions, "开始查询", self._start_query, primary=True)
        self.retry_btn = self._button(actions, "重试失败项", self._retry_failed)
        self.stop_btn = self._button(actions, "停止", self._stop_query)
        self.copy_btn = self._button(actions, "复制文案", self._copy_text, primary=True)
        self.new_history_btn = self._button(actions, "新开查询", self._new_history)
        self.add_row_btn = self._button(actions, "添加一行", self._add_row)
        for button in (self.import_btn, self.paste_btn, self.text_btn, self.start_btn,
                       self.retry_btn, self.stop_btn, self.copy_btn,
                       self.new_history_btn, self.add_row_btn):
            button.pack(side="left", padx=(self._s(8), 0))

        body = tk.Frame(self, bg=BG)
        body.pack(fill="both", expand=True, padx=self._s(20), pady=(0, self._s(18)))

        side = tk.Frame(body, bg=BG, width=self._s(250))
        side.pack(side="left", fill="y", padx=(0, self._s(16)))
        side.pack_propagate(False)
        tk.Label(side, text="查询历史", font=FONT_BOLD, fg=MUTED, bg=BG).pack(
            anchor="w", pady=(0, self._s(8)))
        self.history_list = tk.Listbox(side, font=FONT, bg=PANEL, fg=TEXT, relief="flat", bd=0,
                                       highlightthickness=1, highlightbackground=LINE,
                                       selectbackground="#26395f", selectforeground="#ffffff",
                                       activestyle="none")
        self.history_list.pack(fill="both", expand=True)
        self.history_list.bind("<<ListboxSelect>>", self._on_history_select)
        history_btns = tk.Frame(side, bg=BG)
        history_btns.pack(fill="x", pady=(self._s(10), 0))
        self.delete_history_btn = self._button(history_btns, "删除所选", self._delete_history, danger=True)
        self.clear_history_btn = self._button(history_btns, "清空", self._clear_history, danger=True)
        self.delete_history_btn.pack(side="left")
        self.clear_history_btn.pack(side="left", padx=(self._s(8), 0))

        main = tk.Frame(body, bg=BG)
        main.pack(side="left", fill="both", expand=True)
        tree_frame = tk.Frame(main, bg=BG)
        tree_frame.pack(fill="both", expand=True)
        self.tree = ttk.Treeview(tree_frame, columns=[c[0] for c in COLUMNS], show="headings",
                                 style="Dark.Treeview", selectmode="browse")
        for key, title, width, anchor in COLUMNS:
            self.tree.heading(key, text=title)
            self.tree.column(key, width=self._s(width), minwidth=self._s(36),
                             anchor=anchor, stretch=True)
        self.tree.tag_configure("odd", background="#1a2132")
        self.tree.tag_configure("error", foreground=DANGER)
        scroll = ttk.Scrollbar(tree_frame, orient="vertical", command=self.tree.yview,
                               style="Dark.Vertical.TScrollbar")
        self.tree.configure(yscrollcommand=scroll.set)
        self.tree.pack(side="left", fill="both", expand=True)
        scroll.pack(side="right", fill="y")
        self.tree.bind("<Button-1>", self._begin_edit)
        self.tree.bind("<Configure>", lambda _event: self._position_active(), add="+")
        # 查询中的行：四根细边框叠在行边缘，颜色循环变化形成炫彩边框
        self.active_frames = [tk.Frame(self.tree, bg=ACCENT) for _ in range(4)]

        tk.Label(main, text="复制文案预览（单击游戏名或 UID 可修改，点“添加一行”加行）",
                 font=FONT_BOLD, fg=MUTED, bg=BG).pack(anchor="w", pady=(self._s(14), self._s(8)))
        self.preview = tk.Text(main, height=7, font=FONT, bg=PANEL, fg=TEXT, relief="flat", bd=0,
                               padx=self._s(12), pady=self._s(10), wrap="word",
                               highlightthickness=1, highlightbackground=LINE)
        self.preview.pack(fill="x")
        self.preview.configure(state="disabled")

    # 状态 ----------------------------------------------------------------
    def _set_status(self, text, error=False):
        self.status.configure(text=text, fg=DANGER if error else MUTED)

    def _update_buttons(self):
        idle = not self.busy
        has_errors = any(row.get("error") for row in self.rows.values())
        self.import_btn.configure(state="normal" if idle else "disabled")
        self.paste_btn.configure(state="normal" if idle else "disabled")
        self.text_btn.configure(state="normal" if idle else "disabled")
        self.start_btn.configure(state="normal" if idle and self._names() else "disabled")
        self.retry_btn.configure(state="normal" if idle and has_errors else "disabled")
        self.stop_btn.configure(state="normal" if self.busy else "disabled")
        self.copy_btn.configure(state="normal" if self.rows else "disabled")
        self.new_history_btn.configure(state="normal" if idle else "disabled")
        self.add_row_btn.configure(state="normal" if idle else "disabled")
        self.delete_history_btn.configure(state="normal" if idle else "disabled")
        self.clear_history_btn.configure(state="normal" if idle else "disabled")

    def _names(self):
        names = []
        for iid in self.tree.get_children():
            name = self.tree.set(iid, "name").strip()
            uid = self.tree.set(iid, "uid").strip()
            if name or uid.isdigit():
                names.append(name or uid)
        return names

    def _ordered_rows(self):
        return [self.rows[index] for index in sorted(self.rows)]

    def _snapshot_rows(self):
        """按表格导出：查完的用结果，没查到的以“未查询”占位，保证历史记录不丢行。"""
        rows = []
        for iid in self.tree.get_children():
            index = int(iid)
            name = self.tree.set(iid, "name").strip()
            uid = self.tree.set(iid, "uid").strip()
            if not name and not uid:
                continue
            row = self.rows.get(index)
            if row is None:
                row = self._failed(name or uid, "未查询", uid or None)
            rows.append(row)
        return rows

    def _set_preview(self, text):
        self.preview.configure(state="normal")
        self.preview.delete("1.0", "end")
        self.preview.insert("1.0", text)
        self.preview.configure(state="disabled")

    def _refresh_preview(self):
        rows = self._ordered_rows()
        self._set_preview(dakanu_api.build_share_text(rows, self.run_time) if rows else "")

    # 表格 ----------------------------------------------------------------
    def _row_values(self, index, row, status=None):
        if status is None:
            if row.get("error"):
                status = "查询失败"
            elif row.get("note"):
                status = "近似匹配"
            else:
                status = "已完成"
        if row.get("error") and not row.get("uid"):
            return (index + 1, row["name"], "", "", "", "", "", "", "", "", "", status)
        win_rate = row.get("win_rate")
        return (
            index + 1, row["name"], row.get("uid") or "", _text(row.get("level")),
            _text(row.get("kd")), _text(row.get("round_damage")), row.get("privacy") or "",
            row.get("best") or "", row.get("season_best") or "", _text(row.get("rounds")),
            f"{win_rate}%" if win_rate is not None else "-", status,
        )

    def _reset_slots(self, count):
        """准备好 count 行空位，名字和 UID 都能直接填。"""
        self.tree.delete(*self.tree.get_children())
        self.rows = {}
        self.versions = {}
        self.flash_tokens = {}
        self._set_active(None)
        for index in range(count):
            self.versions[index] = 0
            self.tree.insert("", "end", iid=str(index),
                             values=self._row_values(index, {"name": ""}, "空"),
                             tags=("odd",) if index % 2 else ())

    def _fill_table(self, names):
        self.tree.delete(*self.tree.get_children())
        self.rows = {}
        self.versions = {}
        self.flash_tokens = {}
        self._set_active(None)
        for index, name in enumerate(names):
            self.versions[index] = 0
            self.tree.insert("", "end", iid=str(index),
                             values=self._row_values(index, {"name": name}, "待查询"),
                             tags=("odd",) if index % 2 else ())

    def _update_row(self, index, row, status=None):
        tags = ["odd"] if index % 2 else []
        if row.get("error"):
            tags.append("error")
        self.tree.item(str(index), values=self._row_values(index, row, status), tags=tags)

    # 行动画 --------------------------------------------------------------
    def _base_tags(self, index):
        tags = ["odd"] if index % 2 else []
        row = self.rows.get(index)
        if row and row.get("error"):
            tags.append("error")
        return tuple(tags)

    def _flash_row(self, index):
        """行出现或名字变化时，让背景快速扫过一组颜色。"""
        token = self.flash_tokens.get(index, 0) + 1
        self.flash_tokens[index] = token
        tag = f"flash{index}"

        def step(frame):
            if self.flash_tokens.get(index) != token or not self.tree.exists(str(index)):
                return
            if frame >= len(FLASH_COLORS):
                self.tree.item(str(index), tags=self._base_tags(index))
                return
            self.tree.tag_configure(tag, background=FLASH_COLORS[frame])
            # 只保留 error 标签（只管前景色），避免和奇数行背景色抢优先级
            row = self.rows.get(index)
            tags = (tag, "error") if row and row.get("error") else (tag,)
            self.tree.item(str(index), tags=tags)
            self.after(65, step, frame + 1)

        step(0)

    def _set_active(self, index):
        self.active_index = index
        if index is None:
            for frame in self.active_frames:
                frame.place_forget()
            return
        if not self.active_ticking:
            self.active_ticking = True
            self._active_tick()

    def _active_tick(self):
        index = self.active_index
        if index is None or not self.active_frames:
            for frame in self.active_frames:
                frame.place_forget()
            self.active_ticking = False
            return
        self.active_phase = (self.active_phase + 1) % 360
        red, green, blue = colorsys.hsv_to_rgb(self.active_phase / 360.0, 0.75, 1.0)
        color = f"#{int(red * 255):02x}{int(green * 255):02x}{int(blue * 255):02x}"
        for frame in self.active_frames:
            frame.configure(bg=color)
        self._position_active()
        self.after(90, self._active_tick)

    def _position_active(self):
        if self.active_index is None or not self.active_frames:
            return
        iid = str(self.active_index)
        if not self.tree.exists(iid):
            for frame in self.active_frames:
                frame.place_forget()
            return
        bbox = self.tree.bbox(iid)
        if not bbox:
            for frame in self.active_frames:
                frame.place_forget()
            return
        _x, y, _width, height = bbox
        width = self.tree.winfo_width()
        edge = max(2, self._s(2))
        top, bottom, left, right = self.active_frames
        top.place(x=0, y=y, width=width, height=edge)
        bottom.place(x=0, y=y + height - edge, width=width, height=edge)
        left.place(x=0, y=y, width=edge, height=height)
        right.place(x=width - edge, y=y, width=edge, height=height)
        for frame in self.active_frames:
            frame.lift()

    def _begin_edit(self, event):
        if self.recognizing or self.tree.identify_region(event.x, event.y) != "cell":
            return
        iid = self.tree.identify_row(event.y)
        column = self.tree.identify_column(event.x)
        if not iid or column not in (NAME_COLUMN, UID_COLUMN):
            return
        if self.editor_commit is not None:
            self.editor_commit()
        bbox = self.tree.bbox(iid, column)
        if not bbox:
            return
        x, y, width, height = bbox
        key = "name" if column == NAME_COLUMN else "uid"
        editor = tk.Entry(self.tree, font=FONT, bg=CARD, fg=TEXT, insertbackground=TEXT,
                          relief="flat", bd=0,
                          justify="left" if key == "name" else "center")
        editor.insert(0, self.tree.set(iid, key))
        editor.select_range(0, "end")
        editor.place(x=x, y=y, width=width, height=height)
        editor.focus_set()

        def commit(_event=None):
            if not editor.winfo_exists():
                return
            value = editor.get().strip()
            self.editor_commit = None
            editor.destroy()
            index = int(iid)
            old = self.tree.set(iid, key)
            if value == old:
                return
            if key == "uid" and value and not value.isdigit():
                self.tree.set(iid, "status", "UID 需为数字")
                self._flash_row(index)
                return
            self.tree.set(iid, key, value)
            if key == "name":
                self.tree.set(iid, "uid", "")
            self._requeue_row(index)

        def cancel(_event=None):
            self.editor_commit = None
            editor.destroy()

        self.editor_commit = commit
        editor.bind("<Return>", commit)
        editor.bind("<FocusOut>", commit)
        editor.bind("<Escape>", cancel)
        # 不让 Treeview 的类绑定再把焦点抢回表格，否则输入会落到空处
        return "break"

    # 截图导入 ------------------------------------------------------------
    def _import_file(self):
        path = filedialog.askopenfilename(
            title="选择对战截图",
            filetypes=[("截图", "*.png *.jpg *.jpeg *.webp *.bmp"), ("所有文件", "*.*")],
        )
        if path:
            self._start_ocr(path)

    def _paste_image(self):
        content = ImageGrab.grabclipboard()
        if isinstance(content, list) and content:
            content = content[0]
        if isinstance(content, (Image.Image, str)):
            self._start_ocr(content)
        else:
            self._set_status("剪贴板里没有图片，请先截图（Win+Shift+S）后再粘贴", error=True)

    def _start_ocr(self, source):
        self.busy = True
        self.recognizing = True
        self._reset_slots(10)
        self.run_time = ""
        self.saved_this_run = False
        self._set_preview("")
        self._set_status("正在识别截图中：首次使用需要加载模型，约 30 秒，请稍候…")
        self._update_buttons()
        threading.Thread(target=self._ocr_job, args=(source,), daemon=True).start()

    def _ocr_job(self, source):
        try:
            names = recognizer.recognize(
                source,
                on_update=lambda names, index: self.events.put(("ocr_update", names, index)),
            )
            self.events.put(("ocr", names))
        except Exception as error:
            self.events.put(("ocr_error", str(error)))

    def _on_ocr_update(self, names, index):
        if not self.recognizing or not self.tree.exists(str(index)):
            return
        name = names[index]
        old = self.tree.set(str(index), "name")
        if name == old:
            return
        self.tree.set(str(index), "name", name)
        self.tree.set(str(index), "uid", "")
        self.tree.set(str(index), "status", "识别中…" if name else "空")
        if name:
            self._flash_row(index)
        found = sum(1 for iid in self.tree.get_children() if self.tree.set(iid, "name"))
        self._set_status(f"正在识别截图… 已识别 {found} 个玩家名")

    def _on_ocr(self, names):
        self.busy = False
        self.recognizing = False
        found = [name for name in names if name]
        if not found:
            self._set_status("没有从截图里识别到玩家名，请确认截图包含完整对战报告", error=True)
            self._update_buttons()
            return
        for iid in self.tree.get_children():
            if self.tree.set(iid, "name"):
                self.tree.set(iid, "status", "待查询")
        self._set_status(f"识别完成：{len(found)} 个玩家，正在自动开始查询…"
                         f"（可单击名字或 UID 修改）")
        self._update_buttons()
        self.after(300, self._start_query)

    def _apply_names(self, names):
        self.run_time = ""
        self.saved_this_run = False
        self._fill_table(names)
        self._set_preview("")
        self.after(300, self._start_query)
        self._update_buttons()

    # 从文字导入 ----------------------------------------------------------
    def _import_text(self):
        if self.busy:
            return
        dialog = tk.Toplevel(self)
        dialog.title("从文字导入")
        dialog.configure(bg=BG)
        dialog.transient(self)
        dialog.grab_set()
        dialog.geometry(f"{self._s(460)}x{self._s(400)}")
        dialog.minsize(self._s(360), self._s(260))
        dialog.resizable(True, True)
        tk.Label(dialog, text="每行一个游戏名或 UID，识别后可再修改", font=FONT,
                 fg=MUTED, bg=BG).pack(anchor="w", padx=self._s(16), pady=(self._s(14), self._s(8)))
        # 按钮先占住底部，Text 再撑满剩余空间，避免按钮被挤出窗口
        buttons = tk.Frame(dialog, bg=BG)
        buttons.pack(side="bottom", fill="x", padx=self._s(16), pady=self._s(12))
        text = tk.Text(dialog, font=FONT, bg=PANEL, fg=TEXT, insertbackground=TEXT, relief="flat",
                       bd=0, height=8, padx=self._s(10), pady=self._s(8), highlightthickness=1,
                       highlightbackground=LINE)
        text.pack(fill="both", expand=True, padx=self._s(16))
        text.focus_set()

        def commit(_=None):
            names = [line.strip() for line in text.get("1.0", "end").splitlines()]
            names = [name for name in names if name]
            dialog.destroy()
            if names:
                self._set_status(f"已导入 {len(names)} 个玩家，正在自动开始查询…")
                self._apply_names(names)

        self._button(buttons, "取消", dialog.destroy).pack(side="right")
        self._button(buttons, "导入并查询", commit, primary=True).pack(
            side="right", padx=(0, self._s(8)))
        dialog.bind("<Control-Return>", commit)
        dialog.bind("<Escape>", lambda _: dialog.destroy())

    # 新开查询 ------------------------------------------------------------
    def _new_history(self):
        if self.busy:
            return
        self.run_time = ""
        self.saved_this_run = False
        self._reset_slots(10)
        self._set_preview("")
        self._set_status("已新建一条空白查询，填写名字或 UID 后点“开始查询”")
        self._update_buttons()

    def _add_row(self):
        """在表格末尾追加一行空位，继续编号。"""
        if self.busy or self.recognizing:
            return
        children = self.tree.get_children()
        index = max((int(iid) for iid in children), default=-1) + 1
        self.versions[index] = 0
        self.tree.insert("", "end", iid=str(index),
                         values=self._row_values(index, {"name": ""}, "空"),
                         tags=("odd",) if index % 2 else ())
        self.tree.see(str(index))
        self._update_buttons()

    # 查询 ----------------------------------------------------------------
    def _start_query(self):
        if self.busy:
            return
        items = []
        for iid in self.tree.get_children():
            index = int(iid)
            name = self.tree.set(iid, "name").strip()
            uid = self.tree.set(iid, "uid").strip()
            if uid and not uid.isdigit():
                self.tree.set(iid, "status", "UID 需为数字")
                continue
            if name or uid:
                items.append((index, name, uid or None))
            else:
                self._update_row(index, {"name": ""}, "空")
        if not items:
            return
        self.rows = {}
        self.run_time = datetime.now().strftime("%Y-%m-%d %H:%M")
        self.saved_this_run = False
        self.done = 0
        self.total = 0
        self._set_preview("")
        for index, name, uid in items:
            self.versions[index] = self.versions.get(index, 0) + 1
            self._update_row(index, {"name": name, "uid": uid}, "排队中")
            self._enqueue(index, name, uid)
        self._set_status(f"开始查询 {self.total} 个玩家，每个 ID 间隔 {dakanu_api.ID_INTERVAL:.0f} 秒，"
                         f"失败自动重试 {len(RETRY_WAITS)} 次")
        self._update_buttons()

    def _enqueue(self, index, name, uid):
        if not self.busy:
            self.busy = True
            self.done = 0
            self.total = 0
        self.stop_event.clear()
        self.total += 1
        self.query_queue.put((index, name, uid, self.versions.get(index, 0)))
        self.title(f"dakanu 战绩查询 - 查询中 {self.done}/{self.total}")
        self._update_buttons()

    def _requeue_row(self, index):
        name = self.tree.set(str(index), "name").strip()
        uid = self.tree.set(str(index), "uid").strip()
        self.versions[index] = self.versions.get(index, 0) + 1
        self.rows.pop(index, None)
        if not name and not uid:
            self._update_row(index, {"name": ""}, "空")
            self._refresh_preview()
            self._update_buttons()
            return
        self._update_row(index, {"name": name, "uid": uid or None}, "排队中")
        if not self.run_time:
            self.run_time = datetime.now().strftime("%Y-%m-%d %H:%M")
        self.saved_this_run = False
        self._enqueue(index, name, uid or None)
        self._refresh_preview()
        self._set_status(f"「{name or uid}」已重新排队查询")

    def _retry_failed(self):
        failed = [index for index, row in self.rows.items() if row.get("error")]
        if not failed:
            return
        count = 0
        for index in sorted(failed):
            name = self.tree.set(str(index), "name").strip()
            uid = self.tree.set(str(index), "uid").strip()
            if not name and not uid.isdigit():
                continue
            self.versions[index] = self.versions.get(index, 0) + 1
            self.rows.pop(index, None)
            self._update_row(index, {"name": name, "uid": uid or None}, "排队中")
            self._enqueue(index, name, uid or None)
            count += 1
        if count:
            self._set_status(f"{count} 个失败项已重新排队")
            self.saved_this_run = False

    def _query_worker(self):
        client = dakanu_api.new_client()
        last_start = 0.0
        while True:
            item = self.query_queue.get()
            if item is None:
                return
            index, name, uid, version = item
            if version != self.versions.get(index):
                self.events.put(("idle",))
                continue
            while not self.stop_event.is_set():
                left = dakanu_api.ID_INTERVAL - (time.monotonic() - last_start)
                if left <= 0:
                    break
                self.events.put(("progress", index, f"等待 {math.ceil(left)} 秒", version))
                time.sleep(min(0.25, left))
            if self.stop_event.is_set():
                self.events.put(("inactive", index, version))
                self.events.put(("idle",))
                continue
            last_start = time.monotonic()
            self.events.put(("active", index, version))
            row = self._query_one(client, index, name, uid, version)
            if not self.stop_event.is_set():
                self.events.put(("row", index, row, version))
            self.events.put(("inactive", index, version))
            self.events.put(("idle",))

    def _query_one(self, client, index, name, uid, version):
        attempt = 0
        nickname = name or uid
        while True:
            try:
                if uid:
                    resolved, note = uid, None
                else:
                    resolved, note = dakanu_api.resolve_uid(client, name)
                data = dakanu_api.query_player(
                    client, resolved, nickname,
                    lambda text: self.events.put(("progress", index, text, version)),
                )
                return dakanu_api.to_row(name or nickname, data, note)
            except dakanu_api.QueryError as error:
                retryable, message = error.retryable, str(error)
            except dakanu_api.NetworkError as error:
                retryable, message = True, f"网络错误：{error}"
            except ValueError as error:  # 返回的不是 JSON（例如网关错误页）
                retryable, message = True, f"返回内容异常：{error}"
            if retryable and attempt < len(RETRY_WAITS) and not self.stop_event.is_set():
                wait = RETRY_WAITS[attempt]
                attempt += 1
                self.events.put(("progress", index,
                                 f"{message}，{wait} 秒后重试 {attempt}/{len(RETRY_WAITS)}", version))
                end = time.monotonic() + wait
                while time.monotonic() < end and not self.stop_event.is_set():
                    time.sleep(0.25)
                continue
            return self._failed(name or nickname, message, uid)

    @staticmethod
    def _failed(name, message, uid=None):
        return {"name": name, "uid": uid, "level": None, "kd": None, "round_damage": None,
                "rounds": None, "win_rate": None, "privacy": None, "best": None,
                "season_best": None, "note": None, "error": message}

    def _stop_query(self):
        if not self.busy:
            return
        self.stop_event.set()
        while True:
            try:
                index = self.query_queue.get_nowait()[0]
            except queue.Empty:
                break
            self.versions[index] = self.versions.get(index, 0) + 1
            if self.tree.exists(str(index)):
                self.tree.set(str(index), "status", "已停止")
        self._set_status("正在停止…已完成的结果会保留")
        self._update_buttons()
        if self.active_index is None:
            # 没有正在请求的行时，worker 阻塞在队列上不会再发 idle，这里主动收尾
            self.after(0, self._on_idle)

    def _on_progress(self, index, text, version):
        if version != self.versions.get(index):
            return
        if self.tree.exists(str(index)):
            self.tree.set(str(index), "status", text)
        self.title(f"dakanu 战绩查询 - 查询中 {self.done}/{self.total}")
        self._set_status(f"已完成 {self.done}/{self.total}，当前：{text}")

    def _on_active(self, index, version):
        if version != self.versions.get(index):
            return
        if self.tree.exists(str(index)):
            self.tree.set(str(index), "status", "查询中")
        self._set_active(index)

    def _on_inactive(self, index, version):
        if index == self.active_index:
            self._set_active(None)
        if version != self.versions.get(index):
            return
        if self.tree.exists(str(index)):
            status = self.tree.set(str(index), "status")
            if status.startswith("查询中") or status.startswith("等待"):
                self.tree.set(str(index), "status", "已停止" if self.stop_event.is_set() else "—")

    def _on_row(self, index, row, version):
        if version != self.versions.get(index):
            return
        self.rows[index] = row
        self.done += 1
        self._update_row(index, row)
        self._flash_row(index)
        if row.get("note"):
            self.tree.set(str(index), "status", "近似匹配")
        self.title(f"dakanu 战绩查询 - 查询中 {self.done}/{self.total}")
        self._refresh_preview()

    def _on_idle(self):
        if self.active_index is not None or not self.query_queue.empty() or not self.busy:
            return
        self.busy = False
        self.title("dakanu 战绩查询")
        snapshot = self._snapshot_rows()
        if snapshot:
            history.save_run(snapshot, self.run_time, replace=self.saved_this_run)
            self.saved_this_run = True
            self._reload_history()
        ok = sum(1 for row in self.rows.values() if not row.get("error"))
        failed = len(self.rows) - ok
        hint = "，可点“重试失败项”" if failed else ""
        self._set_status(f"查询结束：成功 {ok} 条，失败 {failed} 条{hint}；结果已保存到历史记录")
        self._update_buttons()

    # 复制与历史 ----------------------------------------------------------
    def _copy_text(self):
        rows = self._ordered_rows()
        if not rows:
            return
        self.clipboard_clear()
        self.clipboard_append(dakanu_api.build_share_text(rows, self.run_time))
        self._set_status("文案已复制到剪贴板")

    def _reload_history(self):
        self.entries = history.load()
        self.history_list.delete(0, "end")
        for entry in self.entries:
            ok = sum(1 for row in entry["rows"] if not row.get("error"))
            self.history_list.insert("end", f"{entry['time']}   {ok}/{len(entry['rows'])} 成功")
        self._update_buttons()

    def _on_history_select(self, _):
        selection = self.history_list.curselection()
        if not selection or self.busy:
            return
        entry = self.entries[selection[0]]
        self.run_time = entry["time"]
        self.saved_this_run = True
        self.tree.delete(*self.tree.get_children())
        self.rows = {}
        self.versions = {}
        self._set_active(None)
        for index, row in enumerate(entry["rows"]):
            self.rows[index] = row
            self.versions[index] = 0
            self.tree.insert("", "end", iid=str(index))
            self._update_row(index, row)
        self._refresh_preview()
        self._set_status(f"已载入历史记录：{entry['time']}")
        self._update_buttons()

    def _delete_history(self):
        selection = self.history_list.curselection()
        if not selection:
            return
        entries = history.load()
        del entries[selection[0]]
        history.save(entries)
        self._reload_history()

    def _clear_history(self):
        if messagebox.askyesno("清空历史", "确定清空全部查询历史吗？"):
            history.save([])
            self._reload_history()

    # 事件轮询 ------------------------------------------------------------
    def _poll(self):
        try:
            while True:
                event = self.events.get_nowait()
                kind = event[0]
                if kind == "ocr":
                    self._on_ocr(event[1])
                elif kind == "ocr_update":
                    self._on_ocr_update(event[1], event[2])
                elif kind == "ocr_error":
                    self.busy = False
                    self.recognizing = False
                    self._set_status(f"识别失败：{event[1]}（可重新导入截图再试）", error=True)
                    self._update_buttons()
                elif kind == "progress":
                    self._on_progress(event[1], event[2], event[3])
                elif kind == "active":
                    self._on_active(event[1], event[2])
                elif kind == "inactive":
                    self._on_inactive(event[1], event[2])
                elif kind == "row":
                    self._on_row(event[1], event[2], event[3])
                elif kind == "idle":
                    self._on_idle()
        except queue.Empty:
            pass
        self.after(100, self._poll)

    def _on_close(self):
        self.stop_event.set()
        self.destroy()


def main():
    setup_dpi()
    App().mainloop()


if __name__ == "__main__":
    main()
