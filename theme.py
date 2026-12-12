"""深浅色主题、强调色与 Windows 标题栏配色。"""
import ctypes
import sys
from pathlib import Path
from string import Template

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (
    QColor, QGuiApplication, QIcon, QPainter, QPalette, QPen, QPixmap,
)

MODES = ("system", "light", "dark")
DEFAULT_MODE = "system"

# 段位文字的颜色分组：低段位退后，越往上越显眼
TIER_GROUPS = (
    ("至纯", "low"), ("分子", "low"), ("原子", "low"),
    ("质子", "mid"), ("中子", "mid"), ("电子", "mid"),
    ("夸克", "high"), ("超弦", "apex"), ("奇点", "peak"),
)

ACCENTS = [
    {"key": "cyan", "name": "青", "base": "#4CC2FF", "ink": "#04222F"},
    {"key": "violet", "name": "紫", "base": "#A78BFA", "ink": "#1B1230"},
    {"key": "pink", "name": "粉", "base": "#FF7AB6", "ink": "#33101F"},
    {"key": "mint", "name": "薄荷", "base": "#5FE0B7", "ink": "#05281D"},
    {"key": "amber", "name": "琥珀", "base": "#FFB86B", "ink": "#2E1A05"},
]
DEFAULT_ACCENT = "cyan"


def accent(key):
    return next((item for item in ACCENTS if item["key"] == key), ACCENTS[0])


def system_is_light():
    try:
        return QGuiApplication.styleHints().colorScheme() == Qt.ColorScheme.Light
    except (AttributeError, RuntimeError):
        return False


def effective_mode(mode):
    if mode in ("light", "dark"):
        return mode
    return "light" if system_is_light() else "dark"


def _mix(bg, color, amount):
    first, second = QColor(bg), QColor(color)
    return QColor(
        round(first.red() + (second.red() - first.red()) * amount),
        round(first.green() + (second.green() - first.green()) * amount),
        round(first.blue() + (second.blue() - first.blue()) * amount),
    ).name()


