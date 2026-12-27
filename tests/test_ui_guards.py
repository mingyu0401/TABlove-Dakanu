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

    def test_row_effects_paint_over_viewport_without_mutating_items(self):
        table = APP_SOURCE.split("class _Table(", 1)[1].split("\ndef _team_legend", 1)[0]
        self.assertIn("QPainter(viewport)", table)
        self.assertIn("self.window._editing_cell()", table)
        self.assertNotIn("setBackground(", table)
        self.assertNotIn("setData(", table)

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


class RecheckGuardTest(unittest.TestCase):
    """缓存超过 3 天要进重查列表；重查失败不能拿空白数据盖掉旧数据。"""

    def test_stale_cache_enters_recheck_list(self):
        body = APP_SOURCE.split("def _needs_recheck(", 1)[1].split("\n    def ", 1)[0]
        self.assertIn("row.get(\"error\")", body)
        self.assertIn("dakanu_api.cache_is_stale", body)

    def test_retry_uses_browser_for_stale_rows(self):
        body = APP_SOURCE.split("def _retry_failed(", 1)[1].split("\n    def ", 1)[0]
        self.assertIn("_needs_recheck", body)
        self.assertIn("_start_web_refresh", body)

    def test_auto_retry_after_run_uses_browser(self):
        body = APP_SOURCE.split("def _finish_run(", 1)[1].split("\n    def ", 1)[0]
        self.assertIn("_needs_recheck", body)
        self.assertIn("use_browser=True", body)

    def test_failed_recheck_keeps_old_data(self):
        body = APP_SOURCE.split("def _on_row(", 1)[1].split("\n    def ", 1)[0]
        self.assertIn("self.keep_rows", body)
        self.assertIn("_keep_old_row", body)

    def test_recheck_queues_record_old_row(self):
        body = APP_SOURCE.split("def _enqueue_recheck(", 1)[1].split("\n    def ", 1)[0]
        self.assertIn("self.keep_rows[index]", body)

    def test_keep_old_row_clears_error(self):
        body = APP_SOURCE.split("def _keep_old_row(", 1)[1].split("\n    def ", 1)[0]
        self.assertIn('row["error"] = None', body)
        self.assertIn("row[\"warning\"]", body)


class PersistGuardTest(unittest.TestCase):
    """主页的勾选状态和列宽要跨重启保留。"""

    def test_layout_records_columns_and_checks(self):
        body = APP_SOURCE.split("def _current_layout(", 1)[1].split("\n    def ", 1)[0]
        self.assertIn('layout["columns"]', body)
        self.assertIn('layout["checks"]', body)

    def test_layout_restores_columns_and_checks(self):
        body = APP_SOURCE.split("def _apply_saved_layout(", 1)[1].split("\n    def ", 1)[0]
        self.assertIn('layout.get("columns")', body)
        self.assertIn('layout.get("checks")', body)

    def test_checks_are_saved_on_change(self):
        self.assertIn("box.toggled.connect(self._schedule_layout_save)", APP_SOURCE)
        self.assertIn("sectionResized.connect(self._on_section_resized)", APP_SOURCE)

    def test_programmatic_resize_is_not_treated_as_drag(self):
        body = APP_SOURCE.split("def _fit_columns(", 1)[1].split("\n    def ", 1)[0]
        self.assertIn("self._fitting = True", body)
        self.assertIn("self._fitting = False", body)


if __name__ == "__main__":
    unittest.main()
