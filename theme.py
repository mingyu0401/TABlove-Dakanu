"""深浅色主题、强调色与 Windows 标题栏配色。"""
import ctypes
import sys
from pathlib import Path
from string import Template

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import (
    QColor, QGuiApplication, QIcon, QPainter, QPalette, QPixmap,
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
            "bg_top": "#111B2C", "bg_bottom": "#0B1220",
            "card": "#172235", "card_border": "#2A3A51", "sidebar_bg": "#101A2B",
            "text": "#ECF2FB", "text_dim": "#A1B0C6", "title": "#FFFFFF",
            "status_text": "#C4D1E4", "checkbox_text": "#C4D1E4",
            "input_bg": "#1B293E", "input_border": "#3A4C65",
            "button_bg": "#1C2A40", "button_hover": "#293C56",
            "button_pressed": "#334A68", "button_border": "#34465E",
            "disabled_text": "#8190A6", "disabled_bg": "#172337",
            "ghost_hover": "#24344D",
            "danger": "#FF8A99", "success": "#6CCB5F", "warn": "#FFD56B",
            "list_bg": "#111C2E", "list_hover": "#24344D",
            "table_bg": "#111C2E", "table_alt": "#142135",
            "header_bg": "#172235", "header_border": "#2B3C55", "header_text": "#B5C6DD",
            "preview_bg": "#101A2B", "scroll": "#435773", "scroll_hover": "#627A9B",
            "dialog_bg": "#111C2E", "msg_bg": "#172235",
            "tooltip_bg": "#24344D", "tooltip_text": "#FFFFFF", "tooltip_border": "#3A4C65",
            "menu_bg": "#172235", "menu_border": "#3A4C65", "nav_hover": "#23334B",
            "link": base, "segment_bg": "#1B293E",
            "segment_indicator": _mix("#1B293E", base, 0.35),
            "nav_selected": _mix("#111C2E", base, 0.22), "nav_selected_text": "#FFFFFF",
            "selected": _mix("#111C2E", base, 0.24), "selected_text": "#FFFFFF",
            "accent_disabled_bg": _mix("#172337", base, 0.16),
            "accent_disabled_text": "#869BB1",
            "tier": {"low": "#9EACC3", "mid": "#ECF2FB", "high": "#7CC4FF",
                     "apex": "#B79CFF", "peak": "#F5C451"},
        }
        values["accent_hover"] = QColor(base).lighter(108).name()
        values["accent_pressed"] = QColor(base).darker(112).name()
    else:
        values = {
            "bg_top": "#F5F8FD", "bg_bottom": "#E9F0F8",
            "card": "#FFFFFF", "card_border": "#D6E1EF", "sidebar_bg": "#EEF3FA",
            "text": "#17263A", "text_dim": "#52657D", "title": "#0F1E32",
            "status_text": "#495E78", "checkbox_text": "#394D65",
            "input_bg": "#FFFFFF", "input_border": "#C8D6E8",
            "button_bg": "#FFFFFF", "button_hover": "#EDF4FC",
            "button_pressed": "#DFEAF8", "button_border": "#C8D6E8",
            "disabled_text": "#79899D", "disabled_bg": "#EEF3FA",
            "ghost_hover": "#E6EFFA",
            "danger": "#B92D49", "success": "#21753D", "warn": "#905900",
            "list_bg": "#FFFFFF", "list_hover": "#EDF4FC",
            "table_bg": "#FFFFFF", "table_alt": "#FAFCFF",
            "header_bg": "#F2F6FC", "header_border": "#DCE6F3", "header_text": "#455D79",
            "preview_bg": "#F3F7FC", "scroll": "#AFBFD3", "scroll_hover": "#869DBA",
            "dialog_bg": "#F1F5FB", "msg_bg": "#FFFFFF",
            "tooltip_bg": "#FFFFFF", "tooltip_text": "#17263A", "tooltip_border": "#C8D6E8",
            "menu_bg": "#FFFFFF", "menu_border": "#C8D6E8", "nav_hover": "#E4EDF9",
            "link": _mix("#102946", base, 0.35), "segment_bg": "#DFE9F6",
            "segment_indicator": _mix("#DFE9F6", base, 0.35),
            "nav_selected": _mix("#EEF3FA", base, 0.22), "nav_selected_text": "#0F1E32",
            "selected": _mix("#FFFFFF", base, 0.20), "selected_text": "#0F1E32",
            "accent_disabled_bg": _mix("#E6EDF7", base, 0.18),
            "accent_disabled_text": "#657A95",
            "tier": {"low": "#5E728D", "mid": "#17263A", "high": "#1A6FD6",
                     "apex": "#6F45D8", "peak": "#A67200"},
        }
        values["accent_hover"] = QColor(base).darker(106).name()
        values["accent_pressed"] = QColor(base).darker(114).name()

    values.update({
        "accent": base,
        "accent_ink": chosen["ink"],
        "accent_key": chosen["key"],
        "mode": mode,
        "is_dark": mode == "dark",
        "accent_tint": _mix(values["card"], base, 0.17 if mode == "dark" else 0.15),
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

    """
    if not on:
        return dict(pal)
    values = dict(pal)
    card = pal["card"]
    values.update({
            "card": _alpha(card, 0.86 if pal["is_dark"] else 0.90),
        "card_border": _alpha(pal["card_border"], 0.85),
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
QLabel#title { font-size: 20px; font-weight: 700; color: $title; }
QLabel#section { font-size: 15px; font-weight: 700; color: $title; }
QLabel#hint, QLabel#legend, QLabel#credit, QLabel#version { font-size: 12px; color: $text_dim; }
QLabel#tag { color: $link; background: $accent_tint; border-radius: 6px;
             padding: 4px 8px; font-size: 11px; font-weight: 600; }
QLabel#legendTop { background: $team_top_bar; border-radius: 2px; }
QLabel#legendBottom { background: $team_bottom_bar; border-radius: 2px; }
QLabel#footerStatus { font-size: 12px; color: $status_text; }
QLabel#emptyHistory { color: $text_dim; font-size: 12px; }
QFrame#card, QFrame#importBar, QFrame#historyCard, QFrame#outputCard {
    background: $card; border: 1px solid $card_border; border-radius: 12px;
}
QFrame#historyCard { background: $sidebar_bg; }
QFrame#footer { border: 0; border-top: 1px solid $card_border; background: $sidebar_bg;
               border-bottom-left-radius: 8px; border-bottom-right-radius: 8px; }
QSplitter::handle { background: $card_border; border-radius: 2px; }
QSplitter::handle:hover, QSplitter::handle:pressed { background: $link; }
QSplitter#bodySplit::handle:horizontal { margin: 45px 4px; }
QSplitter#mainSplit::handle:vertical { margin: 3px 42px; }
QSplitter#analysisSplit::handle:horizontal { margin: 18px 4px; }
QPushButton { background: $button_bg; color: $text; border: 1px solid $button_border;
              border-radius: 8px; padding: 0 12px; min-height: 32px; font-size: 13px; }
QPushButton:hover { background: $button_hover; border-color: $input_border; }
QPushButton:pressed { background: $button_pressed; }
QPushButton:focus { border-color: $link; }
QPushButton[kind="subtle"] { background: $accent_tint; color: $link;
                             border-color: $card_border; font-weight: 600; }
QPushButton[kind="subtle"]:hover { border-color: $link; }
QPushButton[kind="subtle"]:disabled { color: $disabled_text; background: $disabled_bg; }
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
QPushButton[kind="winClose"]:hover { background: #BE314D; color: #FFFFFF; }
QPushButton[kind="winClose"]:pressed { background: #A82540; }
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
QCheckBox::indicator:checked { background: $accent; border-color: $accent;
                                image: url("$check"); }
QCheckBox::indicator:disabled { background: $disabled_bg; border-color: $card_border; }
QCheckBox::indicator:checked:disabled { background: $accent_disabled_bg; }
QCheckBox:focus { color: $link; }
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
QListWidget#historyList { background: transparent; border: 0; padding: 0; }
QListWidget#historyList::item { padding: 9px 8px; margin-bottom: 4px;
                              background: $card; border: 1px solid $card_border; }
QListWidget#historyList::item:hover { background: $list_hover; }
QListWidget#historyList::item:selected { background: $selected; color: $selected_text;
                                       border-left: 3px solid $link; }
QListWidget::item:hover { background: $list_hover; color: $text; }
QListWidget::item:selected { background: $selected; color: $selected_text;
                             border-left: 3px solid $accent; }
QTableWidget { background: $table_bg; alternate-background-color: $table_alt; border: 0;
               border-radius: 10px; gridline-color: transparent;
               selection-background-color: $selected; selection-color: $selected_text;
               font-size: 13px; }
QTableWidget::item { padding: 0 5px; border-bottom: 1px solid $header_border; }
QTableWidget::item:selected { background: $selected; color: $selected_text; }
QHeaderView::section { background: $header_bg; color: $header_text; padding: 7px 4px;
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
QLabel#pageTitle { font-size: 26px; font-weight: 700; color: $title; }
QLabel#pageDesc { font-size: 12px; color: $text_dim; }
QFrame#settingsCard { background: $card; border: 1px solid $card_border; border-radius: 10px; }
QLabel#settingsSection { font-size: 14px; font-weight: 600; color: $text; }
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
QPushButton#themeCard { background: $preview_bg; border: 1px solid $card_border;
                        border-radius: 10px; padding: 0; min-height: 106px; max-height: 106px; }
QPushButton#themeCard:hover { border-color: $link; }
QPushButton#themeCard:checked { background: $accent_tint; border-color: $link; }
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
    values["check"] = _resource("check.png")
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


def mode_preview(mode, accent_key, width=120, height=70, scale=1.0):
    """缩略图使用与首页相同的布局比例和队伍配色。"""
    pixmap = QPixmap(round(width * scale), round(height * scale))
    pixmap.setDevicePixelRatio(scale)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.scale(width / 120, height / 70)
    light = palette("light", accent_key)
    dark = palette("dark", accent_key)

    def block(x, y, w, h, color, radius=2):
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(color))
        painter.drawRoundedRect(QRectF(x, y, w, h), radius, radius)

    def scene(pal, clip):
        painter.save()
        painter.setClipRect(clip)
        block(0, 0, 120, 70, pal["bg_bottom"], 5)
        block(6, 6, 8, 6, pal["accent"])
        block(18, 7, 30, 4, pal["text_dim"])
        block(6, 17, 108, 11, pal["card"], 3)
        block(12, 21, 18, 3, pal["text_dim"])
        block(82, 19, 27, 7, pal["accent"])
        block(6, 32, 24, 32, pal["sidebar_bg"], 3)
        block(10, 37, 16, 6, pal["accent_tint"])
        block(34, 32, 80, 32, pal["card"], 3)
        block(39, 36, 70, 5, pal["header_bg"])
        block(39, 44, 70, 6, pal["team_top"])
        block(39, 53, 70, 6, pal["team_bottom"])
        block(39, 44, 2, 6, pal["team_top_bar"])
        block(39, 53, 2, 6, pal["team_bottom_bar"])
        painter.restore()

    if mode == "system":
        scene(light, QRectF(0, 0, 60, 70))
        scene(dark, QRectF(60, 0, 60, 70))
    else:
        scene(light if mode == "light" else dark, QRectF(0, 0, 120, 70))
    painter.end()
    return pixmap