def palette(mode, accent_key):
    mode = effective_mode(mode)
    chosen = accent(accent_key)
    base = chosen["base"]
    if mode == "dark":
        values = {
            "bg_top": "#1E2024", "bg_bottom": "#16171A",
            "card": "#25272C", "card_border": "#34373E", "sidebar_bg": "#1B1D21",
            "text": "#E9EBEF", "text_dim": "#969BA6", "title": "#FFFFFF",
            "status_text": "#C8CCD4", "checkbox_text": "#C8CCD4",
            "input_bg": "#2B2E34", "input_border": "#42464F",
            "button_bg": "#2C2F35", "button_hover": "#383C44",
            "button_pressed": "#434852", "button_border": "#3D4149",
            "disabled_text": "#6B7079", "disabled_bg": "#26282D",
            "ghost_hover": "#2E3138",
            "danger": "#FF8A99", "success": "#6CCB5F", "warn": "#FFD56B",
            "list_bg": "#1F2126", "list_hover": "#2E3138",
            "table_bg": "#1F2126", "table_alt": "#232629",
            "header_bg": "#25272C", "header_border": "#353942", "header_text": "#B9BEC8",
            "preview_bg": "#1C1E22", "scroll": "#4E535C", "scroll_hover": "#666C77",
            "dialog_bg": "#1F2126", "msg_bg": "#25272C",
            "tooltip_bg": "#2E3138", "tooltip_text": "#FFFFFF", "tooltip_border": "#42464F",
            "menu_bg": "#25272C", "menu_border": "#42464F", "nav_hover": "#2B2E35",
            "link": base, "segment_bg": "#2A2D33",
            "segment_indicator": _mix("#2A2D33", base, 0.35),
            "nav_selected": _mix("#1F2126", base, 0.22), "nav_selected_text": "#FFFFFF",
            "selected": _mix("#1F2126", base, 0.24), "selected_text": "#FFFFFF",
            "accent_disabled_bg": _mix("#26282D", base, 0.16),
            "accent_disabled_text": "#6E7B82",
            "tier": {"low": "#8B909B", "mid": "#E9EBEF", "high": "#7CC4FF",
                     "apex": "#B79CFF", "peak": "#F5C451"},
            "flash": ["#3b2f6b", "#2c3f8f", "#1f6f6a", "#5c6420",
                      "#8a4322", "#7a2450", "#4d247a"],
        }
        values["accent_hover"] = QColor(base).lighter(108).name()
        values["accent_pressed"] = QColor(base).darker(112).name()
    else:
        values = {
            "bg_top": "#F7F8FA", "bg_bottom": "#EDEFF3",
            "card": "#FFFFFF", "card_border": "#E1E5EB", "sidebar_bg": "#F2F4F7",
            "text": "#1F2328", "text_dim": "#6B7280", "title": "#101318",
            "status_text": "#565C66", "checkbox_text": "#3A3F47",
            "input_bg": "#FFFFFF", "input_border": "#D5DAE1",
            "button_bg": "#FFFFFF", "button_hover": "#F2F5F8",
            "button_pressed": "#E7EBF0", "button_border": "#D5DAE1",
            "disabled_text": "#A5ABB4", "disabled_bg": "#F2F4F7",
            "ghost_hover": "#ECEFF3",
            "danger": "#D9435A", "success": "#2E8B3D", "warn": "#B7791F",
            "list_bg": "#FFFFFF", "list_hover": "#F1F4F8",
            "table_bg": "#FFFFFF", "table_alt": "#FAFBFC",
            "header_bg": "#F6F8FA", "header_border": "#E3E7ED", "header_text": "#59606B",
            "preview_bg": "#F8FAFC", "scroll": "#C3C9D2", "scroll_hover": "#A5ACB6",
            "dialog_bg": "#F5F7F9", "msg_bg": "#FFFFFF",
            "tooltip_bg": "#FFFFFF", "tooltip_text": "#1F2328", "tooltip_border": "#D5DAE1",
            "menu_bg": "#FFFFFF", "menu_border": "#D5DAE1", "nav_hover": "#E9EDF2",
            "link": QColor(base).darker(118).name(), "segment_bg": "#EBEEF2",
            "segment_indicator": _mix("#EBEEF2", base, 0.35),
            "nav_selected": _mix("#F2F4F7", base, 0.22), "nav_selected_text": "#101318",
            "selected": _mix("#FFFFFF", base, 0.20), "selected_text": "#101318",
            "accent_disabled_bg": _mix("#EDF0F4", base, 0.18),
            "accent_disabled_text": "#9AA1AB",
            "tier": {"low": "#878E9A", "mid": "#1F2328", "high": "#1A6FD6",
                     "apex": "#6F45D8", "peak": "#A67200"},
            "flash": ["#EEE8FF", "#E2EDFF", "#DDF6EF", "#F3F6DC",
                      "#FFEBDD", "#FFE3EE", "#ECE4FF"],
        }
        values["accent_hover"] = QColor(base).darker(106).name()
        values["accent_pressed"] = QColor(base).darker(114).name()

    values.update({
        "accent": base,
        "accent_ink": chosen["ink"],
        "accent_key": chosen["key"],
        "mode": mode,
        "is_dark": mode == "dark",
        "titlebar_bg": values["bg_top"],
        "titlebar_text": values["title"],
        "titlebar_border": values["card_border"],
        # 对战名单上下两队底色（1-5 行 / 6-10 行），色条用更实的一档
        "team_top": _mix(values["table_bg"], "#4C8DFF", 0.16 if mode == "dark" else 0.10),
        "team_bottom": _mix(values["table_bg"], "#FF6B57", 0.16 if mode == "dark" else 0.10),
        "team_top_bar": "#5B9BFF" if mode == "dark" else "#2F6FE0",
        "team_bottom_bar": "#FF7A66" if mode == "dark" else "#E04A36",
    })
    return values


