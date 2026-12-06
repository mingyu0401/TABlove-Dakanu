"""不带 Qt 就能跑的回归测试：符号表内容 + 编辑保护逻辑。

app.py 导入 PySide6，重（启动需要 0.3 秒），这里只把需要的两段逻辑抽出来核对。
真正的界面行为由离屏 GUI 检查覆盖。
"""
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
APP_SOURCE = (ROOT / "app.py").read_text(encoding="utf-8")


class SymbolListTest(unittest.TestCase):
    def test_symbols_include_letter_i(self):
        match = re.search(r"^ID_SYMBOLS = \((.*?)\)$", APP_SOURCE, re.M | re.S)
        self.assertIsNotNone(match)
        symbols = re.findall(r'"([^"]+)"', match.group(1))
        self.assertIn("I", symbols)

    def test_symbols_are_single_characters(self):
        match = re.search(r"^ID_SYMBOLS = \((.*?)\)$", APP_SOURCE, re.M | re.S)
        symbols = re.findall(r'"([^"]+)"', match.group(1))
        self.assertEqual(len(symbols), len(set(symbols)))
        for symbol in symbols:
            self.assertEqual(len(symbol), 1, symbol)


class EditingGuardTest(unittest.TestCase):
    """查询结果回来时，不能把正在编辑的格子重绘掉。"""

    def test_set_row_skips_editing_cell(self):
        body = APP_SOURCE.split("def _set_row(", 1)[1].split("\n    def ", 1)[0]
        self.assertIn("editing = self._editing_cell()", body)
        self.assertIn("if editing == (index, col):", body)
        self.assertIn("continue", body)

    def test_flash_and_restore_skip_editing_cell(self):
        for name in ("_flash_row", "_restore_row"):
            body = APP_SOURCE.split(f"def {name}(", 1)[1].split("\n    def ", 1)[0]
            self.assertIn("_editing_cell()", body, name)
            self.assertIn("continue", body, name)

    def test_stat_highlights_skip_editing_cell(self):
        body = APP_SOURCE.split("def _refresh_stat_highlights(", 1)[1].split("\n    def ", 1)[0]
        self.assertIn("_editing_cell()", body)
        self.assertIn("continue", body)

    def test_symbol_buttons_stay_enabled_while_querying(self):
        body = APP_SOURCE.split("def _update_buttons(", 1)[1].split("\n    def ", 1)[0]
        # 查询中也要能点符号：只能按 recognizing 禁用，不能按 idle
        symbol_line = [line for line in body.splitlines() if "symbol_buttons" in line]
        self.assertTrue(symbol_line)
        block = body.split("symbol_buttons", 1)[1].split("\n", 2)[1]
        self.assertIn("not self.recognizing", block)
        self.assertNotIn("idle", block)

    def test_insert_symbol_allowed_while_querying(self):
        body = APP_SOURCE.split("def _insert_id_symbol(", 1)[1].split("\n    def ", 1)[0]
        self.assertIn("if self.recognizing:", body)
        self.assertNotIn("self.busy", body.split("editor = self._table_editor()")[0])


if __name__ == "__main__":
    unittest.main()
