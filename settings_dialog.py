"""设置对话框：LLM 接口配置、连接测试与窗口选项。"""
import ctypes
import sys
import threading
from pathlib import Path

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (
    QCheckBox, QDialog, QFrame, QGridLayout, QHBoxLayout, QLabel, QLineEdit,
    QListWidget, QPushButton, QVBoxLayout,
)

import cursor_theme
import llm_ocr
import settings


def _resource(name):
    base = getattr(sys, "_MEIPASS", None)
    root = Path(base) if base else Path(__file__).resolve().parent
    return root / name


class _Bridge(QObject):
    models_ready = Signal(object)
    models_failed = Signal(str)
    test_ready = Signal(object)
    test_failed = Signal(str)


class SettingsDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("设置")
        self.setModal(True)
        self.setMinimumWidth(660)
        self._busy = False
        self._bridge = _Bridge()
        self._bridge.models_ready.connect(self._on_models)
        self._bridge.models_failed.connect(self._on_models_failed)
        self._bridge.test_ready.connect(self._on_test_ready)
        self._bridge.test_failed.connect(self._on_test_failed)
        self._build()
        self._load_fields()
        self._apply_dark_titlebar()

    def _build(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 20, 24, 16)
        root.setSpacing(14)

        head = QHBoxLayout()
        head.setSpacing(10)
        gear = QLabel()
        pixmap = QIcon(str(_resource("DakanuQuery.ico"))).pixmap(56, 56)
        if not pixmap.isNull():
            gear.setPixmap(pixmap.scaled(28, 28, Qt.AspectRatioMode.KeepAspectRatio,
                                         Qt.TransformationMode.SmoothTransformation))
        head.addWidget(gear, 0, Qt.AlignmentFlag.AlignTop)
        titles = QVBoxLayout()
        titles.setSpacing(2)
        title = QLabel("LLM 识别设置")
        title.setObjectName("dlgTitle")
        desc = QLabel("勾选主界面的「LLM 识别」后，用下面的接口读取截图中的玩家名")
        desc.setObjectName("hint")
        titles.addWidget(title)
        titles.addWidget(desc)
        head.addLayout(titles)
        head.addStretch(1)
        root.addLayout(head)

        card = QFrame()
        card.setObjectName("card")
        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(18, 16, 18, 16)
        card_layout.setSpacing(10)
        form = QGridLayout()
        form.setHorizontalSpacing(12)
        form.setVerticalSpacing(10)
        form.setColumnStretch(1, 1)

        self.base_edit = self._field("http://127.0.0.1:3425/v1")
        self.key_edit = self._field("本地接口可留空，云端服务填服务商 Key")
        self.key_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.model_edit = self._field("例如 auto/glm-5.3-flash")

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

        self.status_label = QLabel("尚未测试连接")
        self.status_label.setObjectName("settingsStatus")
        self.status_label.setWordWrap(True)
        self.status_label.setMinimumWidth(300)

        form.addWidget(self._label("接口地址"), 0, 0)
        form.addWidget(self.base_edit, 0, 1, 1, 2)
        form.addWidget(self._label("API 密钥"), 1, 0)
        form.addWidget(self.key_edit, 1, 1)
        form.addWidget(self.show_btn, 1, 2, Qt.AlignmentFlag.AlignLeft)
        form.addWidget(self._label("模型"), 2, 0)
        form.addWidget(self.model_edit, 2, 1)
        form.addWidget(self.fetch_btn, 2, 2, Qt.AlignmentFlag.AlignLeft)
        form.addWidget(self.model_list, 3, 1, 1, 2)
        card_layout.addLayout(form)
        test_row = QHBoxLayout()
        test_row.setSpacing(12)
        test_row.addWidget(self.test_btn)
        test_row.addWidget(self.status_label, 1)
        card_layout.addLayout(test_row)
        hint = QLabel("接口需兼容 OpenAI 的 /chat/completions 与 /models")
        hint.setObjectName("hint")
        card_layout.addWidget(hint)
        root.addWidget(card)

        window_card = QFrame()
        window_card.setObjectName("card")
        window_layout = QVBoxLayout(window_card)
        window_layout.setContentsMargins(18, 14, 18, 14)
        window_layout.setSpacing(8)
        window_title = QLabel("窗口")
        window_title.setObjectName("section")
        self.tray_box = QCheckBox("最小化到托盘")
        check_icon = _resource("check.png")
        if check_icon.exists():
            self.tray_box.setStyleSheet(
                'QCheckBox::indicator:checked { image: url("%s"); }'
                % str(check_icon).replace("\\", "/"))
        tray_hint = QLabel("勾选后最小化会收进系统托盘，双击托盘图标恢复；不勾选时正常最小化到任务栏。")
        tray_hint.setObjectName("hint")
        tray_hint.setWordWrap(True)
        window_layout.addWidget(window_title)
        window_layout.addWidget(self.tray_box)
        window_layout.addWidget(tray_hint)
        root.addWidget(window_card)

        footer = QHBoxLayout()
        self.reset_btn = _button("恢复默认", "ghost")
        self.reset_btn.clicked.connect(self._reset)
        footer.addWidget(self.reset_btn)
        footer.addStretch(1)
        cancel_btn = _button("取消")
        cancel_btn.clicked.connect(self.reject)
        save_btn = _button("保存", "primary")
        save_btn.clicked.connect(self._save)
        footer.addWidget(cancel_btn)
        footer.addWidget(save_btn)
        root.addLayout(footer)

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
        self.tray_box.setChecked(config["minimize_to_tray"])

    def _current(self):
        return {
            "base_url": self.base_edit.text().strip(),
            "api_key": self.key_edit.text().strip(),
            "model": self.model_edit.text().strip(),
            "minimize_to_tray": self.tray_box.isChecked(),
        }

    def _validate(self):
        config = self._current()
        if not config["base_url"].startswith(("http://", "https://")):
            self._set_status("接口地址需要以 http:// 或 https:// 开头", "error")
            self.base_edit.setFocus()
            return None
        if not config["model"]:
            self._set_status("请填写模型 ID", "error")
            self.model_edit.setFocus()
            return None
        return config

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
        self.adjustSize()

    def _on_models_failed(self, message):
        self._set_busy(False)
        self._set_status(message, "error")

    def _choose_model(self, item):
        self.model_edit.setText(item.text())
        self.model_list.hide()
        self._set_status(f"已选择模型 {item.text()}", "ok")
        self.adjustSize()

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
        colors = {"muted": "#8E8E8E", "busy": "#FFD56B", "ok": "#6CCB5F", "error": "#FF99A4"}
        self.status_label.setText("● " + text)
        self.status_label.setStyleSheet(
            f"color: {colors.get(kind, colors['muted'])}; font-size: 12px;")

    def _reset(self):
        config = settings.defaults()
        self.base_edit.setText(config["base_url"])
        self.key_edit.setText("")
        self.model_edit.setText(config["model"])
        self.tray_box.setChecked(False)
        self.model_list.hide()
        self._set_status("已恢复默认值，点击保存后生效", "muted")

    def _save(self):
        config = self._validate()
        if not config:
            return
        settings.save(config)
        self.accept()

    def _apply_dark_titlebar(self):
        try:
            hwnd = int(self.winId())
            value = ctypes.c_int(1)
            ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, 20, ctypes.byref(value), 4)
        except (AttributeError, OSError):
            pass


def _button(text, kind=None):
    button = QPushButton(text)
    if kind:
        button.setProperty("kind", kind)
    button.setCursor(cursor_theme.hand())
    return button