def tier_color(pal, label):
    """段位文字的颜色：未定级和低段位用次要色，超弦、奇点单独上色。"""
    if not label:
        return pal["text_dim"]
    for name, group in TIER_GROUPS:
        if label.startswith(name):
            return pal["tier"][group]
    return pal["text_dim"]


def _alpha(hex_color, opacity):
    """把 #RRGGBB 和不透明度（0-1）拼成 Qt 认的 #AARRGGBB。"""
    color = QColor(hex_color)
    return "#%02X%02X%02X%02X" % (
        round(max(0.0, min(1.0, opacity)) * 255),
        color.red(), color.green(), color.blue())


def glass(pal, on=False):
    """铺了背景图之后，卡片和控件改成半透明，让背景透出来。

    没有背景图时原样返回，保证默认界面和以前一模一样。
    """
    if not on:
        return dict(pal)
    values = dict(pal)
    card = pal["card"]
    values.update({
        # 深色下 0.72 才刚好能读，浅色下 0.80 保住白底的通透感
        "card": _alpha(card, 0.72 if pal["is_dark"] else 0.80),
        "card_border": _alpha(pal["card_border"], 0.85),
        "bg_top": _alpha(pal["bg_top"], 0.0),
        "bg_bottom": _alpha(pal["bg_bottom"], 0.0),
        "sidebar_bg": _alpha(pal["sidebar_bg"], 0.66),
        "list_bg": _alpha(pal["list_bg"], 0.55),
        "list_hover": _alpha(pal["list_hover"], 0.72),
        "table_bg": _alpha(pal["table_bg"], 0.55),
        "table_alt": _alpha(pal["table_alt"], 0.55),
        "header_bg": _alpha(pal["header_bg"], 0.72),
        "header_border": _alpha(pal["header_border"], 0.85),
        "preview_bg": _alpha(pal["preview_bg"], 0.55),
        "input_bg": _alpha(pal["input_bg"], 0.66),
        "input_border": _alpha(pal["input_border"], 0.85),
        "button_bg": _alpha(pal["button_bg"], 0.72),
        "button_hover": _alpha(pal["button_hover"], 0.88),
        "button_pressed": _alpha(pal["button_pressed"], 0.94),
        "button_border": _alpha(pal["button_border"], 0.85),
        "disabled_bg": _alpha(pal["disabled_bg"], 0.55),
        "ghost_hover": _alpha(pal["ghost_hover"], 0.72),
        "tooltip_bg": _alpha(pal["tooltip_bg"], 0.96),
        "menu_bg": _alpha(pal["menu_bg"], 0.96),
        "msg_bg": _alpha(pal["msg_bg"], 0.92),
        # 两队底色跟着表底一起变透明，不然会在半透明表里透出一块实色
        "team_top": _alpha(pal["team_top"], 0.78),
        "team_bottom": _alpha(pal["team_bottom"], 0.78),
        "team_top_bar": _alpha(pal["team_top_bar"], 0.9),
        "team_bottom_bar": _alpha(pal["team_bottom_bar"], 0.9),
    })
    return values


