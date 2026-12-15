"""设置对话框：外观、通用、LLM 接口与关于。"""
import sys
import threading
from pathlib import Path

from PySide6.QtCore import QObject, QRectF, QSize, Qt, QUrl, Signal
from PySide6.QtGui import (
    QDesktopServices, QGuiApplication, QIcon, QPainter, QPainterPath, QPixmap,
)
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QDialog, QFileDialog, QFrame, QGridLayout,
    QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem, QPushButton,
    QScrollArea, QSizePolicy, QSlider, QStackedWidget, QVBoxLayout, QWidget,
)

import backdrop
import cursor_theme
import llm_ocr
import settings
import sounds
import storage
import theme
from appinfo import APP_NAME, DAKANU_URL, GITHUB_URL, LICENSE_URL, VERSION
from theme_widgets import ColorSwatches, ThemeModeCards, play_veil

BACKGROUND_PREVIEW_HEIGHT = 132  # 外观页里背景预览的高度，宽度跟着页面走


def _resource(name):
    base = getattr(sys, "_MEIPASS", None)
    root = Path(base) if base else Path(__file__).resolve().parent
    return root / name


class _BackgroundPreview(QLabel):
    """外观页里的背景预览：自己按当前尺寸绘制，不让图片尺寸撑宽页面。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._blur = 0
        self._dim = 0
        self.setObjectName("backgroundPreview")
        self.setFixedHeight(BACKGROUND_PREVIEW_HEIGHT)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setText("还没有背景图，点“选择图片”换一张")

    def set_values(self, blur, dim):
        self._blur = blur
        self._dim = dim
        self.setText("" if backdrop.has_background() else "还没有背景图，点“选择图片”换一张")
        self.update()

    def minimumSizeHint(self):
        return QSize(160, BACKGROUND_PREVIEW_HEIGHT)

    def paintEvent(self, event):
        if not backdrop.has_background():
            super().paintEvent(event)
            return
        pixmap = backdrop.preview(self.width(), self.height(), self._blur, self._dim)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setClipPath(_rounded(self.rect().adjusted(1, 1, -1, -1), 7))
        painter.drawPixmap(0, 0, pixmap)
        painter.end()


def _rounded(rect, radius):
    path = QPainterPath()
    path.addRoundedRect(QRectF(rect), radius, radius)
    return path


class _Bridge(QObject):
    models_ready = Signal(object)
    models_failed = Signal(str)
    test_ready = Signal(object)
    test_failed = Signal(str)


class SettingsDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        config = settings.load()
        self._mode = config["theme_mode"]
        self._accent = config["accent"]
        self._pal = theme.palette(self._mode, self._accent)
        self._status_text = "尚未测试连接"
        self._status_kind = "muted"
        self._busy = False
        self._background_saved = backdrop.snapshot()
        self.setWindowTitle("设置")
        self.setModal(True)
        self.resize(880, 600)
        self.setMinimumSize(840, 540)

        self._bridge = _Bridge()
        self._bridge.models_ready.connect(self._on_models)
        self._bridge.models_failed.connect(self._on_models_failed)
        self._bridge.test_ready.connect(self._on_test_ready)
        self._bridge.test_failed.connect(self._on_test_failed)

        self._build()
        self._load_fields()
        self._apply_palette(self._pal)
        hints = QGuiApplication.styleHints()
        if hasattr(hints, "colorSchemeChanged"):
            hints.colorSchemeChanged.connect(self._system_scheme_changed)

    # 搭建 ----------------------------------------------------------------
    def _build(self):
        root = QHBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        self.stack = QStackedWidget()
        self.stack.addWidget(self._appearance_page())
        self.stack.addWidget(self._general_page())
        self.stack.addWidget(self._llm_page())
        self.stack.addWidget(self._about_page())

        root.addWidget(self._sidebar())

        content = QWidget()
        content.setObjectName("settingsContent")
        layout = QVBoxLayout(content)
        layout.setContentsMargins(28, 22, 28, 16)
        layout.setSpacing(12)
        layout.addWidget(self.stack, 1)
        layout.addWidget(self._footer())
        root.addWidget(content, 1)

    def _sidebar(self):
        side = QFrame()
        side.setObjectName("settingsSidebar")
        side.setFixedWidth(210)
        layout = QVBoxLayout(side)
        layout.setContentsMargins(18, 20, 18, 14)
        layout.setSpacing(12)

        brand = QHBoxLayout()
        brand.setSpacing(9)
        icon = QLabel()
        pixmap = QIcon(str(_resource("DakanuQuery.ico"))).pixmap(64, 64)
        if not pixmap.isNull():
            icon.setPixmap(pixmap.scaled(30, 30, Qt.AspectRatioMode.KeepAspectRatio,
                                         Qt.TransformationMode.SmoothTransformation))
        titles = QVBoxLayout()
        titles.setSpacing(1)
        name = QLabel(APP_NAME)
        name.setObjectName("sidebarBrand")
        sub = QLabel("设置")
        sub.setObjectName("sidebarHint")
        titles.addWidget(name)
        titles.addWidget(sub)
        brand.addWidget(icon)
        brand.addLayout(titles)
        brand.addStretch(1)
        layout.addLayout(brand)

        self.nav = QListWidget()
        self.nav.setObjectName("settingsNav")
        for text in ("外观", "通用", "LLM 识别", "关于"):
            self.nav.addItem(text)
        self.nav.setCurrentRow(0)
        self.nav.currentRowChanged.connect(self.stack.setCurrentIndex)
        layout.addWidget(self.nav, 1)

        version = QLabel(VERSION)
        version.setObjectName("sidebarHint")
        layout.addWidget(version)
        return side

    def _page(self, title, desc):
        scroll = QScrollArea()
        scroll.setObjectName("settingsScroll")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.viewport().setAutoFillBackground(False)
        body = QWidget()
        body.setObjectName("settingsPage")
        layout = QVBoxLayout(body)
        layout.setContentsMargins(0, 0, 6, 0)
        layout.setSpacing(14)
        heading = QLabel(title)
        heading.setObjectName("pageTitle")
        sub = QLabel(desc)
        sub.setObjectName("pageDesc")
        sub.setWordWrap(True)
        layout.addWidget(heading)
        layout.addWidget(sub)
        scroll.setWidget(body)
        return scroll, layout

    @staticmethod
    def _section(text):
        label = QLabel(text)
        label.setObjectName("settingsSection")
        return label

    @staticmethod
    def _card():
        card = QFrame()
        card.setObjectName("settingsCard")
        layout = QVBoxLayout(card)
        layout.setContentsMargins(18, 16, 18, 16)
        layout.setSpacing(10)
        return card, layout

    def _appearance_page(self):
        page, layout = self._page("外观", "选择界面明暗和强调色，修改会立即预览。")
        layout.addWidget(self._section("主题模式"))
        self.mode_cards = ThemeModeCards()
        layout.addWidget(self.mode_cards)
        layout.addWidget(self._section("主题色"))
        self.swatches = ColorSwatches()
        layout.addWidget(self.swatches)
        hint = QLabel("默认跟随系统。首页右上角也可以快速切换深浅色。")
        hint.setObjectName("hint")
        hint.setWordWrap(True)
        layout.addWidget(hint)
        layout.addWidget(self._section("主页背景"))
        layout.addWidget(self._background_card())
        layout.addStretch(1)
        self.mode_cards.modeChanged.connect(self._preview)
        self.swatches.accentChanged.connect(self._preview)
        return page

    def _background_card(self):
        card, card_layout = self._card()
        self.bg_preview = _BackgroundPreview()
        card_layout.addWidget(self.bg_preview)

        row = QHBoxLayout()
        row.setSpacing(8)
        choose = _button("选择图片")
        choose.clicked.connect(self._choose_background)
        self.bg_clear_btn = _button("恢复默认", "ghost")
        self.bg_clear_btn.clicked.connect(self._clear_background)
        row.addWidget(choose)
        row.addWidget(self.bg_clear_btn)
        row.addStretch(1)
        card_layout.addLayout(row)

        self.blur_value = QLabel()
        self.blur_value.setObjectName("settingsStatus")
        self.blur_value.setFixedWidth(44)
        self.blur_value.setAlignment(Qt.AlignmentFlag.AlignRight
                                     | Qt.AlignmentFlag.AlignVCenter)
        self.blur_slider = QSlider(Qt.Orientation.Horizontal)
        self.blur_slider.setRange(0, 100)
        self.blur_slider.valueChanged.connect(self._on_background_changed)
        self.dim_value = QLabel()
        self.dim_value.setObjectName("settingsStatus")
        self.dim_value.setFixedWidth(44)
        self.dim_value.setAlignment(Qt.AlignmentFlag.AlignRight
                                    | Qt.AlignmentFlag.AlignVCenter)
        self.dim_slider = QSlider(Qt.Orientation.Horizontal)
        self.dim_slider.setRange(0, 100)
        self.dim_slider.valueChanged.connect(self._on_background_changed)
        for title, slider, value in (("模糊度", self.blur_slider, self.blur_value),
                                     ("加暗", self.dim_slider, self.dim_value)):
            line = QHBoxLayout()
            line.setSpacing(12)
            label = self._label(title)
            label.setFixedWidth(52)
            line.addWidget(label)
            line.addWidget(slider, 1)
            line.addWidget(value)
            card_layout.addLayout(line)

        hint = QLabel("背景按“铺满窗口、不拉伸”显示，多余部分居中裁掉；"
                      "默认模糊 20%、加暗 20%。设置里取消会恢复成原来的样子。")
        hint.setObjectName("hint")
        hint.setWordWrap(True)
        hint.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        card_layout.addWidget(hint)
        return card

    def _refresh_background(self):
        self.blur_value.setText(f"{self.blur_slider.value()}%")
        self.dim_value.setText(f"{self.dim_slider.value()}%")
        self.bg_clear_btn.setEnabled(backdrop.has_background())
        self.bg_preview.set_values(self.blur_slider.value(), self.dim_slider.value())

    def _on_background_changed(self, *_):
        self._refresh_background()
        self._preview_background()

    def _preview_background(self):
        parent = self.parent()
        if hasattr(parent, "preview_background"):
            parent.preview_background(self.blur_slider.value(), self.dim_slider.value())

    def _choose_background(self):
        path, _ = QFileDialog.getOpenFileName(self, "选择主页背景", "", backdrop.FILE_FILTER)
        if path and not backdrop.store(path):
            self._set_status("背景图保存失败，请换一个位置再试", "error")
            self.nav.setCurrentRow(0)
            return
        self._refresh_background()
        self._preview_background()

    def _clear_background(self):
        backdrop.clear()
        self.blur_slider.setValue(settings.DEFAULT_BACKGROUND_BLUR)
        self.dim_slider.setValue(settings.DEFAULT_BACKGROUND_DIM)
        self._refresh_background()
        self._preview_background()

    def _general_page(self):
        page, layout = self._page("通用", "窗口行为、本地数据和 OCR 修正。")
        card, card_layout = self._card()
        card_layout.addWidget(self._section("窗口"))
        self.tray_box = QCheckBox("关闭时最小化到托盘")
        check_icon = _resource("check.png")
        if check_icon.exists():
            self.tray_box.setStyleSheet(
                'QCheckBox::indicator:checked { image: url("%s"); }'
                % str(check_icon).replace("\\", "/"))
        hint = QLabel("勾选后点右上角 ✕ 会收进系统托盘，点 − 仍然只最小化到任务栏；"
                      "双击托盘图标恢复窗口。")
        hint.setObjectName("hint")
        hint.setWordWrap(True)
        card_layout.addWidget(self.tray_box)
        card_layout.addWidget(hint)
        layout.addWidget(card)

        card, card_layout = self._card()
        card_layout.addWidget(self._section("提示音"))
        sound_hint = QLabel("一次查询结束后播放，试听可以预览当前选择。")
        sound_hint.setObjectName("hint")
        sound_hint.setWordWrap(True)
        self.sound_box = QComboBox()
        self.sound_box.setObjectName("settingsCombo")
        for key, label in sounds.options():
            self.sound_box.addItem(label, key)
        preview_btn = _button("试听", "ghost")
        preview_btn.clicked.connect(self._preview_sound)
        sound_row = QHBoxLayout()
        sound_row.setSpacing(8)
        sound_row.addWidget(self.sound_box, 1)
        sound_row.addWidget(preview_btn)
        card_layout.addLayout(sound_row)
        card_layout.addWidget(sound_hint)
        layout.addWidget(card)

        card, card_layout = self._card()
        card_layout.addWidget(self._section("本地数据"))
        self.data_label = QLabel(str(storage.data_folder()))
        self.data_label.setObjectName("hint")
        self.data_label.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse)
        self.data_label.setWordWrap(True)
        card_layout.addWidget(self.data_label)
        open_btn = _button("打开存储目录", "ghost")
        open_btn.clicked.connect(self._open_data_folder)
        card_layout.addWidget(open_btn, 0, Qt.AlignmentFlag.AlignLeft)
        layout.addWidget(card)

        card, card_layout = self._card()
        card_layout.addWidget(self._section("OCR 近似修正"))
        hint = QLabel("识别出的名字会按这里的规则替换字符，例如把「、」修正为「丶」。"
                      "每条规则只替换一个字符，自定义规则会覆盖同字符的内置规则。")
        hint.setObjectName("hint")
        hint.setWordWrap(True)
        card_layout.addWidget(hint)

        self.fix_list = QListWidget()
        self.fix_list.setMaximumHeight(104)
        self.fix_list.itemSelectionChanged.connect(self._update_fix_buttons)
        card_layout.addWidget(self.fix_list)

        row = QHBoxLayout()
        row.setSpacing(8)
        self.fix_from = self._field("原字符，如 、")
        self.fix_from.setMaxLength(1)
        self.fix_to = self._field("修正为，如 丶")
        self.fix_to.setMaxLength(1)
        add_btn = _button("添加")
        add_btn.clicked.connect(self._add_fix)
        row.addWidget(self.fix_from, 1)
        row.addWidget(QLabel("→"))
        row.addWidget(self.fix_to, 1)
        row.addWidget(add_btn)
        card_layout.addLayout(row)

        buttons = QHBoxLayout()
        buttons.setSpacing(8)
        self.fix_delete_btn = _button("删除选中", "danger")
        self.fix_delete_btn.clicked.connect(self._delete_fix)
        self.fix_hint = QLabel("内置：ゝ→丶，о→o")
        self.fix_hint.setObjectName("hint")
        buttons.addWidget(self.fix_delete_btn)
        buttons.addWidget(self.fix_hint, 1)
        card_layout.addLayout(buttons)
        layout.addWidget(card)
        layout.addStretch(1)
        return page

    def _llm_page(self):
        page, layout = self._page(
            "LLM 识别", "勾选主界面的「LLM 识别」后，用下面的接口读取截图中的玩家名。")
        card, card_layout = self._card()
        card_layout.addWidget(self._section("接口"))
        form = QGridLayout()
        form.setHorizontalSpacing(12)
        form.setVerticalSpacing(10)
        form.setColumnStretch(1, 1)

        self.base_edit = self._field("http://127.0.0.1:3425/v1")
        self.key_edit = self._field("本地接口可留空，云端服务填服务商 Key")
        self.key_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.model_edit = self._field("例如 auto/glm-5.3-flash")
        self.reason_box = QComboBox()
        self.reason_box.setObjectName("settingsCombo")
        for level in settings.REASONING_LEVELS:
            self.reason_box.addItem(settings.REASONING_LABELS[level], level)

        self.show_btn = _button("显示", "ghost")
        self.show_btn.setFixedWidth(52)
        self.show_btn.clicked.connect(self._toggle_key)
        self.fetch_btn = _button("获取模型")
        self.fetch_btn.clicked.connect(self._fetch_models)
        self.test_btn = _button("测试连接")
        self.test_btn.clicked.connect(self._test)

        self.model_list = QListWidget()
        self.model_list.setMaximumHeight(132)
        self.model_list.itemDoubleClicked.connect(self._choose_model)
        self.model_list.hide()

        form.addWidget(self._label("接口地址"), 0, 0)
        form.addWidget(self.base_edit, 0, 1, 1, 2)
        form.addWidget(self._label("API 密钥"), 1, 0)
        form.addWidget(self.key_edit, 1, 1)
        form.addWidget(self.show_btn, 1, 2, Qt.AlignmentFlag.AlignLeft)
        form.addWidget(self._label("模型"), 2, 0)
        form.addWidget(self.model_edit, 2, 1)
        form.addWidget(self.fetch_btn, 2, 2, Qt.AlignmentFlag.AlignLeft)
        form.addWidget(self._label("思考强度"), 3, 0)
        form.addWidget(self.reason_box, 3, 1, 1, 2)
        form.addWidget(self.model_list, 4, 1, 1, 2)
        card_layout.addLayout(form)
        reason_hint = QLabel("选择“低/中/高”后，请求里会带上 reasoning_effort；“默认”表示不额外设置。")
        reason_hint.setObjectName("hint")
        reason_hint.setWordWrap(True)
        card_layout.addWidget(reason_hint)
        model_hint = QLabel("国模推荐 Kimi K3.1 Pro，任意档位，OCR 很强，生僻字和符号都准；"
                            "其他厂国模基本都不行，国外御三家没测。")
        model_hint.setObjectName("hint")
        model_hint.setWordWrap(True)
        card_layout.addWidget(model_hint)
        layout.addWidget(card)

        card, card_layout = self._card()
        card_layout.addWidget(self._section("连接测试"))
        self.status_label = QLabel()
        self.status_label.setObjectName("settingsStatus")
        self.status_label.setWordWrap(True)
        self.status_label.setMinimumWidth(300)
        test_row = QHBoxLayout()
        test_row.setSpacing(12)
        test_row.addWidget(self.test_btn)
        test_row.addWidget(self.status_label, 1)
        card_layout.addLayout(test_row)
        hint = QLabel("接口需兼容 OpenAI 的 /chat/completions 与 /models。")
        hint.setObjectName("hint")
        hint.setWordWrap(True)
        card_layout.addWidget(hint)
        layout.addWidget(card)

        card, card_layout = self._card()
        card_layout.addWidget(self._section("Token 用量"))
        self.usage_label = QLabel()
        self.usage_label.setObjectName("hint")
        self.usage_label.setWordWrap(True)
        refresh_btn = _button("刷新", "ghost")
        refresh_btn.clicked.connect(self._refresh_usage)
        reset_btn = _button("清零", "danger")
        reset_btn.clicked.connect(self._reset_usage)
        usage_row = QHBoxLayout()
        usage_row.setSpacing(8)
        usage_row.addWidget(self.usage_label, 1)
        usage_row.addWidget(refresh_btn)
        usage_row.addWidget(reset_btn)
        card_layout.addLayout(usage_row)
        usage_hint = QLabel("统计识别截图、测试连接和胜率分析的调用量，每天重新累计。")
        usage_hint.setObjectName("hint")
        usage_hint.setWordWrap(True)
        card_layout.addWidget(usage_hint)
        layout.addWidget(card)
        layout.addStretch(1)
        self._set_status("尚未测试连接")
        self._refresh_usage()
        return page

    def _about_page(self):
        page, layout = self._page("关于", "版本信息、开源仓库与数据来源。")
        card, card_layout = self._card()
        row = QHBoxLayout()
        row.setSpacing(14)
        icon = QLabel()
        pixmap = QIcon(str(_resource("DakanuQuery.ico"))).pixmap(96, 96)
        if not pixmap.isNull():
            icon.setPixmap(pixmap.scaled(56, 56, Qt.AspectRatioMode.KeepAspectRatio,
                                         Qt.TransformationMode.SmoothTransformation))
        titles = QVBoxLayout()
        titles.setSpacing(3)
        name = QLabel(APP_NAME)
        name.setObjectName("aboutName")
        meta = QLabel(f"{VERSION} · AGPL-3.0 开源")
        meta.setObjectName("hint")
        titles.addWidget(name)
        titles.addWidget(meta)
        row.addWidget(icon)
        row.addLayout(titles)
        row.addStretch(1)
        card_layout.addLayout(row)
        layout.addWidget(card)

        card, card_layout = self._card()
        card_layout.addWidget(self._section("链接"))
        self.github_icon = QLabel()
        github_titles = QVBoxLayout()
        github_titles.setSpacing(2)
        github_name = QLabel("GitHub 开源仓库")
        github_name.setObjectName("settingsSection")
        github_url = QLabel(GITHUB_URL)
        github_url.setObjectName("hint")
        github_url.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        github_titles.addWidget(github_name)
        github_titles.addWidget(github_url)
        github_open = _button("打开", "link")
        github_open.clicked.connect(lambda: self._open_url(GITHUB_URL))
        github_row = QHBoxLayout()
        github_row.setSpacing(12)
        github_row.addWidget(self.github_icon)
        github_row.addLayout(github_titles, 1)
        github_row.addWidget(github_open)
        card_layout.addLayout(github_row)

        self.dakanu_icon = QLabel()
        dakanu_titles = QVBoxLayout()
        dakanu_titles.setSpacing(2)
        dakanu_name = QLabel("dakanu.cn")
        dakanu_name.setObjectName("settingsSection")
        dakanu_desc = QLabel("战绩数据来源，感谢其公开接口")
        dakanu_desc.setObjectName("hint")
        dakanu_titles.addWidget(dakanu_name)
        dakanu_titles.addWidget(dakanu_desc)
        dakanu_open = _button("打开", "link")
        dakanu_open.clicked.connect(lambda: self._open_url(DAKANU_URL))
        dakanu_row = QHBoxLayout()
        dakanu_row.setSpacing(12)
        dakanu_row.addWidget(self.dakanu_icon)
        dakanu_row.addLayout(dakanu_titles, 1)
        dakanu_row.addWidget(dakanu_open)
        card_layout.addLayout(dakanu_row)
        layout.addWidget(card)

        card, card_layout = self._card()
        card_layout.addWidget(self._section("致谢"))
        thanks = QLabel(
            "本程序的战绩数据来自 dakanu.cn 的公开接口，感谢站方长期维护。"
            "程序与 dakanu.cn 无隶属关系。")
        thanks.setObjectName("hint")
        thanks.setWordWrap(True)
        card_layout.addWidget(thanks)
        license_btn = _button("查看 AGPL-3.0 开源协议", "link")
        license_btn.clicked.connect(lambda: self._open_url(LICENSE_URL))
        card_layout.addWidget(license_btn, 0, Qt.AlignmentFlag.AlignLeft)
        layout.addWidget(card)
        layout.addStretch(1)
        return page

    def _footer(self):
        footer = QFrame()
        footer.setObjectName("settingsFooter")
        layout = QHBoxLayout(footer)
        layout.setContentsMargins(0, 12, 0, 0)
        layout.setSpacing(8)
        self.reset_btn = _button("恢复默认", "ghost")
        self.reset_btn.clicked.connect(self._reset)
        layout.addWidget(self.reset_btn)
        layout.addStretch(1)
        cancel = _button("取消")
        cancel.clicked.connect(self.reject)
        save = _button("保存", "primary")
        save.clicked.connect(self._save)
        layout.addWidget(cancel)
        layout.addWidget(save)
        return footer

    # 字段 ----------------------------------------------------------------
    @staticmethod
    def _label(text):
        label = QLabel(text)
        label.setObjectName("fieldLabel")
        label.setFixedWidth(74)
        return label

    @staticmethod
    def _field(placeholder):
        edit = QLineEdit()
        edit.setObjectName("settingsField")
        edit.setPlaceholderText(placeholder)
        edit.setMinimumHeight(34)
        return edit

    def _load_fields(self):
        config = settings.load()
        self.base_edit.setText(config["base_url"])
        self.key_edit.setText(config["api_key"])
        self.model_edit.setText(config["model"])
        index = self.reason_box.findData(config.get("reasoning", "default"))
        self.reason_box.setCurrentIndex(max(0, index))
        self._refresh_usage()
        self.tray_box.setChecked(config["minimize_to_tray"])
        index = self.sound_box.findData(sounds.normalize(config["success_sound"]))
        self.sound_box.setCurrentIndex(max(0, index))
        self._ocr_fixes = dict(config["ocr_fixes"])
        self._refresh_fix_list()
        self._mode = config["theme_mode"]
        self._accent = config["accent"]
        self.mode_cards.set_mode(self._mode)
        self.swatches.set_accent(self._accent)
        self._pal = theme.palette(self._mode, self._accent)
        self.blur_slider.setValue(config["background_blur"])
        self.dim_slider.setValue(config["background_dim"])
        self._refresh_background()

    def _preview_sound(self):
        sounds.play(self.sound_box.currentData())

    def _refresh_usage(self):
        self.usage_label.setText(settings.usage_text())

    def _reset_usage(self):
        config = settings.load()
        config["llm_usage"] = {}
        try:
            settings.save(config)
        except OSError:
            self.usage_label.setText("无法写入设置文件，用量没有清零")
            return
        self._refresh_usage()

    def _refresh_fix_list(self):
        self.fix_list.blockSignals(True)
        self.fix_list.clear()
        for source, target in self._ocr_fixes.items():
            item = QListWidgetItem(f"{source}  →  {target}")
            item.setData(Qt.ItemDataRole.UserRole, source)
            self.fix_list.addItem(item)
        self.fix_list.blockSignals(False)
        self._update_fix_buttons()

    def _update_fix_buttons(self):
        if hasattr(self, "fix_delete_btn"):
            self.fix_delete_btn.setEnabled(self.fix_list.currentItem() is not None)

    def _add_fix(self):
        source = self.fix_from.text()
        target = self.fix_to.text()
        if not source or not target:
            self.fix_hint.setText("请填写原字符和修正后的字符")
            return
        if source == target:
            self.fix_hint.setText("原字符和修正字符不能相同")
            return
        self._ocr_fixes[source] = target
        self.fix_from.clear()
        self.fix_to.clear()
        self.fix_hint.setText(f"已添加 {source}→{target}，保存后生效")
        self._refresh_fix_list()
        for index in range(self.fix_list.count()):
            item = self.fix_list.item(index)
            if item.data(Qt.ItemDataRole.UserRole) == source:
                self.fix_list.setCurrentRow(index)
                break

    def _delete_fix(self):
        item = self.fix_list.currentItem()
        if item is None:
            self.fix_hint.setText("请先选中要删除的规则")
            return
        source = item.data(Qt.ItemDataRole.UserRole)
        self._ocr_fixes.pop(source, None)
        self.fix_hint.setText("已删除，保存后生效")
        self._refresh_fix_list()

    def _current(self):
        return {
            "base_url": self.base_edit.text().strip(),
            "api_key": self.key_edit.text().strip(),
            "model": self.model_edit.text().strip(),
            "reasoning": self.reason_box.currentData() or "default",
            "minimize_to_tray": self.tray_box.isChecked(),
            "success_sound": self.sound_box.currentData() or sounds.DEFAULT,
            "theme_mode": self.mode_cards.mode(),
            "accent": self.swatches.accent(),
            "background_blur": self.blur_slider.value(),
            "background_dim": self.dim_slider.value(),
            "ocr_fixes": dict(self._ocr_fixes),
        }

    def _system_scheme_changed(self, *_):
        if self.mode_cards.mode() == "system":
            self._preview()

    def _preview(self, *_):
        previous = getattr(self, "_theme_veil", None)
        if previous is not None:
            try:
                previous.hide()
                previous.deleteLater()
            except RuntimeError:
                pass
            self._theme_veil = None
        mode = self.mode_cards.mode()
        accent = self.swatches.accent()
        old_effective = theme.effective_mode(self._mode)
        new_effective = theme.effective_mode(mode)
        old_pixmap = None
        center = None
        if self.isVisible() and old_effective != new_effective:
            old_pixmap = self.grab()
            center = self.mode_cards.selected_center(self)
        self._mode = mode
        self._accent = accent
        self._pal = theme.palette(mode, accent)
        parent = self.parent()
        if hasattr(parent, "preview_theme"):
            parent.preview_theme(mode, accent)
        else:
            app = QApplication.instance()
            if app is not None:
                theme.apply(app, self._pal)
        self._apply_palette(self._pal)
        if old_pixmap is not None and center is not None:
            self._theme_veil = play_veil(
                self, old_pixmap, center, new_effective == "dark")

    def _apply_palette(self, pal):
        self._pal = pal
        self.mode_cards.set_palette(pal)
        self.swatches.set_palette(pal)
        if hasattr(self, "github_icon"):
            self.github_icon.setPixmap(
                theme.tinted_icon(_resource("github.png"), pal["text_dim"]).pixmap(20, 20))
            self.dakanu_icon.setPixmap(
                theme.tinted_icon(_resource("globe.png"), pal["link"]).pixmap(20, 20))
        self._set_status(self._status_text, self._status_kind)
        theme.apply_titlebar(self, pal)

    def _validate(self):
        config = self._current()
        if not config["base_url"].startswith(("http://", "https://")):
            self.nav.setCurrentRow(2)
            self._set_status("接口地址需要以 http:// 或 https:// 开头", "error")
            self.base_edit.setFocus()
            return None
        if not config["model"]:
            self.nav.setCurrentRow(2)
            self._set_status("请填写模型 ID", "error")
            self.model_edit.setFocus()
            return None
        return config

    # LLM 交互 ------------------------------------------------------------
    def _toggle_key(self):
        hidden = self.key_edit.echoMode() == QLineEdit.EchoMode.Password
        self.key_edit.setEchoMode(
            QLineEdit.EchoMode.Normal if hidden else QLineEdit.EchoMode.Password)
        self.show_btn.setText("隐藏" if hidden else "显示")

    def _fetch_models(self):
        if self._busy:
            return
        config = self._current()
        if not config["base_url"].startswith(("http://", "https://")):
            self._set_status("请先填写正确的接口地址", "error")
            return
        self._set_busy(True, "正在读取模型列表…")

        def job():
            try:
                self._bridge.models_ready.emit(llm_ocr.list_models(config))
            except Exception as error:  # 后台任务不能把异常抛到界面线程
                self._bridge.models_failed.emit(str(error))

        threading.Thread(target=job, daemon=True).start()

    def _on_models(self, models):
        self._set_busy(False)
        self.model_list.clear()
        if not models:
            self.model_list.hide()
            self._set_status("接口没有返回可用模型", "error")
            return
        self.model_list.addItems(models)
        self.model_list.show()
        current = self.model_edit.text().strip()
        for index in range(self.model_list.count()):
            if self.model_list.item(index).text() == current:
                self.model_list.setCurrentRow(index)
                break
        self._set_status(f"获取到 {len(models)} 个模型，双击列表即可选用", "ok")

    def _on_models_failed(self, message):
        self._set_busy(False)
        self._set_status(message, "error")

    def _choose_model(self, item):
        self.model_edit.setText(item.text())
        self.model_list.hide()
        self._set_status(f"已选择模型 {item.text()}", "ok")

    def _test(self):
        if self._busy:
            return
        config = self._validate()
        if not config:
            return
        self._set_busy(True, "正在测试连接…（会发送一张 48×48 的测试图）")

        def job():
            try:
                self._bridge.test_ready.emit(llm_ocr.test_connection(config))
            except Exception as error:
                self._bridge.test_failed.emit(str(error))

        threading.Thread(target=job, daemon=True).start()

    def _on_test_ready(self, result):
        self._set_busy(False)
        self._set_status(f"连接成功 · {result['elapsed']:.1f} 秒 · 模型已响应", "ok")

    def _on_test_failed(self, message):
        self._set_busy(False)
        self._set_status(message, "error")

    def _set_busy(self, busy, message=None):
        self._busy = busy
        self.fetch_btn.setEnabled(not busy)
        self.test_btn.setEnabled(not busy)
        if message:
            self._set_status(message, "busy")

    def _set_status(self, text, kind="muted"):
        self._status_text = text
        self._status_kind = kind
        colors = {
            "muted": self._pal["text_dim"],
            "busy": self._pal["warn"],
            "ok": self._pal["success"],
            "error": self._pal["danger"],
        }
        if hasattr(self, "status_label"):
            self.status_label.setText("● " + text)
            self.status_label.setStyleSheet(
                f"color: {colors.get(kind, colors['muted'])}; font-size: 12px;")

    # 动作 ----------------------------------------------------------------
    def _reset(self):
        config = settings.defaults()
        self.base_edit.setText(config["base_url"])
        self.key_edit.setText("")
        self.model_edit.setText(config["model"])
        self.reason_box.setCurrentIndex(max(0, self.reason_box.findData(config["reasoning"])))
        self.tray_box.setChecked(False)
        self.sound_box.setCurrentIndex(
            max(0, self.sound_box.findData(config["success_sound"])))
        self._ocr_fixes = dict(config["ocr_fixes"])
        self._refresh_fix_list()
        self.fix_hint.setText("内置：ゝ→丶，о→o")
        self.model_list.hide()
        self.mode_cards.set_mode(config["theme_mode"])
        self.swatches.set_accent(config["accent"])
        self.blur_slider.setValue(config["background_blur"])
        self.dim_slider.setValue(config["background_dim"])
        self._refresh_background()
        self._set_status("已恢复默认值，点击保存后生效", "muted")
        self._preview()

    def _save(self):
        config = self._validate()
        if not config:
            return
        settings.save(config)
        self._background_saved = backdrop.snapshot()
        self.accept()

    def reject(self):
        # 取消时把背景图也还原回去（滑块和主题由主窗口按原来的设置重画）
        backdrop.restore(self._background_saved)
        super().reject()

    def _open_data_folder(self):
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(storage.data_folder())))

    @staticmethod
    def _open_url(url):
        QDesktopServices.openUrl(QUrl(url))

    def showEvent(self, event):
        super().showEvent(event)
        theme.apply_titlebar(self, self._pal)


def _button(text, kind=None):
    button = QPushButton(text)
    if kind:
        button.setProperty("kind", kind)
    button.setCursor(cursor_theme.hand())
    return button
