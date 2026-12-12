"""KLBQ赛前分析：对战截图 → 玩家 dakanu 战绩查询（PySide6 界面）。"""
import colorsys
import ctypes
import json
import math
import queue
import subprocess
import sys
import threading
import time
from datetime import datetime
from pathlib import Path

from PIL import Image, ImageGrab
from PySide6.QtCore import (
    QByteArray, QEvent, QObject, QRect, QSize, Qt, QTimer, QUrl, Signal,
)
from PySide6.QtGui import (
    QBrush, QColor, QDesktopServices, QFont, QGuiApplication, QIcon, QKeySequence,
    QPainter, QPen, QPixmap, QShortcut,
)
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QCheckBox, QDialog, QFileDialog, QFrame,
    QHBoxLayout, QHeaderView, QLabel, QLineEdit, QListWidget, QMainWindow,
    QMenu, QMessageBox, QPlainTextEdit, QPushButton, QSizeGrip, QSizePolicy,
    QSplitter, QStyledItemDelegate, QSystemTrayIcon, QTableWidget, QTableWidgetItem,
    QVBoxLayout, QWidget,
)

import backdrop
import cursor_theme
import dakanu_api
import history
import llm_analysis
import llm_ocr
import query_cache
import recognizer
import settings
import sounds
import storage
import theme
from appinfo import APP_NAME, DAKANU_URL, GITHUB_URL, VERSION
from settings_dialog import SettingsDialog
from theme_widgets import ThemeSwitch, play_veil

COLUMNS = [
    ("#", 34, "c"),
    ("游戏名", 100, "l"),
    ("UID", 84, "c"),
    ("等级", 44, "c"),
    ("当前段位", 128, "c"),
    ("KD", 44, "c"),
    ("爆头率", 62, "c"),
    ("回合伤害", 64, "c"),
    ("隐私保护", 64, "c"),
    ("最高段位", 110, "c"),
    ("本赛季最高", 96, "c"),
    ("最常用英雄", 106, "l"),
    ("场次", 44, "c"),
    ("胜率", 58, "c"),
    ("状态", 90, "c"),
]
NAME_COL = 1
UID_COL = 2
LEVEL_COL = 3
RANK_COL = 4
DAMAGE_COL = 7
PRIVACY_COL = 8
BEST_COL = 9
SEASON_COL = 10
WINRATE_COL = 13
STATUS_COL = 14
# 段位文字按段位高低上色，这三列取 row 里的对应字段
TIER_KEYS = {RANK_COL: "current_rank", BEST_COL: "best", SEASON_COL: "season_best"}
RETRY_WAITS = (1,)  # 单个玩家失败后的自动重试间隔，长度即重试次数
QUERY_WORKERS = 2  # 同时查询的玩家数；开始间隔仍由 ID_INTERVAL 全局限制
ID_SYMBOLS = ("丶", "丨", "丿", "乀", "乁", "ヽ", "ヾ", "卩", "阝", "灬", "I")


def _text(value):
    return "-" if value is None else str(value)


def resource_path(name):
    base = getattr(sys, "_MEIPASS", None)
    root = Path(base) if base else Path(__file__).resolve().parent
    return str(root / name)


class Bridge(QObject):
    """把后台线程的事件转发回界面线程。"""
    ocr_update = Signal(list, int, int)
    ocr_done = Signal(list, int)
    ocr_error = Signal(str, int)
    progress = Signal(int, str, int)
    active = Signal(int, int)
    inactive = Signal(int, int)
    row_done = Signal(int, object, int)
    idle = Signal(int)
    analysis_done = Signal(str, int)
    analysis_error = Signal(str, int)
    web_progress = Signal(str)
    web_done = Signal(bool)
    web_ready = Signal()
    web_shown = Signal(bool)
    web_exit = Signal()


class _HeaderView(QHeaderView):
    """显示列宽拖动光标，提示表头分隔线可以拖动。"""

    def __init__(self, parent=None):
        super().__init__(Qt.Orientation.Horizontal, parent)
        self.setMouseTracking(True)
        self.viewport().setMouseTracking(True)

    def mouseMoveEvent(self, event):
        x = int(event.position().x())
        near_edge = False
        for col in range(self.count()):
            boundary = self.sectionViewportPosition(col) + self.sectionSize(col)
            if abs(x - boundary) <= 5:
                near_edge = True
                break
        self.viewport().setCursor(
            Qt.CursorShape.SplitHCursor if near_edge else Qt.CursorShape.ArrowCursor)
        super().mouseMoveEvent(event)

    def leaveEvent(self, event):
        self.viewport().unsetCursor()
        super().leaveEvent(event)


class _TitleBar(QWidget):
    """无边框窗口的标题区：拖动移动，双击最大化/还原。"""

    def __init__(self, window):
        super().__init__()
        self._window = window

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            handle = self._window.windowHandle()
            if handle is not None and handle.startSystemMove():
                event.accept()
                return
        super().mousePressEvent(event)

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._window._toggle_maximize()
            event.accept()
            return
        super().mouseDoubleClickEvent(event)


class _WindowButton(QPushButton):
    """自绘的最小化 / 最大化 / 还原 / 关闭按钮，线条比字符图标更整齐。"""

    def __init__(self, glyph, tip, callback, pal, kind="win"):
        super().__init__("")
        self.glyph = glyph
        self.pal = pal
        self.hovered = False
        self.setProperty("kind", kind)
        self.setFixedSize(34, 26)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setCursor(cursor_theme.hand())
        self.setToolTip(tip)
        self.clicked.connect(callback)

    def set_glyph(self, glyph, tip):
        self.glyph = glyph
        self.setToolTip(tip)
        self.update()

    def set_palette(self, pal):
        self.pal = pal
        self.update()

    def enterEvent(self, event):
        self.hovered = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event):
        self.hovered = False
        self.update()
        super().leaveEvent(event)

    def _color(self):
        if self.hovered and self.property("kind") == "winClose":
            return QColor("#FFFFFF")
        return QColor(self.pal["title"] if self.hovered else self.pal["text_dim"])

    def paintEvent(self, event):
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        pen = QPen(self._color())
        pen.setWidthF(1.2)
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        cx, cy = self.width() / 2, self.height() / 2
        if self.glyph == "min":
            painter.drawLine(int(cx - 5), int(cy + 0.5), int(cx + 5), int(cy + 0.5))
        elif self.glyph == "max":
            painter.drawRect(int(cx - 4.5), int(cy - 4.5), 9, 9)
        elif self.glyph == "restore":
            # 后窗只画右上两条边，前窗画完整方框，和 Windows 的还原图标一致
            painter.drawLine(int(cx - 2.5), int(cy - 4.5), int(cx + 4.5), int(cy - 4.5))
            painter.drawLine(int(cx + 4.5), int(cy - 4.5), int(cx + 4.5), int(cy + 2.5))
            painter.drawRect(int(cx - 4.5), int(cy - 2.5), 7, 7)
        else:  # close
            painter.drawLine(int(cx - 4.5), int(cy - 4.5), int(cx + 4.5), int(cy + 4.5))
            painter.drawLine(int(cx + 4.5), int(cy - 4.5), int(cx - 4.5), int(cy + 4.5))
        painter.end()


class _Table(QTableWidget):
    """按住 Shift 滚轮时左右滚动，方便在窗口化时看右侧的列。"""

    def wheelEvent(self, event):
        if event.modifiers() & Qt.KeyboardModifier.ShiftModifier:
            bar = self.horizontalScrollBar()
            delta = event.angleDelta().y() or event.angleDelta().x()
            if not delta:
                delta = int(event.pixelDelta().y() or event.pixelDelta().x())
            bar.setValue(bar.value() - delta)
            event.accept()
            return
        super().wheelEvent(event)


def _team_legend(tooltip):
    """表格标题旁的图例：两枚色块 + 文字，颜色和行首色条一致。"""
    row = QHBoxLayout()
    row.setContentsMargins(0, 0, 0, 0)
    row.setSpacing(6)
    for position, (name, text) in enumerate((("legendTop", "上方队伍"),
                                              ("legendBottom", "下方队伍"))):
        if position:
            row.addSpacing(4)
        swatch = QLabel()
        swatch.setObjectName(name)
        swatch.setFixedSize(4, 12)
        label = QLabel(text)
        label.setObjectName("legend")
        label.setToolTip(tooltip)
        row.addWidget(swatch)
        row.addWidget(label)
    return row


class _TeamBarDelegate(QStyledItemDelegate):
    """在行首画一条队伍色条：1-5 行蓝，6-10 行红，不用靠底色也能分清上下两队。"""

    def __init__(self, window):
        super().__init__(window)
        self._window = window

    def paint(self, painter, option, index):
        super().paint(painter, option, index)
        pal = self._window.p
        color = QColor(pal["team_top_bar"] if index.row() < 5 else pal["team_bottom_bar"])
        painter.fillRect(QRect(option.rect.left() + 1, option.rect.top() + 5,
                               3, option.rect.height() - 10), color)