QSS = Template("""
QWidget { color: $text; font-family: "Microsoft YaHei UI", "Segoe UI"; }
QWidget#root { background: qlineargradient(x1:0, y1:0, x2:0.4, y2:1,
                                           stop:0 $bg_top, stop:1 $bg_bottom);
               border: 1px solid $root_border; }
QLabel#title { font-size: 24px; font-weight: 600; color: $title; }
QLabel#desc { font-size: 12px; color: $text_dim; }
QLabel#section { font-size: 13px; font-weight: 600; color: $text; }
QLabel#hint { font-size: 12px; color: $text_dim; }
QLabel#legend { font-size: 12px; color: $text_dim; }
QLabel#legendTop { background: $team_top_bar; border-radius: 2px; }
QLabel#legendBottom { background: $team_bottom_bar; border-radius: 2px; }
QLabel#credit { font-size: 12px; color: $text_dim; }
QLabel#footerStatus { font-size: 12px; color: $status_text; }
QLabel#version { font-size: 12px; color: $text_dim; }
QFrame#iconBadge { background: $card; border: 1px solid $card_border; border-radius: 13px; }
QFrame#toolbarDivider { background: $card_border; border: 0; }
QFrame#card, QFrame#footer { background: $card; border: 1px solid $card_border; border-radius: 12px; }
QSplitter::handle { background: $card_border; border-radius: 2px; }
QSplitter::handle:hover { background: $accent; }
QSplitter#bodySplit::handle:horizontal { margin: 48px 4px; }
QSplitter#mainSplit::handle:vertical { margin: 4px 48px; }
QSplitter#analysisSplit::handle:horizontal { margin: 40px 3px; }
QPushButton { background: $button_bg; color: $text; border: 1px solid $button_border;
              border-radius: 7px; padding: 0 14px; min-height: 32px; font-size: 13px; }
QPushButton:hover { background: $button_hover; border-color: $input_border; }
QPushButton:pressed { background: $button_pressed; }
QPushButton:disabled { color: $disabled_text; background: $disabled_bg; border-color: $card_border; }
QPushButton[kind="primary"] { background: $accent; color: $accent_ink; border: 0;
                              font-weight: 600; padding: 0 20px; }
QPushButton[kind="primary"]:hover { background: $accent_hover; }
QPushButton[kind="primary"]:pressed { background: $accent_pressed; }
QPushButton[kind="primary"]:disabled { background: $accent_disabled_bg;
                                       color: $accent_disabled_text; }
QPushButton[kind="ghost"] { background: transparent; border: 0; color: $link;
                            min-height: 28px; padding: 0 8px; }
QPushButton[kind="ghost"]:hover { background: $ghost_hover; border-radius: 6px; }
QPushButton[kind="ghost"]:disabled { color: $disabled_text; background: transparent; }
QPushButton[kind="chip"] { background: $ghost_hover; color: $link; border: 1px solid $button_border;
                           border-radius: 15px; min-height: 30px; padding: 0 13px; font-size: 12px; }
QPushButton[kind="chip"]:hover { background: $button_hover; border-color: $accent; }
QPushButton[kind="chip"]:disabled { color: $disabled_text; border-color: $card_border; }
QPushButton[kind="symbol"] { background: $button_bg; color: $text; border: 1px solid $card_border;
                             border-radius: 6px; padding: 0; min-height: 24px; font-size: 15px; }
QPushButton[kind="symbol"]:hover { background: $button_hover; border-color: $accent; color: $title; }
QPushButton[kind="symbol"]:disabled { color: $disabled_text; background: $disabled_bg;
                                      border-color: $card_border; }
QPushButton[kind="win"] { background: transparent; border: 0; color: $text_dim; padding: 0;
                          min-height: 24px; border-radius: 5px; font-size: 15px; }
QPushButton[kind="win"]:hover { background: $ghost_hover; color: $title; }
QPushButton[kind="winClose"] { background: transparent; border: 0; color: $text_dim; padding: 0;
                               min-height: 24px; border-radius: 5px; font-size: 14px; }
QPushButton[kind="winClose"]:hover { background: #E81123; color: #FFFFFF; }
QPushButton[kind="danger"] { color: $danger; }
QPushButton[kind="danger"]:disabled { color: $disabled_text; }
QPushButton[kind="icon"] { background: transparent; border: 0; padding: 0;
                           min-height: 24px; border-radius: 7px; }
QPushButton[kind="icon"]:hover { background: $ghost_hover; }
QPushButton[kind="link"] { background: transparent; border: 0; color: $link;
                           padding: 0 4px; min-height: 24px; font-size: 12px; }
QPushButton[kind="link"]:hover { color: $accent_hover; }
QCheckBox { font-size: 13px; color: $checkbox_text; spacing: 8px; }
QCheckBox:disabled { color: $disabled_text; }
QCheckBox::indicator { width: 18px; height: 18px; border-radius: 5px;
                       background: $input_bg; border: 1px solid $input_border; }
QCheckBox::indicator:hover { border-color: $text_dim; }
QCheckBox::indicator:checked { background: $accent; border-color: $accent; }
QSlider::groove:horizontal { background: $input_border; border-radius: 3px; height: 6px; }
QSlider::sub-page:horizontal { background: $accent; border-radius: 3px; height: 6px; }
QSlider::handle:horizontal { background: $title; border: 2px solid $accent; border-radius: 8px;
                             width: 12px; height: 12px; margin: -5px 0; }
QSlider::handle:horizontal:hover { background: $accent; }
QSlider::groove:horizontal:disabled, QSlider::sub-page:horizontal:disabled { background: $card_border; }
QSlider::handle:horizontal:disabled { border-color: $disabled_text; background: $disabled_bg; }
QPushButton#addRow { background: transparent; border: 1px dashed $input_border; color: $text_dim;
                     border-radius: 9px; min-height: 34px; }
QPushButton#addRow:hover { background: $button_hover; border-color: $accent; color: $title; }
QPushButton#addRow:disabled { border-color: $card_border; color: $disabled_text;
                              background: transparent; }
QListWidget { background: $list_bg; border: 1px solid $card_border; border-radius: 10px;
              padding: 5px; outline: none; font-size: 12px; }
QListWidget::item { padding: 10px 9px; border-radius: 7px; color: $text_dim;
                    border-left: 3px solid transparent; }
QListWidget::item:hover { background: $list_hover; color: $text; }
QListWidget::item:selected { background: $selected; color: $selected_text;
                             border-left: 3px solid $accent; }
QTableWidget { background: $table_bg; alternate-background-color: $table_alt; border: 0;
               border-radius: 10px; gridline-color: transparent;
               selection-background-color: $selected; selection-color: $selected_text;
               font-size: 13px; }
QTableWidget::item { padding: 0 8px; }
QTableWidget::item:selected { background: $selected; color: $selected_text; }
QHeaderView::section { background: $header_bg; color: $header_text; padding: 9px 6px;
                       border: 0; border-right: 1px solid $header_border;
                       border-bottom: 1px solid $header_border;
                       font-size: 12px; font-weight: 600; }
QHeaderView::section:hover { background: $button_hover; color: $title; }
QTableCornerButton::section { background: $header_bg; border: 0; }
QPlainTextEdit { background: $preview_bg; border: 1px solid $card_border; border-radius: 10px;
                 color: $text_dim; padding: 9px 12px; font-size: 12px;
                 selection-background-color: $selected; }
QLineEdit { background: $input_bg; color: $title; border: 1px solid $accent;
            border-radius: 4px; padding: 0 4px; selection-background-color: $selected; }
QScrollBar:vertical { background: transparent; width: 10px; margin: 2px; }
QScrollBar::handle:vertical { background: $scroll; border-radius: 4px; min-height: 28px; }
QScrollBar::handle:vertical:hover { background: $scroll_hover; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background: transparent; }
QScrollBar:horizontal { background: transparent; height: 10px; margin: 2px; }
QScrollBar::handle:horizontal { background: $scroll; border-radius: 4px; min-width: 28px; }
QScrollBar::handle:horizontal:hover { background: $scroll_hover; }
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal { width: 0; }
QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal { background: transparent; }
QDialog { background: $dialog_bg; }
QMessageBox { background: $msg_bg; }
QMessageBox QLabel { color: $text; }
QToolTip { background: $tooltip_bg; color: $tooltip_text; border: 1px solid $tooltip_border;
           padding: 4px 8px; }
QMenu { background: $menu_bg; border: 1px solid $menu_border; padding: 4px; }
QMenu::item { padding: 6px 24px; border-radius: 4px; }
QMenu::item:selected { background: $selected; color: $selected_text; }
QMenu::separator { height: 1px; background: $card_border; margin: 4px 8px; }
QFrame#settingsSidebar { background: $sidebar_bg; border: 0;
                         border-right: 1px solid $card_border; }
QLabel#sidebarBrand { font-size: 14px; font-weight: 600; color: $title; }
QLabel#sidebarHint { font-size: 11px; color: $text_dim; }
QLabel#aboutName { font-size: 18px; font-weight: 600; color: $title; }
QListWidget#settingsNav { background: transparent; border: 0; padding: 4px;
                          outline: none; font-size: 14px; }
QListWidget#settingsNav::item { padding: 11px 12px; border-radius: 8px; color: $text_dim; }
QListWidget#settingsNav::item:hover { background: $nav_hover; color: $text; }
QListWidget#settingsNav::item:selected { background: $nav_selected;
                                         color: $nav_selected_text; }
QScrollArea#settingsScroll { background: transparent; border: 0; }
QWidget#settingsPage { background: transparent; }
QLabel#pageTitle { font-size: 22px; font-weight: 600; color: $title; }
QLabel#pageDesc { font-size: 12px; color: $text_dim; }
QFrame#settingsCard { background: $card; border: 1px solid $card_border; border-radius: 10px; }
QLabel#settingsSection { font-size: 13px; font-weight: 600; color: $text; }
QLabel#fieldLabel { font-size: 13px; color: $text_dim; }
QLineEdit#settingsField { background: $input_bg; border: 1px solid $input_border;
                          border-radius: 5px; padding: 0 10px; min-height: 34px;
                          font-size: 13px; }
QLineEdit#settingsField:focus { border-color: $accent; }
QComboBox#settingsCombo { background: $input_bg; border: 1px solid $input_border;
                          border-radius: 5px; padding: 0 10px; min-height: 34px;
                          font-size: 13px; color: $text; }
QComboBox#settingsCombo:focus { border-color: $accent; }
QComboBox#settingsCombo::drop-down { background: transparent; border: 0; width: 26px; }
QComboBox#settingsCombo::down-arrow { image: url("$chevron"); width: 10px; height: 6px; }
QComboBox#settingsCombo QAbstractItemView { background: $input_bg; color: $text;
                                            border: 1px solid $input_border;
                                            selection-background-color: $selected;
                                            selection-color: $selected_text;
                                            outline: none; }
QLabel#settingsStatus { font-size: 12px; color: $text_dim; }
QLabel#backgroundPreview { background: $preview_bg; border: 1px solid $card_border;
                           border-radius: 8px; color: $text_dim; font-size: 12px; }
QFrame#settingsFooter { background: transparent; border: 0;
                        border-top: 1px solid $card_border; }
""")


def _resource(name):
    base = getattr(sys, "_MEIPASS", None)
    root = Path(base) if base else Path(__file__).resolve().parent
    return str(root / name).replace("\\", "/")


def build_qss(pal):
    values = dict(pal)
    values["chevron"] = _resource("chevron.png")
    values["root_border"] = _alpha(pal["card_border"], 0.0 if pal.get("glass") else 1.0)
    return QSS.substitute(values)


def qt_palette(pal):
    qp = QPalette()
    qp.setColor(QPalette.ColorRole.Window, QColor(pal["bg_top"]))
    qp.setColor(QPalette.ColorRole.WindowText, QColor(pal["text"]))
    qp.setColor(QPalette.ColorRole.Base, QColor(pal["input_bg"]))
    qp.setColor(QPalette.ColorRole.AlternateBase, QColor(pal["table_alt"]))
    qp.setColor(QPalette.ColorRole.Text, QColor(pal["text"]))
    qp.setColor(QPalette.ColorRole.Button, QColor(pal["button_bg"]))
    qp.setColor(QPalette.ColorRole.ButtonText, QColor(pal["text"]))
    qp.setColor(QPalette.ColorRole.BrightText, QColor(pal["danger"]))
    qp.setColor(QPalette.ColorRole.Highlight, QColor(pal["selected"]))
    qp.setColor(QPalette.ColorRole.HighlightedText, QColor(pal["selected_text"]))
    qp.setColor(QPalette.ColorRole.ToolTipBase, QColor(pal["tooltip_bg"]))
    qp.setColor(QPalette.ColorRole.ToolTipText, QColor(pal["tooltip_text"]))
    qp.setColor(QPalette.ColorRole.PlaceholderText, QColor(pal["text_dim"]))
    qp.setColor(QPalette.ColorRole.Link, QColor(pal["link"]))
    qp.setColor(QPalette.ColorRole.LinkVisited, QColor(pal["link"]))
    for group in (QPalette.ColorGroup.Disabled, QPalette.ColorGroup.Inactive):
        qp.setColor(group, QPalette.ColorRole.WindowText, QColor(pal["text"]))
        qp.setColor(group, QPalette.ColorRole.Text, QColor(pal["text"]))
        qp.setColor(group, QPalette.ColorRole.ButtonText, QColor(pal["text"]))
        qp.setColor(group, QPalette.ColorRole.Base, QColor(pal["input_bg"]))
        qp.setColor(group, QPalette.ColorRole.Button, QColor(pal["button_bg"]))
    qp.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.WindowText,
                QColor(pal["disabled_text"]))
    qp.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.Text,
                QColor(pal["disabled_text"]))
    qp.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.ButtonText,
                QColor(pal["disabled_text"]))
    qp.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.Base,
                QColor(pal["disabled_bg"]))
    qp.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.Button,
                QColor(pal["disabled_bg"]))
    qp.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.Highlight,
                QColor(pal["selected"]))
    qp.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.HighlightedText,
                QColor(pal["disabled_text"]))
    return qp