class _RootWidget(QWidget):
    """负责无边框窗口的边缘缩放，以及标题栏上方空余区域的拖动。"""

    RESIZE_MARGIN = 6
    TOP_DRAG_HEIGHT = 16

    def __init__(self, window):
        super().__init__()
        self._window = window
        self.setObjectName("root")
        self.setMouseTracking(True)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)
        self._backdrop = None  # (模糊度, 加暗程度)，由主窗口设置

    def set_backdrop(self, blur, dim):
        """设置背景图的模糊度和加暗程度；None 表示不画背景图。"""
        self._backdrop = None if blur is None else (blur, dim)
        self.update()

    def paintEvent(self, event):
        if self._backdrop is not None:
            backdrop.paint(self, *self._backdrop)
        super().paintEvent(event)

    def _edges_at(self, pos):
        if self._window.isMaximized():
            return Qt.Edge(0)
        edges = Qt.Edge(0)
        if pos.x() <= self.RESIZE_MARGIN:
            edges |= Qt.Edge.LeftEdge
        elif pos.x() >= self.width() - self.RESIZE_MARGIN:
            edges |= Qt.Edge.RightEdge
        if pos.y() <= self.RESIZE_MARGIN:
            edges |= Qt.Edge.TopEdge
        elif pos.y() >= self.height() - self.RESIZE_MARGIN:
            edges |= Qt.Edge.BottomEdge
        return edges

    @staticmethod
    def _cursor_for(edges):
        left = bool(edges & Qt.Edge.LeftEdge)
        right = bool(edges & Qt.Edge.RightEdge)
        top = bool(edges & Qt.Edge.TopEdge)
        bottom = bool(edges & Qt.Edge.BottomEdge)
        if (left and top) or (right and bottom):
            return Qt.CursorShape.SizeFDiagCursor
        if (right and top) or (left and bottom):
            return Qt.CursorShape.SizeBDiagCursor
        if left or right:
            return Qt.CursorShape.SizeHorCursor
        if top or bottom:
            return Qt.CursorShape.SizeVerCursor
        return None

    def mouseMoveEvent(self, event):
        cursor = self._cursor_for(self._edges_at(event.position().toPoint()))
        if cursor is None:
            self.unsetCursor()
        else:
            self.setCursor(cursor)
        super().mouseMoveEvent(event)

    def leaveEvent(self, event):
        self.unsetCursor()
        super().leaveEvent(event)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            pos = event.position().toPoint()
            edges = self._edges_at(pos)
            handle = self._window.windowHandle()
            if edges and handle is not None and handle.startSystemResize(edges):
                event.accept()
                return
            if pos.y() <= self.TOP_DRAG_HEIGHT and handle is not None and handle.startSystemMove():
                event.accept()
                return
        super().mousePressEvent(event)

    def mouseDoubleClickEvent(self, event):
        pos = event.position().toPoint()
        if (event.button() == Qt.MouseButton.LeftButton
                and pos.y() <= self.TOP_DRAG_HEIGHT and not self._edges_at(pos)):
            self._window._toggle_maximize()
            event.accept()
            return
        super().mouseDoubleClickEvent(event)


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(APP_NAME)
        self.setWindowIcon(QIcon(resource_path("DakanuQuery.ico")))
        self.setWindowFlags(self.windowFlags() | Qt.WindowType.FramelessWindowHint)
        self.busy = False
        self.recognizing = False
        self.rows = {}  # 表格行号 -> 查询结果
        self.versions = {}  # 表格行号 -> 编辑版本，旧查询结果据此丢弃
        self.pending = 0  # 已入队但还没完成（或还没被丢弃）的条目数
        self.stop_event = threading.Event()
        self.run_id = 0
        self.query_queue = queue.Queue()
        self.total = 0
        self.done = 0
        self.cache_hits = 0
        self.saved_this_run = False
        self.draft_active = False
        self.run_success = 0
        self.retried_this_run = False
        self.run_indexes = set()  # 本轮实际查询过的行号，自动重试只覆盖这些行
        self.keep_rows = {}  # 行号 -> (版本, 旧数据)，重查失败时拿它顶回，不让空白覆盖缓存
        self.web_process = None  # 常驻的内置浏览器子进程
        self.web_ready = False
        self.web_visible = False
        self._retry_only = None  # 浏览器刷新完成后要重排的范围
        self.run_time = ""
        self.entries = []
        self.cell_cache = {}
        self.flash_tokens = {}
        self.active_indices = set()
        self.active_versions = {}
        self.active_frames = {}
        self.active_phase = 0
        self.stat_frames = {}
        self.stat_phase = 0
        self._updating = False
        self.ocr_token = 0
        self.analyzing = False
        self.analysis_token = 0
        self.analysis_summary = ""
        config = settings.load()
        recognizer.set_custom_fixes(config.get("ocr_fixes"))
        self.minimize_to_tray = config["minimize_to_tray"]
        self.success_sound = config["success_sound"]
        self.theme_mode = config["theme_mode"]
        self.accent = config["accent"]
        self.background_blur = config["background_blur"]
        self.background_dim = config["background_dim"]
        self.p = theme.palette(self.theme_mode, self.accent)
        self._quitting = False
        self.tray = None
        self.tray_menu = None
        self.tray_hint_shown = False
        self.refreshing = False  # 内置浏览器正在刷新失败项

        self.bridge = Bridge()
        self.bridge.ocr_update.connect(self._on_ocr_update)
        self.bridge.ocr_done.connect(self._on_ocr)
        self.bridge.ocr_error.connect(self._on_ocr_error)
        self.bridge.progress.connect(self._on_progress)
        self.bridge.active.connect(self._on_active)
        self.bridge.inactive.connect(self._on_inactive)
        self.bridge.row_done.connect(self._on_row)
        self.bridge.idle.connect(self._on_idle)
        self.bridge.analysis_done.connect(self._on_analysis)
        self.bridge.analysis_error.connect(self._on_analysis_error)
        self.bridge.web_progress.connect(self._on_web_progress)
        self.bridge.web_done.connect(self._on_web_done)
        self.bridge.web_ready.connect(self._on_web_ready)
        self.bridge.web_shown.connect(self._on_web_shown)
        self.bridge.web_exit.connect(self._on_web_exit)

        self.stat_timer = QTimer(self)
        self.stat_timer.setInterval(90)
        self.stat_timer.timeout.connect(self._stat_tick)

        # 界面状态的持久化：勾选和列宽一变就防抖存盘，退出时再整体存一次
        self._layout_ready = False
        self._fitting = False
        self._layout_save_timer = QTimer(self)
        self._layout_save_timer.setSingleShot(True)
        self._layout_save_timer.setInterval(500)
        self._layout_save_timer.timeout.connect(self._flush_layout_save)

        self._build()
        self.apply_theme()
        self._reset_slots(10)
        self._reload_history()
        self._update_buttons()
        self._fit_to_screen()
        self._apply_saved_layout(config.get("layout") or {})
        for _key, box in self._persist_checks():
            box.toggled.connect(self._schedule_layout_save)
        self.table.horizontalHeader().sectionResized.connect(self._on_section_resized)
        self._layout_ready = True
        self._setup_tray()
        hints = QGuiApplication.styleHints()
        if hasattr(hints, "colorSchemeChanged"):
            hints.colorSchemeChanged.connect(self._system_scheme_changed)

        self.active_timer = QTimer(self)
        self.active_timer.setInterval(90)
        self.active_timer.timeout.connect(self._active_tick)
        self._start_lock = threading.Lock()
        self._next_start = 0.0

        for _ in range(QUERY_WORKERS):
            threading.Thread(target=self._query_worker, daemon=True).start()

    # 界面搭建 ------------------------------------------------------------
    def _button(self, text, kind=None):
        button = QPushButton(text)
        if kind:
            button.setProperty("kind", kind)
        button.setCursor(cursor_theme.hand())
        return button

    def _window_button(self, glyph, tip, callback, kind="win"):
        return _WindowButton(glyph, tip, callback, self.p, kind)

    @staticmethod
    def _divider():
        """工具栏里的竖向分隔线。"""
        line = QFrame()
        line.setObjectName("toolbarDivider")
        line.setFrameShape(QFrame.Shape.VLine)
        line.setFixedWidth(1)
        line.setFixedHeight(22)
        return line

    def _build(self):
        root = _RootWidget(self)
        self.root = root
        self.setCentralWidget(root)
        outer = QVBoxLayout(root)
        outer.setContentsMargins(24, 16, 24, 14)
        outer.setSpacing(12)

        # 顶部：图标 + 标题 + 导入 / 开始查询；同时作为无边框窗口的拖动区
        self.header = _TitleBar(self)
        header = QHBoxLayout(self.header)
        header.setContentsMargins(0, 0, 0, 0)
        header.setSpacing(14)
        badge = QFrame()
        badge.setObjectName("iconBadge")
        badge.setFixedSize(52, 52)
        badge.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        badge_layout = QHBoxLayout(badge)
        badge_layout.setContentsMargins(0, 0, 0, 0)
        icon = QLabel()
        pixmap = QIcon(resource_path("DakanuQuery.ico")).pixmap(96, 96)
        if not pixmap.isNull():
            icon.setPixmap(pixmap.scaled(36, 36, Qt.AspectRatioMode.KeepAspectRatio,
                                         Qt.TransformationMode.SmoothTransformation))
        icon.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        badge_layout.addWidget(icon, 0, Qt.AlignmentFlag.AlignCenter)
        titles = QVBoxLayout()
        titles.setSpacing(3)
        title = QLabel(APP_NAME)
        title.setObjectName("title")
        title.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        desc = QLabel("识别《卡拉彼丘》对战截图，查询 dakanu 排位数据")
        desc.setObjectName("desc")
        desc.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        titles.addWidget(title)
        titles.addWidget(desc)
        header.addWidget(badge)
        header.addLayout(titles)

        # 内置浏览器入口放在标题右侧，属于「看数据」而不是「查数据」
        self.web_btn = self._button("内置浏览器", "chip")
        self.web_btn.setIcon(theme.tinted_icon(resource_path("globe.png"), self.p["link"]))
        self.web_btn.setIconSize(QSize(15, 15))
        self.web_btn.setToolTip(
            "打开常驻的内置浏览器（dakanu.cn），再点一次切回查询界面；浏览器不会自己关掉")
        self.web_btn.clicked.connect(self._toggle_web)
        header.addSpacing(4)
        header.addWidget(self.web_btn)
        header.addStretch(1)

        self.auto_parse_box = QCheckBox("导入后自动解析")
        self.auto_parse_box.setToolTip(
            "勾选后，导入截图或粘贴截图识别完成就直接开始查询，不用再点“开始查询”")
        self.import_btn = self._button("导入截图")
        self.paste_btn = self._button("粘贴截图")
        self.text_btn = self._button("粘贴名单")
        self.start_btn = self._button("开始查询", "primary")
        self.llm_box = QCheckBox("LLM 识别")
        self.llm_box.setToolTip(
            f"勾选后使用 LLM 识别（{settings.load()['model']}）")
        check_icon = resource_path("check.png")
        if Path(check_icon).exists():
            check_style = 'QCheckBox::indicator:checked { image: url("%s"); }' % (
                check_icon.replace("\\", "/"))
            self.llm_box.setStyleSheet(check_style)
            self.auto_parse_box.setStyleSheet(check_style)
        self.theme_switch = ThemeSwitch()
        self.theme_switch.set_mode(self.theme_mode)
        header.addWidget(self.auto_parse_box)
        for button in (self.import_btn, self.paste_btn, self.text_btn):
            header.addWidget(button)
        header.addWidget(self.llm_box)
        header.addWidget(self.start_btn)
        header.addWidget(self._divider())
        header.addWidget(self.theme_switch)
        # 设置放在右上角，和窗口按钮一组
        self.settings_btn = self._button("", "icon")
        self.settings_btn.setFixedSize(34, 30)
        self.settings_btn.setIcon(theme.tinted_icon(resource_path("gear.png"), self.p["text_dim"]))
        self.settings_btn.setIconSize(QSize(18, 18))
        self.settings_btn.setToolTip("设置：外观、通用、LLM 识别与关于")
        self.settings_btn.clicked.connect(self._open_settings)
        header.addWidget(self.settings_btn)
        self.min_btn = self._window_button("min", "最小化", self.showMinimized)
        self.max_btn = self._window_button("max", "最大化", self._toggle_maximize)
        self.close_btn = self._window_button(
            "close", "关闭", self.close, kind="winClose")
        header.addSpacing(2)
        header.addWidget(self.min_btn)
        header.addWidget(self.max_btn)
        header.addWidget(self.close_btn)
        self.import_btn.clicked.connect(self._import_file)
        self.paste_btn.clicked.connect(self._paste_image)
        self.text_btn.clicked.connect(self._import_text)
        self.start_btn.clicked.connect(self._start_query)
        self.theme_switch.modeChanged.connect(self._on_theme_switch)
        outer.addWidget(self.header)

        body = QSplitter(Qt.Orientation.Horizontal)
        body.setObjectName("bodySplit")
        body.setChildrenCollapsible(False)
        body.setHandleWidth(10)
        history_card = self._history_card()
        body.addWidget(history_card)

        main = QWidget()
        main.setObjectName("mainPane")
        main_layout = QVBoxLayout(main)
        main_layout.setContentsMargins(0, 0, 0, 0)
        main_layout.setSpacing(0)
        self.main_split = QSplitter(Qt.Orientation.Vertical)
        self.main_split.setObjectName("mainSplit")
        self.main_split.setChildrenCollapsible(False)
        self.main_split.setHandleWidth(10)
        self.table_card = self._table_card()
        self.main_split.addWidget(self.table_card)

        lower = QWidget()
        lower.setObjectName("lowerPane")
        lower.setMinimumHeight(150)
        lower_layout = QVBoxLayout(lower)
        lower_layout.setContentsMargins(0, 8, 0, 0)
        lower_layout.setSpacing(10)
        actions = QHBoxLayout()
        actions.setSpacing(8)
        failure_hint = QLabel("查询失败大概率是该账号在 dakanu 网站暂时查询失败，换个低峰期重试即可")
        failure_hint.setObjectName("hint")
        failure_hint.setToolTip("查询失败大概率是该账号的网站查询失败，换低峰期查询即可")
        failure_hint.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Preferred)
        actions.addWidget(failure_hint)
        actions.addStretch(1)
        self.requery_btn = self._button("申请刷新选中")
        self.requery_btn.setToolTip(
            "请求服务器刷新选中的行（可按住 Ctrl 多选）；查询中也可以继续选择其他行，"
            "最多同时查询 2 个")
        self.query_btn = self._button("仅查询选中")
        self.query_btn.setToolTip(
            "只查询选中的行（可按住 Ctrl 多选），命中 12 小时缓存时直接用缓存")
        self.retry_btn = self._button("重试失败项")
        self.retry_btn.setToolTip(
            "先用内置浏览器在 dakanu.cn 搜一遍失败项和缓存超过 3 天的行，"
            "让网站把战绩刷出来，再重新查询；重查失败时保留原有数据")
        self.stop_btn = self._button("停止", "danger")
        self.requery_btn.clicked.connect(self._requery_selected)
        self.query_btn.clicked.connect(self._query_selected)
        self.retry_btn.clicked.connect(self._on_retry_clicked)
        self.stop_btn.clicked.connect(self._stop_query)
        actions.addWidget(self.query_btn)
        actions.addWidget(self.requery_btn)
        actions.addWidget(self.retry_btn)
        actions.addWidget(self.stop_btn)
        self.table.itemSelectionChanged.connect(self._update_buttons)
        lower_layout.addLayout(actions)
        self.preview_card = self._preview_card()
        lower_layout.addWidget(self.preview_card, 1)
        self.main_split.addWidget(lower)
        self.main_split.setStretchFactor(0, 3)
        self.main_split.setStretchFactor(1, 1)
        main_layout.addWidget(self.main_split, 1)
        body.addWidget(main)
        body.setStretchFactor(0, 0)
        body.setStretchFactor(1, 1)
        body.setSizes([252, 1000])
        self.main_split.setSizes([520, 300])
        self.body_split = body
        outer.addWidget(body, 1)
        outer.addWidget(self._footer())

    def _history_card(self):
        card = QFrame()
        card.setObjectName("card")
        card.setMinimumWidth(180)
        card.setMaximumWidth(460)
        layout = QVBoxLayout(card)
        layout.setContentsMargins(16, 16, 16, 14)
        layout.setSpacing(10)
        title = QLabel("查询历史")
        title.setObjectName("section")
        self.new_btn = self._button("＋  新开查询")
        self.new_btn.clicked.connect(self._new_query)
        self.history_list = QListWidget()
        self.history_list.currentRowChanged.connect(self._on_history_select)
        self.open_dir_btn = self._button("打开存储目录", "ghost")
        self.open_dir_btn.clicked.connect(self._open_data_folder)
        buttons = QHBoxLayout()
        buttons.setSpacing(8)
        self.delete_history_btn = self._button("删除所选", "danger")
        self.clear_history_btn = self._button("清空", "danger")
        self.delete_history_btn.clicked.connect(self._delete_history)
        self.clear_history_btn.clicked.connect(self._clear_history)
        buttons.addWidget(self.delete_history_btn)
        buttons.addWidget(self.clear_history_btn)
        layout.addWidget(title)
        layout.addWidget(self.new_btn)
        layout.addWidget(self.history_list, 1)
        layout.addWidget(self.open_dir_btn)
        layout.addLayout(buttons)
        return card

    def _table_card(self):
        card = QFrame()
        card.setObjectName("card")
        card.setMinimumHeight(220)
        layout = QVBoxLayout(card)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(10)
        head = QHBoxLayout()
        head.setSpacing(10)
        title = QLabel("对战名单")
        title.setObjectName("section")
        hint = QLabel("排位爆破数据 · 单击游戏名或 UID 可修改 · Ctrl 多选 · 拖动列分隔线调整列宽")
        hint.setObjectName("hint")
        head.addWidget(title)
        head.addLayout(_team_legend(
            "行首色条标出队伍：1-5 行是上方队伍，6-10 行是下方队伍"))
        head.addStretch(1)
        head.addWidget(hint)
        layout.addLayout(head)

        self.table = _Table(0, len(COLUMNS))
        # 色条只画在行首那一列，其余列保持默认绘制
        self.table.setItemDelegateForColumn(0, _TeamBarDelegate(self))
        self.table.setHorizontalHeader(_HeaderView(self.table))
        self.table.setHorizontalHeaderLabels([column[0] for column in COLUMNS])
        self.table.setShowGrid(False)
        self.table.setAlternatingRowColors(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.table.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.table.setCornerButtonEnabled(False)
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(32)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        header.setStretchLastSection(False)
        header.setMinimumSectionSize(40)
        header.setDefaultAlignment(Qt.AlignmentFlag.AlignCenter)
        header.setHighlightSections(False)
        header.setFixedHeight(34)
        for col, (label, width, _align) in enumerate(COLUMNS):
            self.table.setColumnWidth(col, width)
            header_item = self.table.horizontalHeaderItem(col)
            header_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            if label in ("KD", "爆头率", "回合伤害", "场次", "胜率"):
                tooltip = f"{label}：本赛季排位爆破"
            elif label == "当前段位":
                tooltip = "当前段位；超弦/奇点显示分数和全服排名"
            elif label == "最常用英雄":
                tooltip = "按场次统计的最常用英雄"
            else:
                tooltip = label
            header_item.setToolTip(tooltip)
        self.table.cellClicked.connect(self._on_cell_clicked)
        self.table.itemChanged.connect(self._on_item_changed)
        self.table.verticalScrollBar().valueChanged.connect(self._position_active)
        self.table.horizontalScrollBar().valueChanged.connect(self._position_active)
        self._windowed_widths = None
        self._fit_pending = False
        layout.addWidget(self.table, 1)

        self.add_btn = QPushButton("＋  添加一行")
        self.add_btn.setObjectName("addRow")
        self.add_btn.setCursor(cursor_theme.hand())
        self.add_btn.clicked.connect(self._add_row)
        layout.addWidget(self.add_btn)

        return card

    def _preview_card(self):
        card = QFrame()
        card.setObjectName("card")
        layout = QVBoxLayout(card)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(8)

        split = QSplitter(Qt.Orientation.Horizontal, card)
        split.setObjectName("analysisSplit")
        split.setHandleWidth(10)
        split.setChildrenCollapsible(False)

        left = QWidget()
        left_layout = QVBoxLayout(left)
        left_layout.setContentsMargins(0, 0, 0, 0)
        left_layout.setSpacing(6)
        head = QHBoxLayout()
        title = QLabel("复制文案预览")
        title.setObjectName("section")
        self.copy_btn = self._button("复制文案", "ghost")
        self.copy_btn.clicked.connect(self._copy_text)
        head.addWidget(title)
        head.addStretch(1)
        head.addWidget(self.copy_btn)
        left_layout.addLayout(head)
        symbols = QHBoxLayout()
        symbols.setSpacing(4)
        symbol_hint = QLabel("常用 ID 符号（点击插入）")
        symbol_hint.setObjectName("hint")
        symbols.addWidget(symbol_hint)
        self.symbol_buttons = []
        for symbol in ID_SYMBOLS:
            button = self._button(symbol, "symbol")
            button.setFixedSize(30, 26)
            button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            button.setToolTip(f"插入「{symbol}」到正在编辑的游戏名")
            button.clicked.connect(
                lambda _=False, value=symbol: self._insert_id_symbol(value))
            symbols.addWidget(button)
            self.symbol_buttons.append(button)
        symbols.addStretch(1)
        left_layout.addLayout(symbols)
        self.preview = QPlainTextEdit()
        self.preview.setReadOnly(True)
        self.preview.setMinimumHeight(64)
        self.preview.setPlaceholderText("查询完成后，这里会生成可以一键复制的战绩文案")
        left_layout.addWidget(self.preview, 1)

        right = QWidget()
        right_layout = QVBoxLayout(right)
        right_layout.setContentsMargins(0, 0, 0, 0)
        right_layout.setSpacing(6)
        ahead = QHBoxLayout()
        atitle = QLabel("LLM 胜率分析")
        atitle.setObjectName("section")
        self.analyze_btn = self._button("智能分析")
        self.analyze_btn.setToolTip(
            "把上下两队已查询到的数据交给 LLM，人数不对等时先去掉数据少的人再估算胜率")
        self.analyze_btn.clicked.connect(self._start_analysis)
        self.copy_analysis_btn = self._button("复制分析", "ghost")
        self.copy_analysis_btn.clicked.connect(self._copy_analysis)
        ahead.addWidget(atitle)
        ahead.addStretch(1)
        ahead.addWidget(self.copy_analysis_btn)
        ahead.addWidget(self.analyze_btn)
        right_layout.addLayout(ahead)
        self.analysis = QPlainTextEdit()
        self.analysis.setReadOnly(True)
        self.analysis.setMinimumHeight(64)
        self.analysis.setPlaceholderText(
            "查询完成后点“智能分析”，这里会给出双方胜率和建议")
        right_layout.addWidget(self.analysis, 1)

        split.addWidget(left)
        split.addWidget(right)
        split.setStretchFactor(0, 3)
        split.setStretchFactor(1, 2)
        split.setSizes([620, 380])
        self.analysis_split = split
        layout.addWidget(split, 1)
        return card

    def _footer(self):
        footer = QFrame()
        footer.setObjectName("footer")
        footer.setFixedHeight(40)
        layout = QHBoxLayout(footer)
        layout.setContentsMargins(16, 0, 12, 0)
        layout.setSpacing(8)
        self.dot = QLabel()
        self.dot.setFixedSize(8, 8)
        self.status_label = QLabel("准备就绪：导入截图，或直接填写游戏名 / UID")
        self.status_label.setObjectName("footerStatus")
        self.status_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.credit_label = QLabel("数据来自 dakanu.cn，感谢其公开接口")
        self.credit_label.setObjectName("credit")
        self.dakanu_btn = self._button("dakanu.cn", "link")
        self.dakanu_btn.setIcon(theme.tinted_icon(resource_path("globe.png"), self.p["link"]))
        self.dakanu_btn.setIconSize(QSize(14, 14))
        self.dakanu_btn.clicked.connect(lambda: self._open_url(DAKANU_URL))
        self.github_btn = self._button("", "icon")
        self.github_btn.setFixedSize(28, 28)
        self.github_btn.setIcon(theme.tinted_icon(resource_path("github.png"), self.p["text_dim"]))
        self.github_btn.setIconSize(QSize(18, 18))
        self.github_btn.setToolTip("GitHub 开源仓库")
        self.github_btn.clicked.connect(lambda: self._open_url(GITHUB_URL))
        version = QLabel(VERSION)
        version.setObjectName("version")
        layout.addWidget(self.dot)
        layout.addWidget(self.status_label, 1)
        layout.addWidget(self.credit_label)
        layout.addWidget(self.dakanu_btn)
        layout.addWidget(self.github_btn)
        layout.addWidget(version)
        self.size_grip = QSizeGrip(footer)
        self.size_grip.setFixedSize(14, 14)
        layout.addWidget(self.size_grip)
        self._set_status("准备就绪：导入截图，或直接填写游戏名 / UID")
        return footer

    def _fit_to_screen(self):
        screen = QApplication.primaryScreen().availableGeometry()
        width = min(1480, max(980, screen.width() - 40))
        height = min(820, max(680, screen.height() - 80))
        self.setMinimumSize(min(1100, width), min(700, height))
        self.resize(width, height)
        self.move(screen.x() + (screen.width() - width) // 2,
                  screen.y() + (screen.height() - height) // 2)

    def _apply_saved_layout(self, layout):
        """恢复上次退出时的窗口大小、位置、分隔条、列宽和勾选状态。"""
        geometry = layout.get("window")
        if geometry:
            x, y, width, height = geometry
            screen = QApplication.primaryScreen().availableGeometry()
            # 位置落在屏幕外（比如拔掉副屏）时只恢复大小
            visible = any(screen_rect.intersects(QRect(x, y, width, height))
                          for screen_rect in
                          [s.availableGeometry() for s in QApplication.screens()])
            if visible:
                self.setGeometry(x, y, width, height)
            else:
                self.resize(width, height)
        body = layout.get("body")
        if body and hasattr(self, "body_split"):
            self.body_split.setSizes(body)
        main = layout.get("main")
        if main and hasattr(self, "main_split"):
            self.main_split.setSizes(main)
        analysis = layout.get("analysis")
        if analysis and hasattr(self, "analysis_split"):
            self.analysis_split.setSizes(analysis)
        columns = layout.get("columns")
        if (columns and hasattr(self, "table")
                and len(columns) == self.table.columnCount()):
            header = self.table.horizontalHeader()
            for col, width in enumerate(columns):
                if width >= header.minimumSectionSize():
                    self.table.setColumnWidth(col, width)
        checks = layout.get("checks")
        if isinstance(checks, dict):
            for key, box in self._persist_checks():
                if isinstance(checks.get(key), bool):
                    box.setChecked(checks[key])
        if layout.get("maximized"):
            self.showMaximized()

    def _persist_checks(self):
        """主页上需要记住勾选状态的复选框：(配置键, 控件)。"""
        pairs = (("auto_parse", "auto_parse_box"), ("llm", "llm_box"))
        return [(key, getattr(self, attr)) for key, attr in pairs
                if hasattr(self, attr)]

    def _current_layout(self):
        layout = {"maximized": self.isMaximized()}
        geometry = self.normalGeometry() if self.isMaximized() else self.geometry()
        layout["window"] = [geometry.x(), geometry.y(),
                            geometry.width(), geometry.height()]
        if hasattr(self, "body_split"):
            layout["body"] = self.body_split.sizes()
        if hasattr(self, "main_split"):
            layout["main"] = self.main_split.sizes()
        if hasattr(self, "analysis_split"):
            layout["analysis"] = self.analysis_split.sizes()
        if hasattr(self, "table") and self.table.columnCount():
            # 最大化时列宽是按比例铺开的，存窗口化下的基准宽度
            widths = self._windowed_widths or [
                self.table.columnWidth(col) for col in range(self.table.columnCount())]
            layout["columns"] = [int(width) for width in widths]
        layout["checks"] = {key: box.isChecked() for key, box in self._persist_checks()}
        return layout

    def _schedule_layout_save(self, *_args):
        """勾选或列宽变了：稍等一下再存，避免拖动时频繁写盘。"""
        if not getattr(self, "_layout_ready", False):
            return
        self._layout_save_timer.start()

    def _flush_layout_save(self):
        if getattr(self, "_layout_ready", False):
            self._save_layout()

    def _on_section_resized(self, index, old_size, new_size):
        """手动拖动列宽后记下来；最大化时把比例变化同步回窗口化基准。"""
        if getattr(self, "_fitting", False) or not old_size or not new_size:
            return
        widths = getattr(self, "_windowed_widths", None)
        if widths and 0 <= index < len(widths):
            floor = self.table.horizontalHeader().minimumSectionSize()
            widths[index] = max(floor, int(widths[index] * new_size / old_size))
        self._schedule_layout_save()

    def _save_layout(self):
        config = settings.load()
        config["layout"] = self._current_layout()
        try:
            settings.save(config)
        except OSError:
            pass

    def _toggle_maximize(self):
        if self.isMaximized():
            self.showNormal()
        else:
            self.showMaximized()
        QTimer.singleShot(0, self._update_max_button)

    def _update_max_button(self):
        if hasattr(self, "max_btn"):
            maximized = self.isMaximized()
            self.max_btn.set_glyph("restore" if maximized else "max",
                                   "还原" if maximized else "最大化")
        self._schedule_column_fit()

    def _schedule_column_fit(self):
        if not getattr(self, "_fit_pending", True):
            self._fit_pending = True
            QTimer.singleShot(0, self._fit_columns)

    def _fit_columns(self):
        """最大化时把各列按原比例铺满表格宽度，还原时恢复原来的列宽。"""
        self._fit_pending = False
        if not hasattr(self, "table") or self.table.columnCount() == 0:
            return
        header = self.table.horizontalHeader()
        self._fitting = True  # 程序自己改列宽，不要当成手动拖动
        try:
            if self.isMaximized() or self.isFullScreen():
                if self._windowed_widths is None:
                    self._windowed_widths = [
                        self.table.columnWidth(col) for col in range(self.table.columnCount())]
                widths = self._windowed_widths
                total = sum(widths)
                viewport = self.table.viewport().width()
                if total <= 0 or viewport <= total:
                    return
                extra = viewport - total
                scaled = [width + int(extra * width / total) for width in widths]
                scaled[-1] += viewport - sum(scaled)
                for col, width in enumerate(scaled):
                    header.resizeSection(col, width)
            elif self._windowed_widths is not None:
                for col, width in enumerate(self._windowed_widths):
                    header.resizeSection(col, width)
                self._windowed_widths = None
        finally:
            self._fitting = False

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._schedule_column_fit()

    # 状态 ----------------------------------------------------------------
    def _set_status(self, text, error=False):
        self.status_label.setText(text)
        if error:
            dot_color = self.p["danger"]
            self.status_label.setStyleSheet(f"color: {self.p['danger']};")
        else:
            dot_color = self.p["accent"] if (self.busy or self.recognizing) else self.p["success"]
            self.status_label.setStyleSheet(f"color: {self.p['status_text']};")
        self.dot.setStyleSheet(f"background: {dot_color}; border-radius: 4px;")

    def _update_buttons(self):
        idle = not self.busy and not self.refreshing
        names = self._names()
        has_errors = any(self._needs_recheck(row) for row in self.rows.values())
        self.import_btn.setEnabled(idle)
        self.paste_btn.setEnabled(idle)
        self.text_btn.setEnabled(idle)
        self.start_btn.setEnabled(idle and bool(names))
        self.requery_btn.setEnabled(
            not self.recognizing and bool(self._selected_indexes()))
        self.query_btn.setEnabled(
            not self.recognizing and bool(self._selected_indexes()))
        self.retry_btn.setEnabled(idle and has_errors)
        self.web_btn.setText("切回查询界面" if self.web_visible else "内置浏览器")
        self.stop_btn.setEnabled(self.busy)
        self.copy_btn.setEnabled(bool(self.rows))
        self.analyze_btn.setEnabled(
            idle and not self.recognizing and not self.analyzing and self._analysis_ready())
        self.copy_analysis_btn.setEnabled(bool(self.analysis.toPlainText().strip()))
        self.new_btn.setEnabled(idle)
        self.add_btn.setEnabled(idle)
        self.delete_history_btn.setEnabled(idle)
        self.clear_history_btn.setEnabled(idle)
        # 符号按钮在查询中也要能点：改名不分查询状态，只有截图识别时才不能改
        for button in getattr(self, "symbol_buttons", []):
            button.setEnabled(not self.recognizing)
        self.llm_box.setEnabled(not self.recognizing)

    def _notice_title(self):
        if self.busy:
            self.setWindowTitle(f"{APP_NAME} - 查询中 {self.done}/{self.total}")
        else:
            self.setWindowTitle(APP_NAME)

    # 表格内容 ------------------------------------------------------------
    def _row_values(self, index, row, status=None):
        if status is None:
            if row.get("error"):
                status = "查询失败"
            elif row.get("warning"):
                status = "更新未完成"
            elif row.get("no_ranked"):
                status = "无排位数据"
            elif row.get("note"):
                status = "同名已选" if row["note"].startswith("同名") else "近似匹配"
            elif row.get("cache_hit"):
                status = dakanu_api.cache_status_text(row.get("cache_at"))
            else:
                status = "已完成"
        win_rate = row.get("win_rate")
        headshot = row.get("headshot")
        return [
            str(index + 1),
            row.get("name") or "",
            row.get("uid") or "",
            _text(row.get("level")),
            row.get("current_rank") or "-",
            _text(row.get("kd")),
            f"{headshot}%" if headshot is not None else "-",
            _text(row.get("round_damage")),
            row.get("privacy") or "",
            row.get("best") or "",
            row.get("season_best") or "",
            row.get("hero") or "",
            _text(row.get("rounds")),
            f"{win_rate}%" if win_rate is not None else "-",
            status,
        ]

    def _editing_cell(self):
        """正在编辑的单元格 (行, 列)，没有在编辑时返回 None。"""
        editor = self._table_editor()
        if editor is None:
            return None
        index = self.table.currentIndex()
        if index.isValid():
            return index.row(), index.column()
        return None

    def _set_row(self, index, row, status=None):
        values = self._row_values(index, row, status)
        team = QBrush(QColor(self._team_color(index)))
        editing = self._editing_cell()
        self._updating = True
        try:
            for col, text in enumerate(values):
                item = self.table.item(index, col)
                if item is None:
                    item = QTableWidgetItem()
                    self.table.setItem(index, col, item)
                # 这一格正在编辑时整格跳过：改它的任何数据都会让 Qt 关掉编辑器，
                # 正在输入的名字就丢了。行底色在编辑期间不变，等提交时再统一重绘。
                if editing == (index, col):
                    continue
                item.setText(text)
                item.setBackground(team)
                if col in (NAME_COL, UID_COL):
                    item.setFlags(Qt.ItemFlag.ItemIsSelectable | Qt.ItemFlag.ItemIsEnabled
                                  | Qt.ItemFlag.ItemIsEditable)
                else:
                    item.setFlags(Qt.ItemFlag.ItemIsSelectable | Qt.ItemFlag.ItemIsEnabled)
                if col == NAME_COL:
                    item.setTextAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
                else:
                    item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                if col == STATUS_COL:
                    tips = [row.get("warning") or "", row.get("note") or "",
                            dakanu_api.cache_detail_text(row.get("cache_at")) or ""]
                    if row.get("incomplete"):
                        tips.append("网站资料暂时不完整，最常用英雄按已有对局统计，可能偏少")
                    item.setToolTip("\n".join(tip for tip in tips if tip))
                item.setForeground(QBrush(QColor(self._text_color(col, row, values[STATUS_COL]))))
        finally:
            self._updating = False
        self.cell_cache[(index, NAME_COL)] = self._cell_text(index, NAME_COL)
        self.cell_cache[(index, UID_COL)] = self._cell_text(index, UID_COL)
        if hasattr(self, "stat_timer"):
            self._refresh_stat_highlights()

    def _status_color(self, status):
        if status == "已完成":
            return self.p["success"]
        if status in ("近似匹配", "更新未完成", "无排位数据", "同名已选"):
            return self.p["warn"]
        if status == "查询失败":
            return self.p["danger"]
        if status.startswith("缓存"):
            return self.p["accent"]
        if status.startswith(("查询中", "等待", "排队中", "识别中")):
            return self.p["accent"]
        return self.p["text_dim"]

    def _text_color(self, col, row, status):
        if col == 0:
            return self.p["text_dim"]
        if row.get("error"):
            return self.p["danger"]
        if col == STATUS_COL:
            return self._status_color(status)
        if col in TIER_KEYS:
            return theme.tier_color(self.p, row.get(TIER_KEYS[col]) or "")
        return self.p["text"]

    def _set_cell(self, index, col, text):
        item = self.table.item(index, col)
        if item is None:
            return
        self._updating = True
        try:
            item.setText(str(text))
        finally:
            self._updating = False
        if col in (NAME_COL, UID_COL):
            self.cell_cache[(index, col)] = str(text).strip()

    def _set_status_cell(self, index, text, error=False):
        item = self.table.item(index, STATUS_COL)
        if item is None:
            return
        self._updating = True
        try:
            item.setText(text)
        finally:
            self._updating = False
        row = self.rows.get(index) or {}
        color = self.p["danger"] if (error or row.get("error")) else self._status_color(text)
        item.setForeground(QBrush(QColor(color)))

    def _cell_text(self, index, col):
        item = self.table.item(index, col)
        return item.text().strip() if item is not None else ""

    def _reset_slots(self, count):
        """准备好 count 行空位，名字和 UID 都能直接填。"""
        self._set_active(None)
        self.table.setRowCount(0)
        self._clear_stat_highlights()
        self._clear_analysis()
        self.rows = {}
        self.versions = {}
        self.keep_rows = {}
        self.cell_cache = {}
        self.flash_tokens = {}
        self.table.setRowCount(count)
        for index in range(count):
            self.versions[index] = 0
            self._set_row(index, {"name": ""}, "空")

    def _fill_table(self, names):
        self._set_active(None)
        self.table.setRowCount(0)
        self._clear_stat_highlights()
        self._clear_analysis()
        self.rows = {}
        self.versions = {}
        self.keep_rows = {}
        self.cell_cache = {}
        self.flash_tokens = {}
        self.table.setRowCount(len(names))
        for index, name in enumerate(names):
            self.versions[index] = 0
            self._set_row(index, {"name": name}, "待查询")

    def _selected_indexes(self):
        """当前选中的行（Ctrl / Shift 可多选），只保留填了名字或 UID 的行。"""
        indexes = []
        for item in self.table.selectionModel().selectedRows():
            index = item.row()
            if self._cell_text(index, NAME_COL) or self._cell_text(index, UID_COL):
                indexes.append(index)
        if not indexes:
            index = self.table.currentRow()
            if index >= 0 and (self._cell_text(index, NAME_COL)
                               or self._cell_text(index, UID_COL)):
                indexes.append(index)
        return sorted(indexes)

    def _names(self):
        names = []
        for index in range(self.table.rowCount()):
            name = self._cell_text(index, NAME_COL)
            uid = self._cell_text(index, UID_COL)
            if name or uid.isdigit():
                names.append(name or uid)
        return names

    def _ordered_rows(self):
        return [self.rows[index] for index in sorted(self.rows)]

    def _snapshot_rows(self):
        """按表格导出：查完的用结果，没查到的以“未查询”占位，保证历史记录不丢行。"""
        rows = []
        for index in range(self.table.rowCount()):
            name = self._cell_text(index, NAME_COL)
            uid = self._cell_text(index, UID_COL)
            if not name and not uid:
                continue
            row = self.rows.get(index)
            if row is None:
                row = self._failed(name or uid, "未查询", uid or None)
            rows.append(row)
        return rows

    def _refresh_preview(self):
        rows = self._ordered_rows()
        self.preview.setPlainText(dakanu_api.build_share_text(rows, self.run_time) if rows else "")

    # 行动画 --------------------------------------------------------------
    def _flash_row(self, index):
        """行出现或名字变化时，让背景快速扫过一组颜色。"""
        if index >= self.table.rowCount():
            return
        token = self.flash_tokens.get(index, 0) + 1
        self.flash_tokens[index] = token

        def step(frame):
            if self.flash_tokens.get(index) != token or index >= self.table.rowCount():
                return
            if frame >= len(self.p["flash"]):
                self._restore_row(index)
                return
            color = QBrush(QColor(self.p["flash"][frame]))
            editing = self._editing_cell()
            for col in range(len(COLUMNS)):
                if editing == (index, col):
                    continue  # 改正在编辑的格子会关掉编辑器，输入就丢了
                item = self.table.item(index, col)
                if item is not None:
                    item.setBackground(color)
            QTimer.singleShot(65, lambda: step(frame + 1))

        step(0)

    def _team_color(self, index):
        """1-5 行是上方队伍，6-10 行是下方队伍，两队底色不同。"""
        return self.p["team_top"] if index < 5 else self.p["team_bottom"]

    def _restore_row(self, index):
        team = QBrush(QColor(self._team_color(index)))
        editing = self._editing_cell()
        for col in range(len(COLUMNS)):
            if editing == (index, col):
                continue
            item = self.table.item(index, col)
            if item is not None:
                item.setBackground(team)

    def _clear_active(self):
        for frame in self.active_frames.values():
            frame.hide()
            frame.deleteLater()
        self.active_frames.clear()
        self.active_indices.clear()
        self.active_versions.clear()
        if hasattr(self, "active_timer"):
            self.active_timer.stop()

    def _set_active(self, index):
        self._clear_active()
        if index is not None:
            self._add_active(index, self.versions.get(index, 0))

    def _add_active(self, index, version):
        if index >= self.table.rowCount():
            return
        self.active_indices.add(index)
        self.active_versions[index] = version
        frame = self.active_frames.get(index)
        if frame is None:
            frame = QFrame(self.table.viewport())
            frame.setObjectName("activeRow")
            frame.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
            self.active_frames[index] = frame
        self._position_active()
        frame.show()
        frame.raise_()
        if not self.active_timer.isActive():
            self.active_timer.start()

    def _remove_active(self, index, version=None):
        if version is not None and self.active_versions.get(index) != version:
            return
        self.active_indices.discard(index)
        self.active_versions.pop(index, None)
        frame = self.active_frames.pop(index, None)
        if frame is not None:
            frame.hide()
            frame.deleteLater()
        if not self.active_indices and hasattr(self, "active_timer"):
            self.active_timer.stop()
        else:
            self._position_active()

    def _active_tick(self):
        if not self.active_indices:
            self.active_timer.stop()
            for frame in self.active_frames.values():
                frame.hide()
            return
        self.active_phase = (self.active_phase + 12) % 360
        red, green, blue = colorsys.hsv_to_rgb(self.active_phase / 360.0, 0.75, 1.0)
        color = f"#{int(red * 255):02x}{int(green * 255):02x}{int(blue * 255):02x}"
        for frame in self.active_frames.values():
            frame.setStyleSheet(
                f"QFrame#activeRow {{ border: 2px solid {color}; border-radius: 6px;"
                f" background: transparent; }}")
        self._position_active()

    def _position_active(self, *_):
        for index, frame in list(self.active_frames.items()):
            if index >= self.table.rowCount():
                frame.hide()
                continue
            item = self.table.item(index, 0)
            if item is None:
                frame.hide()
                continue
            rect = self.table.visualItemRect(item)
            viewport = self.table.viewport()
            if not rect.isValid() or rect.bottom() < 0 or rect.top() > viewport.height():
                frame.hide()
                continue
            frame.setGeometry(0, rect.top(), max(0, viewport.width() - 1), rect.height())
            frame.show()
            frame.raise_()

    def _clear_stat_highlights(self):
        for frame in self.stat_frames.values():
            frame.hide()
            frame.deleteLater()
        self.stat_frames.clear()
        self.stat_timer.stop()

    def _refresh_stat_highlights(self):
        self._clear_stat_highlights()
        winners = {}

        def add(index, col, tip):
            key = (index, col)
            if key in winners:
                winners[key] += "；" + tip
            else:
                winners[key] = tip

        editing = self._editing_cell()
        for index in range(self.table.rowCount()):
            for col in (LEVEL_COL, UID_COL, DAMAGE_COL, PRIVACY_COL, WINRATE_COL):
                if editing == (index, col):
                    continue  # 改正在编辑的格子会关掉编辑器，输入就丢了
                item = self.table.item(index, col)
                if item is not None:
                    item.setToolTip("")

        uid_best = None
        for index in range(self.table.rowCount()):
            text = self._cell_text(index, UID_COL)
            if text.isdigit():
                value = int(text)
                if uid_best is None or value > uid_best[0]:
                    uid_best = (value, index)
        if uid_best is not None:
            add(uid_best[1], UID_COL, "UID 最大")

        level_best = None
        damage_best = None
        winrate_best = None
        for index, row in self.rows.items():
            if not row or row.get("error") or index >= self.table.rowCount():
                continue
            level = row.get("level")
            if isinstance(level, (int, float)) and (level_best is None or level < level_best[0]):
                level_best = (level, index)
            damage = row.get("round_damage")
            if isinstance(damage, (int, float)) and (damage_best is None or damage > damage_best[0]):
                damage_best = (damage, index)
            win_rate = row.get("win_rate")
            if isinstance(win_rate, (int, float)) and (
                    winrate_best is None or win_rate > winrate_best[0]):
                winrate_best = (win_rate, index)
            if row.get("privacy") == "是":
                add(index, PRIVACY_COL, "开启隐私保护")
        if level_best is not None:
            add(level_best[1], LEVEL_COL, "等级最低")
        if damage_best is not None:
            add(damage_best[1], DAMAGE_COL, "回合伤害最高")
        if winrate_best is not None:
            add(winrate_best[1], WINRATE_COL, "胜率最高")

        for (index, col), tip in winners.items():
            item = self.table.item(index, col)
            if item is None:
                continue
            item.setToolTip(tip)
            frame = QFrame(self.table.viewport())
            frame.setObjectName("statCell")
            frame.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
            self.stat_frames[(index, col)] = frame
        if self.stat_frames:
            self.stat_timer.start()
            self._stat_tick()
        self._position_stat_highlights()

    def _stat_tick(self):
        if not self.stat_frames:
            self.stat_timer.stop()
            return
        self.stat_phase = (self.stat_phase + 12) % 360
        for (index, col), frame in list(self.stat_frames.items()):
            hue = (self.stat_phase + col * 19) % 360
            red, green, blue = colorsys.hsv_to_rgb(hue / 360.0, 0.8, 1.0)
            color = f"#{int(red * 255):02x}{int(green * 255):02x}{int(blue * 255):02x}"
            frame.setStyleSheet(
                f"QFrame#statCell {{ border: 2px solid {color}; border-radius: 4px;"
                f" background: transparent; }}")
        self._position_stat_highlights()

    def _position_stat_highlights(self, *_):
        viewport = self.table.viewport()
        for (index, col), frame in list(self.stat_frames.items()):
            if index >= self.table.rowCount():
                frame.hide()
                continue
            item = self.table.item(index, col)
            if item is None:
                frame.hide()
                continue
            rect = self.table.visualItemRect(item)
            if (not rect.isValid() or rect.bottom() < 0 or rect.top() > viewport.height()
                    or rect.right() < 0 or rect.left() > viewport.width()):
                frame.hide()
                continue
            frame.setGeometry(rect.adjusted(1, 1, -1, -1))
            frame.show()
            frame.raise_()

    # 单元格编辑 ----------------------------------------------------------
    def _on_cell_clicked(self, row, col):
        if self.recognizing or col not in (NAME_COL, UID_COL):
            return
        # 按住 Ctrl / Shift 时用于多选，不进入编辑
        if QApplication.keyboardModifiers() & (
                Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier):
            return
        # 记下正在编辑的格子，后面重绘表格时要跳过它
        self.table.setCurrentCell(row, col)
        self.table.edit(self.table.model().index(row, col))
        QTimer.singleShot(0, self._select_editor_text)

    @staticmethod
    def _select_editor_text():
        widget = QApplication.focusWidget()
        if isinstance(widget, QLineEdit):
            widget.selectAll()

    def _table_editor(self):
        widget = QApplication.focusWidget()
        if isinstance(widget, QLineEdit) and self.table.isAncestorOf(widget):
            return widget
        return None

    def _insert_id_symbol(self, symbol):
        if self.recognizing:
            return
        editor = self._table_editor()
        if editor is not None:
            if self.table.currentColumn() == UID_COL:
                self._set_status("UID 只能填数字，符号请插入游戏名", error=True)
                return
            editor.insert(symbol)
            return
        index = self.table.currentRow()
        if index < 0:
            self._set_status("请先选中一行，再点击符号", error=True)
            return
        self.table.setFocus()
        self.table.setCurrentCell(index, NAME_COL)
        self.table.edit(self.table.model().index(index, NAME_COL))
        QTimer.singleShot(0, lambda: self._insert_at_editor_end(symbol))

    def _insert_at_editor_end(self, symbol):
        editor = self._table_editor()
        if editor is None:
            return
        editor.deselect()
        editor.setCursorPosition(len(editor.text()))
        editor.insert(symbol)

    def _on_item_changed(self, item):
        if self._updating or self.recognizing:
            return
        row, col = item.row(), item.column()
        if col not in (NAME_COL, UID_COL):
            return
        key = "name" if col == NAME_COL else "uid"
        value = item.text().strip()
        old = self.cell_cache.get((row, col), "")
        if value == old:
            if item.text() != old:
                self._set_cell(row, col, old)
            return
        if key == "uid" and value and not value.isdigit():
            self._set_cell(row, col, old)
            self._set_status_cell(row, "UID 非法", error=True)
            self._flash_row(row)
            self._set_status("UID 需为数字", error=True)
            return
        self.cell_cache[(row, col)] = value
        if item.text() != value:
            self._set_cell(row, col, value)
        name = value if key == "name" else self._cell_text(row, NAME_COL)
        uid = value if key == "uid" else self._cell_text(row, UID_COL)
        if key == "name":
            uid = ""
            self._set_cell(row, UID_COL, "")
        self.versions[row] = self.versions.get(row, 0) + 1
        self.rows.pop(row, None)
        self.keep_rows.pop(row, None)
        self._remove_active(row)
        if not name and not uid:
            self._set_row(row, {"name": ""}, "空")
            self._set_status("已清空该行")
        else:
            self._set_row(row, {"name": name, "uid": uid or None}, "待查询")
            self._set_status(f"已修改「{name or uid}」，可点“仅查询选中”查询该行，"
                             f"或点“开始查询”")
        self._refresh_preview()
        self._update_buttons()

    # 截图导入 ------------------------------------------------------------
    def _import_file(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "选择对战截图", "",
            "截图 (*.png *.jpg *.jpeg *.webp *.bmp);;所有文件 (*.*)")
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
        if self.busy:
            return
        self.busy = True
        self.recognizing = True
        self.ocr_token += 1
        token = self.ocr_token
        self._reset_slots(10)
        self.run_time = ""
        self.saved_this_run = False
        self.preview.clear()
        if self.llm_box.isChecked():
            self._set_status(f"正在调用 LLM 识别截图（{settings.load()['model']}）…")
            target = self._llm_job
        else:
            self._set_status("正在识别截图中：首次使用需要加载模型，约 30 秒，请稍候…")
            target = self._ocr_job
        self._notice_title()
        self._update_buttons()
        threading.Thread(target=target, args=(source, token), daemon=True).start()

    def _ocr_job(self, source, token):
        try:
            names = recognizer.recognize(
                source,
                on_update=lambda names, index: self.bridge.ocr_update.emit(names, index, token),
            )
            self.bridge.ocr_done.emit(names, token)
        except Exception as error:
            self.bridge.ocr_error.emit(str(error), token)

    def _llm_job(self, source, token):
        try:
            self.bridge.ocr_done.emit(llm_ocr.recognize(source), token)
        except Exception as error:
            self.bridge.ocr_error.emit(str(error), token)

    def _on_ocr_update(self, names, index, token):
        if token != self.ocr_token or not self.recognizing or index >= self.table.rowCount():
            return
        name = names[index]
        if name == self._cell_text(index, NAME_COL):
            return
        self._set_cell(index, NAME_COL, name)
        self._set_cell(index, UID_COL, "")
        self._set_status_cell(index, "识别中…" if name else "空")
        if name:
            self._flash_row(index)
        found = sum(1 for i in range(self.table.rowCount()) if self._cell_text(i, NAME_COL))
        self._set_status(f"正在识别截图… 已识别 {found} 个玩家名")

    def _on_ocr(self, names, token):
        if token != self.ocr_token:
            return
        self.busy = False
        self.recognizing = False
        found = [name for name in names if name]
        if not found:
            self._set_status("没有从截图里识别到玩家名，请确认截图包含完整对战报告", error=True)
            self._notice_title()
            self._update_buttons()
            return
        for index in range(self.table.rowCount()):
            name = names[index] if index < len(names) else ""
            if name and self._cell_text(index, NAME_COL) != name:
                self._set_cell(index, NAME_COL, name)
                self._set_cell(index, UID_COL, "")
                self._flash_row(index)
            if self._cell_text(index, NAME_COL):
                self._set_status_cell(index, "待查询")
        self._set_status(f"识别完成：{len(found)} 个玩家，请检查并修改识别错误的名称，"
                         f"确认后点“开始查询”")
        self._notice_title()
        self._update_buttons()
        if self.auto_parse_box.isChecked():
            self._start_query()

    def _on_ocr_error(self, message, token):
        if token != self.ocr_token:
            return
        self.busy = False
        self.recognizing = False
        self._set_status(f"识别失败：{message}（可重新导入截图再试）", error=True)
        self._notice_title()
        self._update_buttons()

    def _apply_names(self, names):
        self.run_time = ""
        self.saved_this_run = False
        self._fill_table(names)
        self.preview.clear()
        self._set_status(f"已导入 {len(names)} 个玩家，请检查并修改识别错误的名称，"
                         f"确认后点“开始查询”")
        self._update_buttons()

    # 从文字导入 ----------------------------------------------------------
    def _import_text(self):
        if self.busy:
            return
        dialog = QDialog(self)
        dialog.setWindowTitle("从文字导入")
        dialog.setModal(True)
        dialog.setMinimumSize(380, 300)
        layout = QVBoxLayout(dialog)
        layout.setContentsMargins(20, 18, 20, 16)
        layout.setSpacing(12)
        hint = QLabel("每行一个游戏名或 UID；导入后请核对名称，确认后点“开始查询”")
        hint.setObjectName("hint")
        edit = QPlainTextEdit()
        edit.setPlaceholderText("例如：\n明雨MY\n8477265")
        buttons = QHBoxLayout()
        buttons.addStretch(1)
        cancel = self._button("取消")
        confirm = self._button("导入名单", "primary")
        buttons.addWidget(cancel)
        buttons.addWidget(confirm)
        layout.addWidget(hint)
        layout.addWidget(edit, 1)
        layout.addLayout(buttons)

        def commit():
            names = [line.strip() for line in edit.toPlainText().splitlines() if line.strip()]
            if not names:
                return
            dialog.accept()
            self._apply_names(names)

        cancel.clicked.connect(dialog.reject)
        confirm.clicked.connect(commit)
        shortcut = QShortcut(QKeySequence("Ctrl+Return"), dialog)
        shortcut.activated.connect(commit)
        dialog.resize(480, 400)
        theme.apply_titlebar(dialog, self.p)
        edit.setFocus()
        dialog.exec()

    # 新开与加行 ----------------------------------------------------------
    def _new_query(self):
        if self.busy:
            return
        self.run_time = datetime.now().strftime("%Y-%m-%d %H:%M")
        self.saved_this_run = True
        self.draft_active = True
        self.run_success = 0
        self._reset_slots(10)
        self.preview.clear()
        history.start_run(self.run_time)
        self._reload_history()
        self.history_list.blockSignals(True)
        self.history_list.setCurrentRow(0)
        self.history_list.blockSignals(False)
        self._set_status("已新建一条空白查询，填写名字或 UID 后点“开始查询”")
        self._update_buttons()

    def _add_row(self):
        """在表格末尾追加一行空位，继续编号。"""
        if self.busy or self.recognizing:
            return
        index = self.table.rowCount()
        self.table.setRowCount(index + 1)
        self.versions[index] = 0
        self._set_row(index, {"name": ""}, "空")
        self.table.scrollToBottom()
        self._update_buttons()

    # 查询 ----------------------------------------------------------------
    def _start_query(self):
        if self.busy or self.recognizing:
            return
        items = []
        for index in range(self.table.rowCount()):
            name = self._cell_text(index, NAME_COL)
            uid = self._cell_text(index, UID_COL)
            if uid and not uid.isdigit():
                self._set_status_cell(index, "UID 非法", error=True)
                continue
            if name or uid:
                items.append((index, name, uid or None))
            else:
                self._set_row(index, {"name": ""}, "空")
        if not items:
            return
        cached = []
        fresh = []
        for index, name, uid in items:
            row = query_cache.get(name, uid) if name else None
            if row is None:
                fresh.append((index, name, uid))
            else:
                cached.append((index, row))
        if self.draft_active:
            self.saved_this_run = True
        else:
            self.run_time = datetime.now().strftime("%Y-%m-%d %H:%M")
            self.saved_this_run = False
        self.run_success = 0
        self.retried_this_run = False
        self.run_indexes = set()
        self.keep_rows = {}
        self.rows = {}
        self.done = 0
        self.total = 0
        self.cache_hits = 0
        self.preview.clear()
        self._clear_analysis()
        for index, name, uid in fresh:
            self.versions[index] = self.versions.get(index, 0) + 1
            self._set_row(index, {"name": name, "uid": uid}, "排队中")
            self._enqueue(index, name, uid)
        for index, row in cached:
            self.versions[index] = self.versions.get(index, 0) + 1
            self.rows[index] = row
            # 本地缓存命中的行也算本轮的一部分：服务器缓存超过 3 天时照样进重查列表
            self.run_indexes.add(index)
            self.done += 1
            self.total += 1
            self._set_row(index, row, dakanu_api.cache_status_text(row.get("cache_at")))
            self._flash_row(index)
        self.cache_hits = len(cached)
        self.run_success = len(cached)
        self._refresh_preview()
        if not fresh:
            self._finish_run(stopped=False)
            self._set_status(f"{len(cached)} 个玩家全部命中 12 小时内缓存，已跳过查询；"
                             f"结果已保存到历史记录")
            return
        cache_hint = f"，其中 {len(cached)} 个命中 12 小时内缓存、已跳过" if cached else ""
        self._set_status(f"开始查询 {self.total} 个玩家{cache_hint}，"
                         f"每个 ID 间隔 {dakanu_api.ID_INTERVAL:.0f} 秒、"
                         f"同时最多 {QUERY_WORKERS} 个，失败自动重试 {len(RETRY_WAITS)} 次")
        self._update_buttons()

    def _enqueue(self, index, name, uid, force=False):
        if not self.busy:
            self.run_id += 1
            self.stop_event = threading.Event()
            self.busy = True
            self.done = 0
            self.total = 0
            self.cache_hits = 0
            self.run_success = 0
            self.run_indexes = set()
            with self._start_lock:
                self._next_start = 0.0
        self.run_indexes.add(index)
        self.total += 1
        self.pending += 1
        self.query_queue.put((index, name, uid, self.versions.get(index, 0),
                              self.run_id, self.stop_event, force))
        self._notice_title()
        self._update_buttons()

    def _on_retry_clicked(self):
        self._retry_failed(use_browser=True)

    @staticmethod
    def _needs_recheck(row):
        """失败行，或者服务器缓存已经超过 3 天的行，都要重新查一遍。"""
        if not row:
            return False
        if row.get("error"):
            return True
        return dakanu_api.cache_is_stale(row.get("cache_at"))

    def _retry_failed(self, only=None, use_browser=False):
        """重新排队需要重查的行；only 给定时只处理这些行（自动重试用，避免波及没选中的行）。

        需要重查 = 查询失败的行 + 服务器缓存超过 3 天的行。
        use_browser=True 时先让内置浏览器在 dakanu.cn 搜一遍，等网站把战绩刷进缓存再排队。
        """
        failed = [index for index, row in self.rows.items() if self._needs_recheck(row)]
        if only is not None:
            failed = [index for index in failed if index in only]
        if not failed:
            return
        if use_browser:
            keywords = []
            for index in sorted(failed):
                name = self._cell_text(index, NAME_COL)
                uid = self._cell_text(index, UID_COL)
                keyword = name or (uid if uid.isdigit() else "")
                if keyword and keyword not in keywords:
                    keywords.append(keyword)
            if keywords:
                self._retry_only = None if only is None else set(only)
                if self._start_web_refresh(keywords):
                    return
                self._retry_only = None
        count = self._enqueue_recheck(sorted(failed))
        if count:
            self._set_status(f"{count} 个待重查项已重新排队")
            self.saved_this_run = False

    def _enqueue_recheck(self, indexes):
        """把指定行重新排队；手里有旧数据的行记下来，重查失败时拿旧数据顶回。"""
        count = 0
        for index in indexes:
            name = self._cell_text(index, NAME_COL)
            uid = self._cell_text(index, UID_COL)
            if not name and not uid.isdigit():
                continue
            old = self.rows.get(index)
            version = self.versions.get(index, 0) + 1
            self.versions[index] = version
            if old and not old.get("error"):
                self.keep_rows[index] = (version, old)
            self.rows.pop(index, None)
            self._set_row(index, {"name": name, "uid": uid or None}, "排队中")
            # 缓存过期的行要主动申请刷新，否则拿回来的还是那份旧缓存
            self._enqueue(index, name, uid or None,
                          force=bool(old) and not old.get("error"))
            count += 1
        return count

    # 内置浏览器（常驻） --------------------------------------------------
    def _web_command(self):
        if getattr(sys, "frozen", False):
            return [sys.executable, "--web-refresh"]
        return [sys.executable,
                str(Path(__file__).resolve().with_name("web_refresh.py")), "--web-refresh"]

    def _ensure_web(self):
        """常驻的内置浏览器子进程，没有或已经退出时重新起一个。"""
        process = self.web_process
        if process is not None and process.poll() is None:
            return True
        self.web_process = None
        self.web_ready = False
        self.web_visible = False
        try:
            process = subprocess.Popen(
                self._web_command(), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL, text=True, encoding="utf-8", errors="replace")
        except OSError as error:
            self._set_status(f"内置浏览器启动失败：{error}", error=True)
            return False
        self.web_process = process
        threading.Thread(target=self._web_reader, args=(process,), daemon=True).start()
        return True

    def _web_send(self, payload):
        process = self.web_process
        if process is None or process.poll() is not None:
            return False
        try:
            process.stdin.write(json.dumps(payload, ensure_ascii=False) + "\n")
            process.stdin.flush()
            return True
        except (OSError, ValueError):
            return False

    def _web_reader(self, process):
        """常驻读浏览器子进程的事件，转回界面线程。"""
        try:
            for line in process.stdout:
                line = line.strip()
                if not line:
                    continue
                try:
                    event = json.loads(line)
                except ValueError:
                    continue
                kind = event.get("event")
                if kind == "item":
                    name = event.get("name")
                    if event.get("ok"):
                        self.bridge.web_progress.emit(f"内置浏览器：「{name}」战绩已刷新")
                    else:
                        self.bridge.web_progress.emit(
                            f"内置浏览器：「{name}」{event.get('reason') or '没有刷新出来'}")
                elif kind == "error":
                    self.bridge.web_progress.emit(f"内置浏览器：{event.get('message')}")
                elif kind == "ready":
                    self.bridge.web_ready.emit()
                elif kind == "done":
                    self.bridge.web_done.emit(True)
                elif kind == "shown":
                    self.bridge.web_shown.emit(True)
                elif kind == "hidden":
                    self.bridge.web_shown.emit(False)
        except (OSError, ValueError):
            pass
        finally:
            try:
                process.wait(timeout=5)
            except Exception:
                pass
            self.bridge.web_exit.emit()

    def _start_web_refresh(self, keywords):
        """让常驻的内置浏览器在 dakanu.cn 逐个搜这些名字；成功发出指令返回 True。"""
        if self.refreshing or self.busy or self.recognizing:
            return False
        if not self._ensure_web():
            return False
        self.refreshing = True
        self._update_buttons()
        self._set_status(f"正在用内置浏览器刷新 {len(keywords)} 个待重查项…")
        if not self._web_send({"cmd": "refresh", "names": list(keywords)}):
            self.refreshing = False
            self._update_buttons()
            self._set_status("内置浏览器没有响应，可稍后再点“重试失败项”", error=True)
            return False
        if not self.web_visible:
            self._web_send({"cmd": "show"})  # 刷新时把浏览器切到前面，能看到搜索过程
        return True

    def _toggle_web(self):
        """在查询界面和内置浏览器之间切换显示。"""
        if not self._ensure_web():
            return
        if self.web_visible:
            self._web_send({"cmd": "hide"})
            self._restore_from_tray()
            self._set_status("已切回查询界面，内置浏览器仍在后台常驻")
        else:
            self._web_send({"cmd": "show"})
            self._set_status("已切到内置浏览器，再点一次切回查询界面")

    def _close_web(self):
        process = self.web_process
        self.web_process = None
        self.web_ready = False
        self.web_visible = False
        if process is None:
            return
        self._web_send_to(process, {"cmd": "quit"})
        try:
            process.wait(timeout=3)
        except Exception:
            try:
                process.kill()
            except Exception:
                pass

    @staticmethod
    def _web_send_to(process, payload):
        try:
            process.stdin.write(json.dumps(payload, ensure_ascii=False) + "\n")
            process.stdin.flush()
        except (OSError, ValueError):
            pass

    def _on_web_progress(self, message):
        self._set_status(message)

    def _on_web_ready(self):
        self.web_ready = True
        self._update_buttons()

    def _on_web_shown(self, visible):
        self.web_visible = visible
        self._update_buttons()

    def _on_web_exit(self):
        """浏览器子进程结束（被关掉或异常退出）。"""
        was_refreshing = self.refreshing
        self.web_process = None
        self.web_ready = False
        self.web_visible = False
        self.refreshing = False
        self._update_buttons()
        if was_refreshing:
            self._on_web_done(False)

    def _on_web_done(self, ok):
        self.refreshing = False
        self._update_buttons()
        only, self._retry_only = self._retry_only, None
        if not ok:
            self._set_status("内置浏览器没有正常跑完，可稍后再点“重试失败项”", error=True)
            return
        self._set_status("内置浏览器刷新完成，正在重新查询待重查项…")
        self._retry_failed(only=only)

    def _requery_selected(self):
        self._run_selected(force=True)

    def _query_selected(self):
        self._run_selected(force=False)

    def _run_selected(self, force):
        """查询选中的行；force=True 时跳过缓存请求服务器刷新。"""
        if self.recognizing:
            return
        indexes = self._selected_indexes()
        if not indexes:
            return
        valid = []
        for index in indexes:
            name = self._cell_text(index, NAME_COL)
            uid = self._cell_text(index, UID_COL)
            if uid and not uid.isdigit():
                self._set_status_cell(index, "UID 非法", error=True)
                self._set_status("UID 需为数字", error=True)
                continue
            valid.append((index, name, uid))
        if not valid:
            return
        if not self.run_time:
            self.run_time = datetime.now().strftime("%Y-%m-%d %H:%M")
        self.saved_this_run = False
        self.retried_this_run = False
        for index, name, uid in valid:
            self.versions[index] = self.versions.get(index, 0) + 1
            self.rows.pop(index, None)
            self.keep_rows.pop(index, None)
            self._set_row(index, {"name": name, "uid": uid or None}, "排队中")
            self._enqueue(index, name, uid or None, force=force)
        self._refresh_preview()
        labels = "、".join(name or uid for _index, name, uid in valid)
        if len(valid) == 1:
            action = "正在请求服务器刷新最新数据" if force else "正在查询"
            self._set_status(f"「{labels}」{action}")
        else:
            action = "申请刷新" if force else "查询"
            self._set_status(f"已{action} {len(valid)} 行：{labels}")

    def _wait_turn(self, index, version, stop_event):
        """在 2 个查询线程之间分配开始时间，保证全局每 5 秒最多开始一个 ID。"""
        while not stop_event.is_set():
            with self._start_lock:
                now = time.monotonic()
                wait = self._next_start - now
                if wait <= 0:
                    self._next_start = now + dakanu_api.ID_INTERVAL
                    return True
            self.bridge.progress.emit(index, f"等待 {math.ceil(wait)} 秒", version)
            time.sleep(min(0.25, wait))
        return False

    def _query_worker(self):
        client = dakanu_api.new_client()
        while True:
            item = self.query_queue.get()
            if item is None:
                client.close()
                return
            index, name, uid, version, run_id, stop_event, force = item
            if version != self.versions.get(index):
                self.bridge.idle.emit(run_id)
                continue
            if not self._wait_turn(index, version, stop_event):
                self.bridge.inactive.emit(index, version)
                self.bridge.idle.emit(run_id)
                continue
            self.bridge.active.emit(index, version)
            try:
                row = self._query_one(client, index, name, uid, version, stop_event, force)
            except Exception as error:  # 查询线程不能因单条异常退出
                row = self._failed(name or uid, f"查询异常：{error}", uid)
            if not stop_event.is_set():
                self.bridge.row_done.emit(index, row, version)
            self.bridge.inactive.emit(index, version)
            self.bridge.idle.emit(run_id)

    def _query_one(self, client, index, name, uid, version, stop_event=None, force=False):
        stop_event = stop_event or self.stop_event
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
                    lambda text: self.bridge.progress.emit(index, text, version),
                    force=force,
                )
                row = dakanu_api.to_row(name or nickname, data, note)
                # 网站资料不完整时的数据不写本地缓存，避免 12 小时内一直显示偏少的统计
                if name and not row.get("warning") and not row.get("incomplete"):
                    query_cache.put(name, row)
                return row
            except dakanu_api.QueryError as error:
                retryable, message = error.retryable, str(error)
            except dakanu_api.NetworkError as error:
                # 底层每个请求已经重试过 3 次，这里再整体重来只会把等待翻倍
                retryable, message = False, f"网络错误：{error}"
            except ValueError as error:  # 返回的不是 JSON（例如网关错误页）
                retryable, message = True, f"返回内容异常：{error}"
            if retryable and attempt < len(RETRY_WAITS) and not stop_event.is_set():
                wait = RETRY_WAITS[attempt]
                attempt += 1
                self.bridge.progress.emit(
                    index, f"{message}，{wait} 秒后重试 {attempt}/{len(RETRY_WAITS)}", version)
                end = time.monotonic() + wait
                while time.monotonic() < end and not stop_event.is_set():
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
        if self.recognizing:
            self.ocr_token += 1
            self.recognizing = False
            self.busy = False
            for index in range(self.table.rowCount()):
                if self._cell_text(index, STATUS_COL) == "识别中…":
                    self._set_status_cell(index, "已停止")
            self._set_status("已停止识别")
            self._notice_title()
            self._update_buttons()
            return
        self.stop_event.set()
        self.run_id += 1
        self.busy = False
        self.pending = 0
        self._clear_active()
        for index in range(self.table.rowCount()):
            self.versions[index] = self.versions.get(index, 0) + 1
            if index not in self.rows and (
                    self._cell_text(index, NAME_COL) or self._cell_text(index, UID_COL)):
                self._set_status_cell(index, "已停止")
        while True:
            try:
                self.query_queue.get_nowait()
            except queue.Empty:
                break
        self._finish_run(stopped=True)

    def _row_label(self, index):
        return (self._cell_text(index, NAME_COL) or self._cell_text(index, UID_COL)
                or f"第 {index + 1} 行")

    def _on_progress(self, index, text, version):
        if version != self.versions.get(index):
            return
        if index < self.table.rowCount():
            self._set_status_cell(index, text)
        self._notice_title()
        self._set_status(f"已完成 {self.done}/{self.total} · {self._row_label(index)}：{text}")

    def _on_active(self, index, version):
        if version != self.versions.get(index):
            return
        if index < self.table.rowCount():
            self._set_status_cell(index, "查询中")
        self._add_active(index, version)
        self._set_status(f"已完成 {self.done}/{self.total} · {self._row_label(index)}：查询中")

    def _on_inactive(self, index, version):
        if version != self.versions.get(index):
            return
        self._remove_active(index, version)
        if index < self.table.rowCount():
            status = self._cell_text(index, STATUS_COL)
            if status.startswith(("查询中", "等待")):
                self._set_status_cell(index, "已停止" if self.stop_event.is_set() else "—")

    def _on_row(self, index, row, version):
        if version != self.versions.get(index):
            return
        kept = self.keep_rows.pop(index, None)
        if kept is not None and kept[0] == version and row.get("error"):
            # 重查失败：手里还有旧数据就顶回去，不能让空白数据把缓存盖掉
            row = self._keep_old_row(kept[1], row)
        self.rows[index] = row
        if not row.get("error"):
            self.run_success += 1
        self.done += 1
        self._set_row(index, row)
        self._flash_row(index)
        if self.busy:
            self._set_status(f"已完成 {self.done}/{self.total}，继续查询中…")
        self._notice_title()
        self._refresh_preview()
        self._update_buttons()

    @staticmethod
    def _keep_old_row(old, failed):
        """重查失败时保留旧数据，只在状态里说明这次没刷新成功。"""
        row = dict(old)
        row["error"] = None
        age = dakanu_api.cache_age_text(old.get("cache_at"))
        row["warning"] = (f"重查失败，仍显示{age}前的数据：{failed.get('error')}"
                          if age else f"重查失败，仍显示之前的数据：{failed.get('error')}")
        row["cache_hit"] = True
        return row

    def _on_idle(self, run_id, decrement=True):
        if run_id != self.run_id:
            return
        if decrement:
            self.pending = max(0, self.pending - 1)
        if self.pending or self.active_indices or not self.query_queue.empty() or not self.busy:
            return
        self._finish_run(stopped=False)

    def _finish_run(self, stopped):
        self.busy = False
        self._clear_active()
        self._notice_title()
        snapshot = self._snapshot_rows()
        if snapshot:
            history.save_run(snapshot, self.run_time, replace=self.saved_this_run)
            self.saved_this_run = True
            self.draft_active = False
            self._reload_history()
        ok = sum(1 for row in self.rows.values() if not row.get("error"))
        failed = len(self.rows) - ok
        cache_hint = f"，其中 {self.cache_hits} 条来自 12 小时缓存" if self.cache_hits else ""
        run_recheck = [index for index in self.run_indexes
                       if self._needs_recheck(self.rows.get(index))]
        if not stopped and run_recheck and not self.retried_this_run:
            # 全部查完后自动把本轮需要重查的行再试一次（失败的 + 缓存超过 3 天的），
            # 每轮查询只自动重试一次；只动本轮查过的行，“仅查询选中”不会波及没选中的行。
            # 这次重查同样先走内置浏览器，让网站把战绩刷进缓存。
            self.retried_this_run = True
            self._set_status(f"查询结束：成功 {ok} 条，失败 {failed} 条{cache_hint}；"
                             f"正在用内置浏览器自动重查本轮的 {len(run_recheck)} 条")
            self._retry_failed(only=set(run_recheck), use_browser=True)
            self.saved_this_run = True  # 重试结果覆盖同一条历史记录
            return
        if stopped:
            self._set_status(f"已停止：成功 {ok} 条{cache_hint}，未完成的行已标记停止；"
                             f"结果已保存到历史记录")
        else:
            hint = "，可点“重试失败项”" if any(
                self._needs_recheck(row) for row in self.rows.values()) else ""
            self._set_status(f"查询结束：成功 {ok} 条，失败 {failed} 条{cache_hint}{hint}；"
                             f"结果已保存到历史记录")
        if not stopped and self.run_success:
            sounds.play(self.success_sound)
        self._update_buttons()

    # 复制与历史 ----------------------------------------------------------
    def _copy_text(self):
        rows = self._ordered_rows()
        if not rows:
            return
        QApplication.clipboard().setText(dakanu_api.build_share_text(rows, self.run_time))
        self._set_status("文案已复制到剪贴板")

    # LLM 胜率分析 --------------------------------------------------------
    def _clear_analysis(self):
        if hasattr(self, "analysis"):
            self.analysis.clear()

    def _team_rows(self):
        """按行号分成上下两队（1-5 行 / 6-10 行），没查到的行按“未查询”处理。"""
        top, bottom = [], []
        for index in range(self.table.rowCount()):
            row = self.rows.get(index)
            if row is None:
                name = self._cell_text(index, NAME_COL) or self._cell_text(index, UID_COL)
                if not name:
                    continue
                row = {"name": name, "error": "未查询"}
            elif not row.get("name"):
                row = dict(row, name=self._cell_text(index, NAME_COL))
            (top if index < llm_analysis.TEAM_SIZE else bottom).append(row)
        return top, bottom

    def _analysis_ready(self):
        """两队都有查询成功的人时才可以分析。"""
        balanced_top, balanced_bottom, _ = llm_analysis.balance(*self._team_rows())
        return bool(balanced_top and balanced_bottom)

    def _start_analysis(self):
        if self.analyzing or self.busy or self.recognizing:
            return
        config = settings.load()
        if not config["base_url"].startswith(("http://", "https://")) or not config["model"]:
            self._set_status("请先在设置“LLM 识别”页填好接口地址和模型", error=True)
            return
        try:
            prompt, summary = llm_analysis.prepare(*self._team_rows())
        except RuntimeError as error:
            self._set_status(str(error), error=True)
            return
        self.analyzing = True
        self.analysis_token += 1
        self.analysis_summary = summary
        self.analyze_btn.setText("分析中…")
        self.analysis.setPlainText(f"正在分析：{summary} …")
        self._set_status(f"正在请 LLM 分析胜率（{config['model']}）…")
        self._update_buttons()
        threading.Thread(
            target=self._analysis_job, args=(prompt, self.analysis_token), daemon=True).start()

    def _analysis_job(self, prompt, token):
        try:
            self.bridge.analysis_done.emit(llm_ocr.complete(prompt), token)
        except Exception as error:
            self.bridge.analysis_error.emit(str(error), token)

    def _on_analysis(self, text, token):
        if token != self.analysis_token:
            return
        self.analyzing = False
        self.analyze_btn.setText("智能分析")
        self.analysis.setPlainText(f"【{self.analysis_summary}】\n{text}")
        self._set_status("胜率分析完成")
        self._update_buttons()

    def _on_analysis_error(self, message, token):
        if token != self.analysis_token:
            return
        self.analyzing = False
        self.analyze_btn.setText("智能分析")
        self.analysis.clear()
        self._set_status(f"分析失败：{message}", error=True)
        self._update_buttons()

    def _copy_analysis(self):
        text = self.analysis.toPlainText().strip()
        if not text:
            return
        QApplication.clipboard().setText(text)
        self._set_status("分析结果已复制到剪贴板")

    def _reload_history(self):
        self.entries = history.load()
        self.history_list.blockSignals(True)
        self.history_list.clear()
        for entry in self.entries:
            rows = entry["rows"]
            if entry.get("draft"):
                self.history_list.addItem(f"{entry['time']}   待查询")
                continue
            ok = sum(1 for row in rows if not row.get("error"))
            self.history_list.addItem(f"{entry['time']}   {ok}/{len(rows)} 成功")
        self.history_list.blockSignals(False)
        self._update_buttons()

    def _on_history_select(self, row):
        if row < 0 or row >= len(self.entries) or self.busy:
            return
        entry = self.entries[row]
        self.run_time = entry["time"]
        self.saved_this_run = True
        self.draft_active = bool(entry.get("draft"))
        self._set_active(None)
        self.table.setRowCount(0)
        self._clear_stat_highlights()
        self.rows = {}
        self.versions = {}
        self.cell_cache = {}
        self.flash_tokens = {}
        if self.draft_active:
            self._reset_slots(10)
            self.preview.clear()
            self._set_status("空白查询，填写名字或 UID 后点“开始查询”")
            self._update_buttons()
            return
        self.table.setRowCount(len(entry["rows"]))
        self._clear_analysis()
        for index, row_data in enumerate(entry["rows"]):
            self.rows[index] = row_data
            self.versions[index] = 0
            self._set_row(index, row_data)
        self._refresh_preview()
        self._set_status(f"已载入历史记录：{entry['time']}")
        self._update_buttons()

    def _open_data_folder(self):
        folder = storage.data_folder()
        if not QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder))):
            self._set_status(f"无法打开存储目录：{folder}", error=True)
            return
        self._set_status("已打开存储目录")

    def _delete_history(self):
        if self.busy:
            return
        row = self.history_list.currentRow()
        if row < 0:
            return
        entries = history.load()
        if row >= len(entries):
            return
        if entries[row].get("draft"):
            self.draft_active = False
        del entries[row]
        history.save(entries)
        self._reload_history()
        self._set_status("已删除所选历史记录")

    def _clear_history(self):
        if self.busy:
            return
        box = QMessageBox(self)
        box.setWindowTitle("清空历史")
        box.setText("确定清空全部查询历史吗？")
        confirm = box.addButton("清空", QMessageBox.ButtonRole.DestructiveRole)
        box.addButton("取消", QMessageBox.ButtonRole.RejectRole)
        theme.apply_titlebar(box, self.p)
        box.exec()
        if box.clickedButton() is confirm:
            history.save([])
            self.draft_active = False
            self._reload_history()
            self._set_status("查询历史已清空")

    # 主题 ----------------------------------------------------------------
    def apply_theme(self, mode=None, accent=None, animate=False):
        old_pixmap = None
        veil_center = None
        to_dark = False
        if animate and self.isVisible():
            previous = getattr(self, "_theme_veil", None)
            if previous is not None:
                try:
                    previous.hide()
                    previous.deleteLater()
                except RuntimeError:
                    pass
                self._theme_veil = None
            target = mode if mode is not None else self.theme_mode
            if theme.effective_mode(self.theme_mode) != theme.effective_mode(target):
                old_pixmap = self.grab()
                veil_center = self.theme_switch.mapTo(
                    self, self.theme_switch.rect().center())
                to_dark = theme.effective_mode(target) == "dark"
        if mode is not None:
            self.theme_mode = mode
        if accent is not None:
            self.accent = accent
        self.p = theme.palette(self.theme_mode, self.accent)
        self.apply_backdrop()
        app = QApplication.instance()
        if app is not None:
            theme.apply(app, self.p)
        if hasattr(self, "theme_switch"):
            self.theme_switch.set_palette(self.p)
            if self.theme_switch.mode() != self.theme_mode:
                self.theme_switch.set_mode(self.theme_mode)
        for frame in getattr(self, "active_frames", {}).values():
            frame.setStyleSheet(
                "QFrame#activeRow { border: 2px solid %s; border-radius: 6px;"
                " background: transparent; }" % self.p["accent"])
        if hasattr(self, "github_btn"):
            self.github_btn.setIcon(
                theme.tinted_icon(resource_path("github.png"), self.p["text_dim"]))
            self.dakanu_btn.setIcon(
                theme.tinted_icon(resource_path("globe.png"), self.p["link"]))
            self.web_btn.setIcon(
                theme.tinted_icon(resource_path("globe.png"), self.p["link"]))
            self.settings_btn.setIcon(
                theme.tinted_icon(resource_path("gear.png"), self.p["text_dim"]))
        for button in (getattr(self, "min_btn", None), getattr(self, "max_btn", None),
                       getattr(self, "close_btn", None)):
            if button is not None:
                button.set_palette(self.p)
        self._refresh_theme_rows()
        if hasattr(self, "status_label"):
            self._set_status(self.status_label.text())
        theme.apply_titlebar(self, self.p)
        if old_pixmap is not None:
            self._theme_veil = play_veil(self, old_pixmap, veil_center, to_dark)

    def apply_backdrop(self):
        """有背景图时把卡片改成半透明并重画背景，没有时恢复默认外观。"""
        if not hasattr(self, "root"):
            return
        on = backdrop.has_background()
        if on:
            self.root.set_backdrop(self.background_blur, self.background_dim)
        else:
            self.root.set_backdrop(None, 0)
        self.p = theme.glass(self.p, on)
        self.p["glass"] = on
        self.root.update()

    def preview_theme(self, mode, accent):
        self.apply_theme(mode, accent)

    def preview_background(self, blur, dim):
        """设置页拖滑块时实时预览背景（不落盘，取消时由 _open_settings 还原）。"""
        self.background_blur = blur
        self.background_dim = dim
        self.apply_backdrop()
        app = QApplication.instance()
        if app is not None:
            theme.apply(app, self.p)

    def _on_theme_switch(self, mode):
        self.apply_theme(mode, self.accent, animate=True)
        config = settings.load()
        config["theme_mode"] = mode
        settings.save(config)

    def _system_scheme_changed(self, *_):
        if self.theme_mode == "system":
            self.apply_theme()

    def _refresh_theme_rows(self):
        if not hasattr(self, "table"):
            return
        for index in range(self.table.rowCount()):
            row = self.rows.get(index)
            if row is not None:
                self._set_row(index, row)
            else:
                status = self._cell_text(index, STATUS_COL) or None
                self._set_row(index, {"name": self._cell_text(index, NAME_COL),
                                      "uid": self._cell_text(index, UID_COL)}, status)

    def showEvent(self, event):
        super().showEvent(event)
        theme.apply_titlebar(self, self.p)
        self._apply_corners()
        self._schedule_column_fit()

    # 设置与托盘 ----------------------------------------------------------
    def _open_settings(self):
        original = (self.theme_mode, self.accent)
        original_background = (self.background_blur, self.background_dim)
        dialog = SettingsDialog(self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            config = settings.load()
            recognizer.set_custom_fixes(config.get("ocr_fixes"))
            self.minimize_to_tray = config["minimize_to_tray"]
            self.success_sound = config["success_sound"]
            self.background_blur = config["background_blur"]
            self.background_dim = config["background_dim"]
            self.apply_theme(config["theme_mode"], config["accent"])
            self._setup_tray()
            if not self.minimize_to_tray and not self.isVisible():
                self.showNormal()
            self.llm_box.setToolTip(f"勾选后使用 LLM 识别（{config['model']}）")
            self._set_status("设置已保存")
        else:
            self.background_blur, self.background_dim = original_background
            self.apply_theme(*original)

    @staticmethod
    def _open_url(url):
        QDesktopServices.openUrl(QUrl(url))

    def _setup_tray(self):
        if not self.minimize_to_tray or not QSystemTrayIcon.isSystemTrayAvailable():
            if self.tray is not None:
                self.tray.hide()
                self.tray.deleteLater()
                self.tray = None
            if self.tray_menu is not None:
                self.tray_menu.deleteLater()
                self.tray_menu = None
            return
        if self.tray is not None:
            return
        self.tray = QSystemTrayIcon(QIcon(resource_path("DakanuQuery.ico")), self)
        self.tray.setToolTip(APP_NAME)
        # QMenu 的 parent 必须是 QWidget，不能直接挂到 QSystemTrayIcon 上。
        self.tray_menu = QMenu(self)
        show_action = self.tray_menu.addAction("显示主窗口")
        show_action.triggered.connect(self._restore_from_tray)
        self.tray_menu.addSeparator()
        quit_action = self.tray_menu.addAction("退出")
        quit_action.triggered.connect(self._quit_from_tray)
        self.tray.setContextMenu(self.tray_menu)
        self.tray.activated.connect(self._on_tray_activated)
        self.tray.show()

    def _on_tray_activated(self, reason):
        if reason in (QSystemTrayIcon.ActivationReason.Trigger,
                      QSystemTrayIcon.ActivationReason.DoubleClick):
            self._restore_from_tray()

    def _restore_from_tray(self):
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def _quit_from_tray(self):
        self._quitting = True
        self._save_layout()
        self._close_web()
        if self.tray is not None:
            self.tray.hide()
        QApplication.quit()

    def _hide_to_tray(self):
        if not self.minimize_to_tray or self.tray is None:
            return
        self.hide()
        if not self.tray_hint_shown:
            self.tray.showMessage(
                APP_NAME, "已收进托盘，双击图标恢复窗口",
                QSystemTrayIcon.MessageIcon.Information, 2500)
            self.tray_hint_shown = True

    def changeEvent(self, event):
        if event.type() == QEvent.Type.WindowStateChange:
            self._update_max_button()
            self._apply_corners()
        super().changeEvent(event)

    def _apply_corners(self):
        theme.apply_window_corners(self, rounded=not self.isMaximized() and not self.isFullScreen())

    # 窗口 ----------------------------------------------------------------
    def closeEvent(self, event):
        # 收进托盘也算一次退出界面，先把排布存下来
        self._save_layout()
        if self.minimize_to_tray and self.tray is not None and not self._quitting:
            event.ignore()
            self._hide_to_tray()
            return
        self.stop_event.set()
        self._close_web()
        if self.tray is not None:
            self.tray.hide()
        event.accept()


def main():
    QApplication.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    app.setFont(QFont("Microsoft YaHei UI", 10))
    storage.migrate()  # 首次运行把旧目录里的数据搬到「文档」
    config = settings.load()
    theme.apply(app, theme.palette(config["theme_mode"], config["accent"]))
    app.setWindowIcon(QIcon(resource_path("DakanuQuery.ico")))
    app._cursor_theme = cursor_theme.CursorTheme(app)
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("Mingyu.KLBQPreMatch")
    except (AttributeError, OSError):
        pass
    window = MainWindow()
    window.show()
    theme.apply_titlebar(window, window.p)
    sys.exit(app.exec())


if __name__ == "__main__":
    if "--web-refresh" in sys.argv:
        # 子进程模式：只跑内置浏览器，不起主界面
        import web_refresh
        sys.exit(web_refresh.main(sys.argv))
    main()