def apply(app, pal):
    app.setPalette(qt_palette(pal))
    app.setStyleSheet(build_qss(pal))


def tinted_icon(path, color):
    pixmap = QPixmap(str(path))
    if pixmap.isNull():
        return QIcon()
    pixmap = pixmap.scaled(96, 96, Qt.AspectRatioMode.KeepAspectRatio,
                           Qt.TransformationMode.SmoothTransformation)
    painter = QPainter(pixmap)
    painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceIn)
    painter.fillRect(pixmap.rect(), QColor(color))
    painter.end()
    return QIcon(pixmap)


def _colorref(hex_color):
    color = QColor(hex_color)
    return (color.blue() << 16) | (color.green() << 8) | color.red()


def apply_window_corners(widget, rounded=True):
    """窗口化时使用 Windows 11 的圆角，最大化时保持直角。"""
    try:
        hwnd = int(widget.winId())
        value = ctypes.c_int(2 if rounded else 1)  # DWMWCP_ROUND / DWMWCP_DONOTROUND
        ctypes.windll.dwmapi.DwmSetWindowAttribute(
            hwnd, 33, ctypes.byref(value), ctypes.sizeof(value))
    except (AttributeError, OSError):
        pass


def apply_titlebar(widget, pal):
    """让原生标题栏和窗口内容同色（Windows 11），旧系统静默跳过。"""
    try:
        hwnd = int(widget.winId())
        dwm = ctypes.windll.dwmapi
        dark = ctypes.c_int(1 if pal["is_dark"] else 0)
        dwm.DwmSetWindowAttribute(hwnd, 20, ctypes.byref(dark), ctypes.sizeof(dark))
        for attribute, key in ((35, "titlebar_bg"), (36, "titlebar_text"),
                               (34, "titlebar_border")):
            value = ctypes.c_int(_colorref(pal[key]))
            dwm.DwmSetWindowAttribute(hwnd, attribute, ctypes.byref(value),
                                      ctypes.sizeof(value))
    except (AttributeError, OSError):
        pass


def mode_preview(mode, accent_key, width=156, height=86):
    """设置页里的主题预览小图。"""
    scale = 2
    pixmap = QPixmap(width * scale, height * scale)
    pixmap.setDevicePixelRatio(scale)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.scale(scale, scale)
    rect = QRectF(0.5, 0.5, width - 1, height - 1)
    light = palette("light", accent_key)
    dark = palette("dark", accent_key)
    chosen = light if mode == "light" else dark

    def scene(pal, clip):
        painter.save()
        painter.setClipRect(clip)
        painter.fillRect(rect, QColor(pal["bg_top"]))

        bar = QRectF(rect.x(), rect.y(), rect.width(), 11)
        painter.fillRect(bar, QColor(pal["header_bg"]))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(pal["text_dim"]))
        for index in range(3):
            painter.drawEllipse(QRectF(rect.x() + 7 + index * 7, rect.y() + 4.5, 2.2, 2.2))

        sidebar = QRectF(rect.x(), rect.y() + 11, rect.width() * 0.27, rect.height() - 11)
        painter.fillRect(sidebar, QColor(pal["sidebar_bg"]))
        painter.setPen(QPen(QColor(pal["card_border"]), 1))
        painter.drawLine(QPointF(sidebar.right(), sidebar.top()),
                         QPointF(sidebar.right(), sidebar.bottom()))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(pal["selected"]))
        painter.drawRoundedRect(QRectF(sidebar.x() + 6, sidebar.y() + 8,
                                       sidebar.width() - 12, 9), 3, 3)
        painter.setBrush(QColor(pal["text_dim"]))
        for index in range(3):
            painter.drawRoundedRect(
                QRectF(sidebar.x() + 6, sidebar.y() + 25 + index * 9,
                       sidebar.width() - 14 - index * 3, 3), 1.5, 1.5)

        card = QRectF(rect.x() + rect.width() * 0.34, rect.y() + 22,
                      rect.width() * 0.58, rect.height() - 33)
        painter.setPen(QPen(QColor(pal["card_border"]), 1))
        painter.setBrush(QColor(pal["card"]))
        painter.drawRoundedRect(card, 5, 5)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(pal["text"]))
        painter.drawRoundedRect(QRectF(card.x() + 9, card.y() + 9,
                                       card.width() * 0.46, 4), 2, 2)
        painter.setBrush(QColor(pal["text_dim"]))
        painter.drawRoundedRect(QRectF(card.x() + 9, card.y() + 20,
                                       card.width() * 0.72, 3), 1.5, 1.5)
        painter.drawRoundedRect(QRectF(card.x() + 9, card.y() + 28,
                                       card.width() * 0.55, 3), 1.5, 1.5)
        painter.setBrush(QColor(pal["accent"]))
        painter.drawRoundedRect(QRectF(card.x() + 9, card.bottom() - 17,
                                       card.width() * 0.32, 9), 3, 3)
        painter.setBrush(QColor(pal["button_hover"]))
        painter.drawRoundedRect(QRectF(card.x() + card.width() * 0.45,
                                       card.bottom() - 17,
                                       card.width() * 0.22, 9), 3, 3)
        painter.restore()

    if mode == "system":
        half = rect.width() / 2
        scene(light, QRectF(rect.x(), rect.y(), half, rect.height()))
        scene(dark, QRectF(rect.x() + half, rect.y(), half, rect.height()))
        painter.setPen(QPen(QColor(light["card_border"]), 1))
        painter.drawLine(QPointF(rect.x() + half, rect.y() + 2),
                         QPointF(rect.x() + half, rect.bottom() - 2))
    else:
        scene(chosen, rect)
    painter.setPen(QPen(QColor(chosen["card_border"]), 1))
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.drawRoundedRect(rect, 6, 6)
    painter.end()
    return pixmap
