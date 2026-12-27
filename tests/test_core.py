import gzip
import io
import json
import os
import sys
import tempfile
import time
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import dakanu_api  # noqa: E402
import history  # noqa: E402
import llm_analysis  # noqa: E402
import llm_ocr  # noqa: E402
import query_cache  # noqa: E402
import recognizer  # noqa: E402
import settings  # noqa: E402
import sounds  # noqa: E402
import storage  # noqa: E402
import theme  # noqa: E402
import web_refresh  # noqa: E402

SAMPLE = os.path.join(os.path.dirname(__file__), "sample_scoreboard_clean.webp")
SAMPLE_SMALL = os.path.join(os.path.dirname(__file__), "sample_scoreboard_blue_top.webp")
EXPECTED_NAMES = [
    "伊蕾娜elaina",
    "是皓子呀",
    "想吃小馄饨",
    "朔云",
    "是暮取冥呀",
    "原神高手白墨的喷",
    "超级可爱小绘",
    "与花相识",
    "好女孩四季夏目",
    "雪香来",
]
SMALL_EXPECTED = [
    "Starry丶梦", "梦屿days", "o菲比啾比o", "樱泪", "冉易丶",
    "kiriOwO", "星期2", "喵呜ww", "Dantalion", "山海天地之间",
]


class TierLabelTest(unittest.TestCase):
    def test_rank_order_compares_divisions_points_and_position(self):
        self.assertLess(dakanu_api.rank_order("夸克Ⅱ"), dakanu_api.rank_order("夸克I"))
        self.assertLess(dakanu_api.rank_order("夸克I"), dakanu_api.rank_order("超弦"))
        self.assertLess(dakanu_api.rank_order("超弦 198分 top2"),
                        dakanu_api.rank_order("超弦 199分 top5"))
        self.assertLess(dakanu_api.rank_order("奇点 S17 top20"),
                        dakanu_api.rank_order("奇点 S16 top9"))
        self.assertIsNone(dakanu_api.rank_order("未定级"))
        self.assertIsNone(dakanu_api.rank_order(None))

    def test_divisions(self):
        self.assertEqual(dakanu_api.tier_label(22), "电子II")
        self.assertEqual(dakanu_api.tier_label(25), "夸克IV")
        self.assertEqual(dakanu_api.tier_label(1), "至纯III")

    def test_tiers_without_division(self):
        self.assertEqual(dakanu_api.tier_label(29), "超弦")
        self.assertEqual(dakanu_api.tier_label(30), "奇点")

    def test_unranked(self):
        self.assertEqual(dakanu_api.tier_label(None), "未定级")
        self.assertEqual(dakanu_api.tier_label(0), "未定级")


class ToRowTest(unittest.TestCase):
    def test_best_falls_back_to_current_segment(self):
        data = {
            "profile": {
                "player": {"id": "50792260", "nickname": "想吃小馄饨", "level": 85, "privacyStatus": "open"},
                "rank": {"segment": 25, "topSegment": None, "historicalSegment": None},
                "summary": {"rounds": 82, "roundAveDamage": 300.0, "kd": 1.2925, "winRate": 0.60},
                "modes": [
                    {"mode": "RoomMode_RANK_BOMB", "rounds": 38, "winRate": 0.5263,
                     "kd": 0.896, "roundAveDamage": 265.0},
                ],
            }
        }
        row = dakanu_api.to_row("想吃小馄饨", data)
        self.assertEqual(row["current_rank"], "夸克IV")
        self.assertEqual(row["best"], "夸克IV")
        self.assertEqual(row["season_best"], "夸克IV")
        self.assertEqual(row["kd"], 0.9)
        self.assertEqual(row["win_rate"], 52.6)
        self.assertEqual(row["rounds"], 38)
        self.assertFalse(row["no_ranked"])

    def test_no_ranked_data_does_not_fall_back_to_overall(self):
        data = {
            "profile": {
                "player": {"id": "1", "nickname": "甲", "level": 10, "privacyStatus": "open"},
                "rank": {"segment": 1, "topSegment": None, "historicalSegment": None},
                "summary": {"rounds": 82, "roundAveDamage": 300.0, "kd": 1.9, "winRate": 0.60},
                "modes": [],
            }
        }
        row = dakanu_api.to_row("甲", data)
        self.assertTrue(row["no_ranked"])
        self.assertIsNone(row["kd"])
        self.assertIsNone(row["rounds"])
        self.assertEqual(row["current_rank"], "至纯III")
        self.assertIsNone(row["hero"])
        self.assertIsNone(row["headshot"])

    def test_current_rank_hero_and_headshot(self):
        data = {
            "profile": {
                "player": {"id": "1", "nickname": "甲", "level": 10, "privacyStatus": "open"},
                "rank": {"segment": 29, "topSegment": 29, "divisionScore": 162,
                         "rankPos": 20, "historicalSegment": 30,
                         "historicalSegmentSeason": 13, "historicalSegmentPos": 1},
                "modes": [
                    {"mode": "RoomMode_RANK_BOMB", "rounds": 38, "winRate": 0.5,
                     "kd": 1.0, "headshotRate": 0.139363},
                ],
                "roles": [
                    {"roleId": 301, "name": "爆裂魔怪", "count": 36},
                    {"roleId": 112, "name": "绯莎", "count": 20},
                ],
            }
        }
        row = dakanu_api.to_row("甲", data)
        self.assertEqual(row["current_rank"], "超弦 162分 top20")
        self.assertEqual(row["best"], "奇点 S13 top1")
        self.assertEqual(row["season_best"], "超弦")
        self.assertEqual(row["hero"], "绯莎 20场")
        self.assertEqual(row["headshot"], 13.9)

    def test_current_singularity_rank(self):
        data = {
            "profile": {
                "player": {"id": "1", "nickname": "甲", "level": 10, "privacyStatus": "open"},
                "rank": {"segment": 30, "divisionScore": 230, "rankPos": 23},
                "modes": [],
            }
        }
        row = dakanu_api.to_row("甲", data)
        self.assertEqual(row["current_rank"], "奇点 230分 top23")

    def test_most_used_hero_ignores_pve_and_missing_count(self):
        data = {
            "profile": {
                "player": {"id": "1", "nickname": "甲", "level": 10, "privacyStatus": "open"},
                "rank": {"segment": 1},
                "modes": [],
                "roles": [
                    {"roleId": 301, "name": "爆裂魔怪", "count": 36},
                    {"roleId": 205, "name": "加拉蒂亚·利里", "count": 15},
                    {"roleId": 110, "name": "白墨", "count": 11},
                    {"roleId": 112, "name": "绯莎"},
                ],
            }
        }
        self.assertEqual(dakanu_api.to_row("甲", data)["hero"], "卡牌 15场")

    def test_hero_nicknames(self):
        self.assertEqual(dakanu_api.short_hero("加拉蒂亚·利里"), "卡牌")
        self.assertEqual(dakanu_api.short_hero("芙拉薇娅"), "蝴蝶")
        self.assertEqual(dakanu_api.short_hero("白墨"), "白墨")
        self.assertIsNone(dakanu_api.short_hero(None))

    def test_incomplete_profile_hero_from_matches_uses_nickname(self):
        profile = {
            "meta": {"warnings": ["上游资料暂时不完整"]},
            "roles": [{"roleId": 205, "name": "加拉蒂亚·利里", "count": 3}],
            "matches": [{"mode": dakanu_api.RANKED_MODE, "roleId": 205}
                        for _ in range(15)],
        }
        self.assertEqual(dakanu_api._most_used_hero(profile), "卡牌 15场")

    def test_incomplete_profile_flag(self):
        base = {"player": {"id": "1", "nickname": "甲", "privacyStatus": "open"},
                "rank": {"segment": 1}, "modes": [], "roles": []}
        self.assertFalse(dakanu_api.to_row("甲", {"profile": dict(base)})["incomplete"])
        self.assertTrue(dakanu_api.to_row("甲", {"profile": dict(base, meta={"stale": {"reason": "upstream"}})})["incomplete"])
        self.assertTrue(dakanu_api.to_row("甲", {"profile": dict(base, meta={"warnings": ["上游资料暂时不完整"]})})["incomplete"])

    def test_cache_timestamp(self):
        data = {
            "profile": {
                "player": {"id": "1", "nickname": "甲", "level": 10, "privacyStatus": "open"},
                "rank": {"segment": 1},
                "modes": [],
                "meta": {"fetchedAt": 1795676203000},
            }
        }
        row = dakanu_api.to_row("甲", data)
        self.assertEqual(row["cache_at"], 1795676203000)
        self.assertFalse(row["cache_hit"])
        data["_cache_hit"] = True
        self.assertTrue(dakanu_api.to_row("甲", data)["cache_hit"])


class ResolveUidTest(unittest.TestCase):
    """同名玩家有多个时，自动挑有战绩数据的那个。"""

    class _Client:
        def __init__(self, suggestions, caches):
            self.suggestions = suggestions
            self.caches = caches
            self.cache_requests = 0

        def get(self, path, timeout=None):
            if path.startswith("/api/search/players"):
                body = json.dumps({"suggestions": self.suggestions}).encode("utf-8")
                return dakanu_api.Response(200, body)
            for uid, data in self.caches.items():
                if f"/api/summoner/{uid}/cache" in path:
                    self.cache_requests += 1
                    if data is None:
                        return dakanu_api.Response(204, b"")
                    return dakanu_api.Response(200, json.dumps(data).encode("utf-8"))
            return dakanu_api.Response(404, b"{}")

    @staticmethod
    def _suggestion(uid, level=None):
        return {"playerId": uid, "nickname": "粉毛飞飞鱼", "exact": True, "level": level}

    @staticmethod
    def _profile(ranked=True):
        return {"ok": True, "profile": {
            "player": {"id": "1", "nickname": "粉毛飞飞鱼", "level": 325},
            "rank": {"segment": 20},
            "modes": [{"mode": dakanu_api.RANKED_MODE, "rounds": 30}] if ranked else [],
        }}

    def test_single_exact_name_needs_no_extra_request(self):
        client = self._Client([self._suggestion("1")], {})
        self.assertEqual(dakanu_api.resolve_uid(client, "粉毛飞飞鱼"), ("1", None))
        self.assertEqual(client.cache_requests, 0)

    def test_picks_the_account_with_ranked_data(self):
        client = self._Client([self._suggestion("3030594", 325), self._suggestion("3620418")],
                              {"3030594": self._profile(ranked=True), "3620418": None})
        uid, note = dakanu_api.resolve_uid(client, "粉毛飞飞鱼")
        self.assertEqual(uid, "3030594")
        self.assertIn("已选有战绩", note)
        self.assertIn("3030594", note)

    def test_prefers_ranked_over_merely_cached(self):
        client = self._Client([self._suggestion("1", 400), self._suggestion("2", 100)],
                              {"1": self._profile(ranked=False), "2": self._profile(ranked=True)})
        uid, _note = dakanu_api.resolve_uid(client, "粉毛飞飞鱼")
        self.assertEqual(uid, "2")

    def test_falls_back_to_higher_level(self):
        client = self._Client([self._suggestion("1", 120), self._suggestion("2", 300)],
                              {"1": None, "2": None})
        uid, note = dakanu_api.resolve_uid(client, "粉毛飞飞鱼")
        self.assertEqual(uid, "2")
        self.assertIn("等级更高", note)

    def test_raises_when_indistinguishable(self):
        client = self._Client([self._suggestion("1"), self._suggestion("2")],
                              {"1": None, "2": None})
        with self.assertRaises(dakanu_api.QueryError):
            dakanu_api.resolve_uid(client, "粉毛飞飞鱼")

    def test_raises_when_two_accounts_score_the_same(self):
        client = self._Client([self._suggestion("1", 325), self._suggestion("2", 325)],
                              {"1": self._profile(), "2": self._profile()})
        with self.assertRaises(dakanu_api.QueryError):
            dakanu_api.resolve_uid(client, "粉毛飞飞鱼")


class CacheTextTest(unittest.TestCase):
    def test_age_and_status(self):
        now = time.time() * 1000
        self.assertEqual(dakanu_api.cache_age_text(now - 30 * 1000), "刚刚")
        self.assertEqual(dakanu_api.cache_age_text(now - 90 * 1000), "1分钟")
        self.assertEqual(dakanu_api.cache_age_text(now - 7 * 3600 * 1000), "7小时")
        self.assertEqual(dakanu_api.cache_age_text(now - 50 * 3600 * 1000), "2天")
        self.assertEqual(dakanu_api.cache_status_text(now - 7 * 3600 * 1000), "缓存 7小时")
        self.assertEqual(dakanu_api.cache_status_text(now - 30 * 1000), "缓存")
        self.assertTrue(dakanu_api.cache_detail_text(now).startswith("服务器缓存于 "))

    def test_missing_timestamp(self):
        self.assertIsNone(dakanu_api.cache_age_text(None))
        self.assertIsNone(dakanu_api.cache_detail_text(None))
        self.assertEqual(dakanu_api.cache_status_text(None), "缓存")

    def test_stale_after_three_days(self):
        now = time.time() * 1000
        self.assertFalse(dakanu_api.cache_is_stale(now))
        self.assertFalse(dakanu_api.cache_is_stale(now - 2 * 24 * 3600 * 1000))
        self.assertTrue(dakanu_api.cache_is_stale(now - 4 * 24 * 3600 * 1000))
        # 没有时间戳时不算过期，避免把查不到缓存时间的行无脑重查一遍
        self.assertFalse(dakanu_api.cache_is_stale(None))
        self.assertIsNone(dakanu_api.cache_age_seconds(None))


class PrivacyLabelTest(unittest.TestCase):
    def test_values(self):
        self.assertEqual(dakanu_api.privacy_label("open"), "否")
        self.assertEqual(dakanu_api.privacy_label("hidden"), "是")
        self.assertEqual(dakanu_api.privacy_label("unavailable"), "未知")


class ShareTextTest(unittest.TestCase):
    def test_ok_and_failed_rows(self):
        rows = [
            {
                "name": "想吃小馄饨", "uid": "50792260", "level": 85, "kd": 1.29,
                "round_damage": 232.2, "rounds": 15, "win_rate": 53.3, "privacy": "否",
                "best": "中子I", "season_best": "未定级", "error": None,
            },
            {"name": "雪香来", "error": "游戏查询服务超时"},
            {
                "name": "冉易丶", "uid": "3964302", "level": 30, "kd": 1.0,
                "round_damage": 200.0, "rounds": 8, "win_rate": 37.5, "privacy": "否",
                "best": "至纯I", "season_best": "至纯I",
                "note": "按「冉易」近似匹配到「冉易丶」", "error": None,
            },
        ]
        text = dakanu_api.build_share_text(rows, "2026-11-25 14:05")
        self.assertEqual(
            text.splitlines(),
            [
                "【KLBQ赛前分析 排位 2026-11-25 14:05】",
                "1. 想吃小馄饨｜UID 50792260｜等级 85｜KD 1.29｜回合伤害 232.2｜场次 15｜胜率 53.3%"
                "｜隐私保护：否｜最高段位 中子I｜本赛季 未定级",
                "2. 雪香来｜查询失败：游戏查询服务超时",
                "3. 冉易丶（按「冉易」近似匹配到「冉易丶」）｜UID 3964302｜等级 30｜KD 1.0"
                "｜回合伤害 200.0｜场次 8｜胜率 37.5%｜隐私保护：否｜最高段位 至纯I｜本赛季 至纯I",
            ],
        )


class CleanNameTest(unittest.TestCase):
    def setUp(self):
        recognizer.set_custom_fixes({})

    def tearDown(self):
        recognizer.set_custom_fixes({})

    def test_whitespace_removed(self):
        self.assertEqual(recognizer.clean_name("Starry 丶 梦"), "Starry丶梦")
        self.assertEqual(recognizer.clean_name("A　B\tC"), "ABC")

    def test_similar_chars_fixed(self):
        self.assertEqual(recognizer.clean_name("明雨ゝMY"), "明雨丶MY")
        self.assertEqual(recognizer.clean_name("о菲比啾比о"), "o菲比啾比o")

    def test_custom_fix_and_override(self):
        recognizer.set_custom_fixes({"、": "丶"})
        self.assertEqual(recognizer.clean_name("A、B"), "A丶B")
        recognizer.set_custom_fixes({"ゝ": "X"})
        self.assertEqual(recognizer.clean_name("明雨ゝMY"), "明雨XMY")


class LlmParseTest(unittest.TestCase):
    def test_numbered_lines(self):
        self.assertEqual(llm_ocr.parse_names("1. 明雨MY\n2、想吃小馄饨\n3) 喵呜ww"),
                         ["明雨MY", "想吃小馄饨", "喵呜ww"])

    def test_json_array_with_blank_slot(self):
        self.assertEqual(llm_ocr.parse_names('["明 雨 MY", "", "喵呜ww"]'),
                         ["明雨MY", "", "喵呜ww"])

    def test_trailing_blanks_trimmed(self):
        self.assertEqual(llm_ocr.parse_names("明雨MY\n\n\n"), ["明雨MY"])


class LlmMessageTest(unittest.TestCase):
    """content 为 null 时不能变成字符串 "None"，否则会被当成识别结果。"""

    def test_null_content_returns_empty(self):
        body = {"choices": [{"message": {"content": None}}]}
        self.assertEqual(llm_ocr._message_text(body), "")

    def test_missing_content_returns_empty(self):
        body = {"choices": [{"message": {"role": "assistant"}}]}
        self.assertEqual(llm_ocr._message_text(body), "")

    def test_list_content_skips_empty_parts(self):
        body = {"choices": [{"message": {"content": [
            {"type": "text", "text": "明雨"},
            {"type": "text", "text": None},
            {"type": "image_url"},
        ]}}]}
        self.assertEqual(llm_ocr._message_text(body), "明雨")

    def test_recognize_raises_when_content_is_null(self):
        body = {"choices": [{"message": {"content": None}}]}
        config = {"base_url": "http://127.0.0.1:1/v1", "api_key": "", "model": "m"}
        with mock.patch.object(llm_ocr, "_request_json", return_value=body), \
                mock.patch.object(llm_ocr, "_image_data_url", return_value="data:x"):
            with self.assertRaises(RuntimeError) as context:
                llm_ocr.recognize("whatever", config)
        self.assertIn("没有从截图里读到玩家名", str(context.exception))


class LlmBudgetTest(unittest.TestCase):
    def test_max_tokens_leaves_room_for_thinking(self):
        self.assertGreaterEqual(llm_ocr.MAX_TOKENS, 256 * 1024)

    def test_all_requests_use_the_same_large_budget(self):
        payloads = []

        def fake_request(url, api_key, payload=None, timeout=None, method="POST"):
            payloads.append(payload)
            return {"choices": [{"message": {"content": "OK"}}]}

        config = {"base_url": "http://127.0.0.1:1/v1", "api_key": "", "model": "m"}
        with mock.patch.object(llm_ocr, "_request_json", fake_request), \
                mock.patch.object(llm_ocr, "_test_image_data_url", return_value="data:x"), \
                mock.patch.object(llm_ocr, "_image_data_url", return_value="data:x"):
            llm_ocr.test_connection(config)
            llm_ocr.recognize("whatever", config)
            llm_ocr.complete("分析一下", config)
        self.assertEqual(len(payloads), 3)
        for payload in payloads:
            self.assertEqual(payload["max_tokens"], llm_ocr.MAX_TOKENS)


class LlmReasoningTest(unittest.TestCase):
    def test_reasoning_effort_only_when_chosen(self):
        payload = {}
        llm_ocr._apply_reasoning(payload, {"reasoning": "medium"})
        self.assertEqual(payload, {"reasoning_effort": "medium"})
        for level in ("default", None, "ultra"):
            payload = {}
            llm_ocr._apply_reasoning(payload, {"reasoning": level})
            self.assertEqual(payload, {})

    def test_config_keeps_reasoning(self):
        cfg = llm_ocr._config({"base_url": "http://x/v1", "model": "m", "reasoning": "low"})
        self.assertEqual(cfg["reasoning"], "low")

    def test_record_usage_counts_thinking_tokens(self):
        body = {"usage": {"prompt_tokens": 120, "completion_tokens": 30,
                          "completion_tokens_details": {"reasoning_tokens": 20}}}
        with mock.patch.object(settings, "record_usage", return_value={}) as recorder:
            llm_ocr._record_usage(body)
        recorder.assert_called_once_with(120, 50)
        for silent in ({}, {"usage": None}, {"usage": []}):
            with mock.patch.object(settings, "record_usage") as recorder:
                llm_ocr._record_usage(silent)
            recorder.assert_not_called()


class LlmAnalysisTest(unittest.TestCase):
    def _row(self, name, **extra):
        row = {"name": name, "uid": "10001", "level": 60, "current_rank": "夸克II",
               "best": "超弦", "kd": 1.1, "round_damage": 300, "headshot": 20.0,
               "rounds": 40, "win_rate": 55.0, "hero": "绯莎 20场", "privacy": ""}
        row.update(extra)
        return row

    def test_balance_drops_shaky_players_first(self):
        top = [self._row("甲"), self._row("乙", rounds=10),
               self._row("丙", no_ranked=True), self._row("丁", error="超时")]
        bottom = [self._row("戊"), self._row("己")]
        balanced_top, balanced_bottom, dropped = llm_analysis.balance(top, bottom)
        self.assertEqual([row["name"] for row in balanced_top], ["甲", "乙"])
        self.assertEqual([row["name"] for row in balanced_bottom], ["戊", "己"])
        self.assertEqual([row["name"] for row in dropped], ["丙"])

    def test_balance_trims_more_than_one(self):
        top = [self._row("甲"), self._row("乙", rounds=5)]
        bottom = [self._row("丙")]
        balanced_top, _, dropped = llm_analysis.balance(top, bottom)
        self.assertEqual([row["name"] for row in balanced_top], ["甲"])
        self.assertEqual([row["name"] for row in dropped], ["乙"])

    def test_balance_stops_when_other_team_has_no_data(self):
        balanced_top, balanced_bottom, dropped = llm_analysis.balance(
            [self._row("甲"), self._row("乙")], [])
        self.assertEqual(len(balanced_top), 2)
        self.assertEqual(balanced_bottom, [])
        self.assertEqual(dropped, [])

    def test_prompt_has_rule_and_players(self):
        prompt = llm_analysis.build_prompt([self._row("甲")], [self._row("乙")])
        self.assertIn("人数不对等", prompt)
        self.assertIn("使两队人数相等", prompt)
        self.assertIn("上方队伍", prompt)
        self.assertIn("下方队伍", prompt)
        self.assertIn("甲", prompt)
        self.assertIn("乙", prompt)
        self.assertIn("胜率", prompt)

    def test_prompt_mentions_dropped_players(self):
        prompt = llm_analysis.build_prompt(
            [self._row("甲")], [self._row("乙")], [self._row("丙", no_ranked=True)])
        self.assertIn("已按规则去掉", prompt)
        self.assertIn("丙", prompt)

    def test_analyze_sends_balanced_prompt_and_summarises(self):
        captured = {}

        def fake_complete(prompt, *args, **kwargs):
            captured["prompt"] = prompt
            return "上方队伍胜率 62% / 下方队伍胜率 38%"

        with mock.patch.object(llm_ocr, "complete", fake_complete):
            text, summary = llm_analysis.analyze(
                [self._row("甲"), self._row("乙", no_ranked=True)], [self._row("丙")])
        self.assertIn("62%", text)
        self.assertEqual(summary, "上方 1 人 · 下方 1 人（已去掉 乙）")
        self.assertIn("人数不对等", captured["prompt"])
        self.assertNotIn("乙｜", captured["prompt"])

    def test_analyze_needs_players_on_both_sides(self):
        with self.assertRaises(RuntimeError):
            llm_analysis.analyze([self._row("甲")], [self._row("乙", error="超时")])


class SettingsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.old_path, self.old_dir = settings.PATH, settings.APP_DIR
        settings.APP_DIR = Path(self.tmp.name)
        settings.PATH = Path(self.tmp.name) / "settings.json"

    def tearDown(self):
        settings.PATH, settings.APP_DIR = self.old_path, self.old_dir
        self.tmp.cleanup()

    def test_defaults_when_file_missing(self):
        loaded = settings.load()
        expected = settings.defaults()
        self.assertEqual(loaded["base_url"], expected["base_url"])
        self.assertEqual(loaded["model"], expected["model"])
        self.assertFalse(loaded["minimize_to_tray"])
        self.assertEqual(loaded["success_sound"], sounds.DEFAULT)
        self.assertEqual(loaded["ocr_fixes"], {})

    def test_round_trip(self):
        settings.save({"base_url": " http://127.0.0.1:1/v1 ", "api_key": " k ",
                       "model": " m ", "minimize_to_tray": True,
                       "reasoning": "medium",
                       "success_sound": "tada",
                       "theme_mode": "light", "accent": "pink",
                       "background_blur": 35, "background_dim": 60})
        self.assertEqual(settings.load(), {
            "base_url": "http://127.0.0.1:1/v1", "api_key": "k",
            "model": "m", "minimize_to_tray": True, "reasoning": "medium",
            "success_sound": "tada",
            "theme_mode": "light", "accent": "pink", "ocr_fixes": {},
            "background_blur": 35, "background_dim": 60,
            "layout": {}, "llm_usage": {},
        })

    def test_background_defaults_to_20_20(self):
        self.assertEqual(settings.load()["background_blur"], 20)
        self.assertEqual(settings.load()["background_dim"], 20)

    def test_background_percent_is_clamped(self):
        # 越界的数字夹到 0-100，类型不对的退回默认 20
        for bad, expected in ((-10, 0), (250, 100), ("20", 20), (None, 20), (True, 20)):
            settings.save({"background_blur": bad, "background_dim": bad})
            loaded = settings.load()
            self.assertEqual(loaded["background_blur"], expected, bad)
            self.assertEqual(loaded["background_dim"], expected, bad)

    def test_reasoning_validated(self):
        settings.save({"reasoning": "high"})
        self.assertEqual(settings.load()["reasoning"], "high")
        settings.save({"reasoning": "ultra"})
        self.assertEqual(settings.load()["reasoning"], "high")
        settings.save({"theme_mode": "dark"})
        self.assertEqual(settings.load()["reasoning"], "high")

    def test_layout_round_trip_and_validation(self):
        layout = {"window": [10, 20, 1200, 800], "maximized": True,
                  "body": [260, 900], "main": [500, 300]}
        settings.save({"layout": layout})
        self.assertEqual(settings.load()["layout"], layout)
        settings.save({"layout": {"window": [1, 2], "body": ["a", 1],
                                  "main": [10, 20], "maximized": "yes"}})
        self.assertEqual(settings.load()["layout"], {"main": [10, 20]})

    def test_saving_other_settings_keeps_layout(self):
        layout = {"window": [10, 20, 1200, 800], "body": [260, 900]}
        settings.save({"layout": layout})
        settings.save({"model": "m2", "theme_mode": "dark"})
        loaded = settings.load()
        self.assertEqual(loaded["layout"], layout)
        self.assertEqual(loaded["model"], "m2")

    def test_columns_and_checks_round_trip(self):
        layout = {"columns": [34, 100, 84], "checks": {"auto_parse": True, "llm": False}}
        settings.save({"layout": layout})
        self.assertEqual(settings.load()["layout"], layout)
        settings.save({"layout": {"columns": [0, "宽"], "checks": {"llm": "yes", 1: True}}})
        self.assertEqual(settings.load()["layout"], {})

    def test_usage_accumulates_and_resets_on_new_day(self):
        with mock.patch.object(settings, "today", return_value="2026-11-27"):
            settings.record_usage(1000, 200)
            usage = settings.record_usage(500, 50)
            self.assertEqual(usage, {"day": "2026-11-27", "calls": 2,
                                     "prompt": 1500, "completion": 250})
            self.assertEqual(settings.load()["llm_usage"], usage)
            self.assertEqual(settings.usage_text(),
                             "今天 2 次调用 · 输入 1.5k / 输出 250 tokens")
        with mock.patch.object(settings, "today", return_value="2026-11-28"):
            self.assertEqual(settings.usage_text(), "今天还没调用过 LLM 接口")
            usage = settings.record_usage(None, None)
            self.assertEqual(usage, {"day": "2026-11-28", "calls": 1,
                                     "prompt": 0, "completion": 0})

    def test_saving_other_settings_keeps_usage(self):
        settings.record_usage(30, 7)
        stored = settings.load()["llm_usage"]
        settings.save({"model": "m3"})
        self.assertEqual(settings.load()["llm_usage"], stored)

    def test_ocr_fixes_round_trip_and_filtering(self):
        settings.save({"ocr_fixes": {"、": "丶", "ゝ": "X", "ab": "c", "": "x"}})
        self.assertEqual(settings.load()["ocr_fixes"], {"、": "丶", "ゝ": "X"})


class BrowserRefreshTest(unittest.TestCase):
    def refresh(self, search_error=None, hide_error=None):
        window = mock.Mock()
        window.hide.side_effect = hide_error
        commands = io.StringIO("\n".join(
            json.dumps(command) for command in
            ({"cmd": "refresh", "names": ["青空"]}, {"cmd": "quit"})))
        state = {"closing": False}
        with (
            mock.patch.object(sys, "stdin", commands),
            mock.patch.object(web_refresh, "_run", side_effect=search_error) as run,
            mock.patch.object(web_refresh, "_emit") as emit,
        ):
            web_refresh._serve(window, state)
        run.assert_called_once_with(window, ["青空"])
        self.assertEqual(window.method_calls, [mock.call.show(), mock.call.hide(), mock.call.destroy()])
        self.assertTrue(state["closing"])
        return [call.args[0] for call in emit.call_args_list]

    def test_refresh_hides_window_before_signalling_done(self):
        events = self.refresh()
        self.assertEqual([event["event"] for event in events], ["ready", "shown", "hidden", "done"])
        self.assertEqual(events[-1], {"event": "done", "ok": True, "hidden": True})

    def test_refresh_error_still_hides_window(self):
        events = self.refresh(search_error=RuntimeError("search"))
        self.assertEqual([event["event"] for event in events][-3:], ["error", "hidden", "done"])
        self.assertEqual(events[-1], {"event": "done", "ok": False, "hidden": True})

    def test_native_hide_error_still_finishes_refresh_and_destroys_window(self):
        events = self.refresh(hide_error=RuntimeError("hide"))
        self.assertEqual(events[-1], {"event": "done", "ok": True, "hidden": False})


class ThemeTest(unittest.TestCase):
    def test_palettes_and_qss(self):
        for mode in ("light", "dark"):
            pal = theme.palette(mode, "pink")
            self.assertEqual(pal["mode"], mode)
            self.assertEqual(pal["accent"], "#FF7AB6")
            qss = theme.build_qss(pal)
            self.assertIn(pal["card"], qss)
            self.assertNotIn("$", qss)

    def test_unknown_accent_falls_back(self):
        self.assertEqual(theme.accent("missing")["key"], "cyan")


class SoundsTest(unittest.TestCase):
    def test_options_and_normalize(self):
        keys = [key for key, _label in sounds.options()]
        self.assertIn("notify", keys)
        self.assertIn("off", keys)
        self.assertEqual(sounds.normalize("missing"), sounds.DEFAULT)
        self.assertFalse(sounds.play("off"))


class LlmModelsTest(unittest.TestCase):
    def test_list_models_sorted_and_deduplicated(self):
        payload = {"data": [{"id": "b"}, {"id": "a"}, {"id": "a"}]}
        with mock.patch.object(llm_ocr, "_request_json", return_value=payload):
            models = llm_ocr.list_models(
                {"base_url": "http://x/v1", "api_key": "", "model": "m"})
        self.assertEqual(models, ["a", "b"])


class StorageTest(unittest.TestCase):
    def test_data_lives_in_documents_not_program_folder(self):
        """数据在「文档」下的文件夹里，打包产物不带个人信息。"""
        with tempfile.TemporaryDirectory() as tmp:
            documents = Path(tmp) / "Documents"
            documents.mkdir()
            with mock.patch.object(storage, "_documents", return_value=documents):
                folder = storage.data_folder()
            self.assertEqual(folder.resolve(), (documents / storage.FOLDER_NAME).resolve())
            self.assertTrue(folder.is_dir())

    def test_legacy_folders_include_program_dir_and_appdata(self):
        folders = storage.legacy_folders()
        self.assertTrue(any(folder.name == "DakanuQuery_data" for folder in folders))
        self.assertTrue(any(folder.name == "DakanuQuery" for folder in folders))

    def test_migrate_copies_old_files_once(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            documents = root / "Documents"
            documents.mkdir()
            legacy = root / "DakanuQuery_data"
            legacy.mkdir()
            (legacy / "history.json").write_text("[]", encoding="utf-8")
            (legacy / "background.png").write_bytes(b"png")
            (legacy / "cache.json").write_text("{}", encoding="utf-8")
            with mock.patch.object(storage, "_documents", return_value=documents), \
                    mock.patch.object(storage, "legacy_folders", return_value=[legacy]):
                target = storage.data_folder()
                storage.migrate()
                self.assertTrue((target / "history.json").exists())
                self.assertTrue((target / "cache.json").exists())
                self.assertTrue((target / "background.png").exists())
                # 目标已存在时不会被覆盖
                (target / "history.json").write_text("[\"new\"]", encoding="utf-8")
                (legacy / "history.json").write_text("[\"old\"]", encoding="utf-8")
                storage.migrate()
                self.assertEqual((target / "history.json").read_text(encoding="utf-8"),
                                 "[\"new\"]")


class HistoryStorageTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.old_folder = storage.data_folder
        self.old_legacy = history.LEGACY
        storage.data_folder = self._folder
        history.LEGACY = self.root / "legacy" / "history.json"

    def tearDown(self):
        storage.data_folder = self.old_folder
        history.LEGACY = self.old_legacy
        self.tmp.cleanup()

    def _folder(self):
        folder = self.root / storage.FOLDER_NAME
        folder.mkdir(parents=True, exist_ok=True)
        return folder

    def test_round_trip_in_program_folder(self):
        entries = [{"time": "2026-11-26 03:00", "rows": [{"name": "甲"}]}]
        history.save(entries)
        self.assertEqual(history.load(), entries)
        self.assertTrue((self._folder() / "history.json").exists())

    def test_legacy_history_is_moved(self):
        entries = [{"time": "2026-11-25 20:00", "rows": [{"name": "乙"}]}]
        history.LEGACY.parent.mkdir(parents=True)
        history.LEGACY.write_text(json.dumps(entries, ensure_ascii=False), encoding="utf-8")
        self.assertEqual(history.load(), entries)
        self.assertFalse(history.LEGACY.exists())

    def test_draft_is_replaced_by_results(self):
        history.start_run("2026-11-26 04:00")
        entries = history.load()
        self.assertEqual(len(entries), 1)
        self.assertTrue(entries[0]["draft"])
        self.assertEqual(entries[0]["rows"], [])
        history.save_run([{"name": "甲"}], "2026-11-26 04:00", replace=True)
        entries = history.load()
        self.assertEqual(len(entries), 1)
        self.assertNotIn("draft", entries[0])
        self.assertEqual(entries[0]["rows"], [{"name": "甲"}])
        self.assertTrue((self._folder() / "history.json").exists())


class QueryCacheTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.old_folder = storage.data_folder
        storage.data_folder = self._folder

    def tearDown(self):
        storage.data_folder = self.old_folder
        self.tmp.cleanup()

    def _folder(self):
        folder = self.root / storage.FOLDER_NAME
        folder.mkdir(parents=True, exist_ok=True)
        return folder

    def test_round_trip_and_uid(self):
        row = {"name": "甲", "uid": "1"}
        query_cache.put("甲", row)
        self.assertEqual(query_cache.get("甲"), row)
        self.assertEqual(query_cache.get("甲", "1"), row)
        self.assertIsNone(query_cache.get("甲", "2"))

    def test_legacy_entries_are_ignored(self):
        row = {"name": "甲", "uid": "1"}
        path = self._folder() / "cache.json"
        path.write_text(json.dumps({"甲": {"time": "2099-01-01T00:00:00", "row": row}},
                                   ensure_ascii=False), encoding="utf-8")
        self.assertIsNone(query_cache.get("甲"))

    def test_expired_entry_ignored(self):
        now = datetime(2026, 11, 26, 12, 0, 0)
        with mock.patch.object(query_cache, "_now", return_value=now):
            query_cache.put("甲", {"name": "甲", "uid": "1"})
        with mock.patch.object(query_cache, "_now", return_value=now + timedelta(hours=13)):
            self.assertIsNone(query_cache.get("甲"))

    def test_failed_result_not_saved(self):
        query_cache.put("甲", {"name": "甲", "error": "失败"})
        self.assertIsNone(query_cache.get("甲"))


class _FakeResponse:
    def __init__(self, status=200, body=b'{"ok": true}', will_close=False, encoding=None):
        self.status = status
        self.will_close = will_close
        self.encoding = encoding
        self._body = body

    def read(self):
        return self._body

    def getheader(self, name, default=None):
        if name.lower() == "content-encoding":
            return self.encoding
        return default


class _FakeConnection:
    """假连接：按 script 依次返回响应或抛异常，并统计建了几条。"""

    created = 0
    script = []

    def __init__(self, host, port=443, timeout=None, context=None):
        type(self).created += 1
        self.host = host
        self.closed = False

    def request(self, method, path, headers=None):
        self.last_request = (method, path)

    def getresponse(self):
        action = type(self).script.pop(0) if type(self).script else _FakeResponse()
        if isinstance(action, Exception):
            raise action
        return action

    def close(self):
        self.closed = True


class ClientTest(unittest.TestCase):
    def setUp(self):
        patcher = mock.patch.object(dakanu_api.http.client, "HTTPSConnection", _FakeConnection)
        patcher.start()
        self.addCleanup(patcher.stop)
        _FakeConnection.created = 0
        _FakeConnection.script = []
        old_cache = dict(dakanu_api._ip_cache)
        dakanu_api._ip_cache.update(at=time.monotonic(), ips=["10.0.0.1"])

        def restore():
            dakanu_api._ip_cache.clear()
            dakanu_api._ip_cache.update(old_cache)
        self.addCleanup(restore)

    def test_reuses_one_connection_for_many_requests(self):
        client = dakanu_api.Client()
        _FakeConnection.script = [_FakeResponse(), _FakeResponse()]
        client.get("/api/summoner/1/cache")
        client.get("/api/summoner/1/cache")
        self.assertEqual(_FakeConnection.created, 1)

    def test_retries_with_new_connection_when_reused_one_fails(self):
        client = dakanu_api.Client()
        _FakeConnection.script = [_FakeResponse(),
                                  ConnectionResetError("服务器关掉了连接"),
                                  _FakeResponse()]
        self.assertEqual(client.get("/api/summoner/1/cache").status_code, 200)
        self.assertEqual(client.get("/api/summoner/1/cache").status_code, 200)
        self.assertEqual(_FakeConnection.created, 2)

    def test_drops_connection_when_server_asks_to_close(self):
        client = dakanu_api.Client()
        _FakeConnection.script = [_FakeResponse(will_close=True), _FakeResponse()]
        client.get("/api/summoner/1/cache")
        client.get("/api/summoner/1/cache")
        self.assertEqual(_FakeConnection.created, 2)

    def test_gives_up_after_configured_attempts(self):
        client = dakanu_api.Client()
        _FakeConnection.script = [ConnectionResetError("失败")] * dakanu_api.REQUEST_ATTEMPTS
        with self.assertRaises(dakanu_api.NetworkError):
            client.get("/api/summoner/1/cache")
        self.assertEqual(_FakeConnection.created, dakanu_api.REQUEST_ATTEMPTS)

    def test_reports_5xx_after_trying(self):
        client = dakanu_api.Client()
        _FakeConnection.script = [_FakeResponse(status=502, body=b"bad gateway")]
        response = client.get("/api/summoner/1/cache")
        self.assertEqual(response.status_code, 502)

    def test_decompresses_gzip_response(self):
        payload = json.dumps({"ok": True}).encode("utf-8")
        _FakeConnection.script = [_FakeResponse(body=gzip.compress(payload), encoding="gzip")]
        client = dakanu_api.Client()
        response = client.get("/api/summoner/1/cache")
        self.assertEqual(response.json(), {"ok": True})

    def test_ignored_ip_is_skipped(self):
        def fake_getaddrinfo(*_args, **_kwargs):
            return [(2, 1, 6, "", ("39.173.157.75", 443)),
                    (2, 1, 6, "", ("43.169.14.133", 443))]

        with mock.patch.object(dakanu_api.socket, "getaddrinfo", fake_getaddrinfo):
            dakanu_api._ip_cache.update(at=0.0, ips=[])
            self.assertEqual(dakanu_api._site_ips(), ["39.173.157.75"])

    def test_uses_fallback_ips_when_dns_fails(self):
        def fake_getaddrinfo(*_args, **_kwargs):
            raise OSError("DNS 解析失败")

        with mock.patch.object(dakanu_api.socket, "getaddrinfo", fake_getaddrinfo):
            dakanu_api._ip_cache.update(at=0.0, ips=[])
            self.assertEqual(dakanu_api._site_ips(), dakanu_api.FALLBACK_IPS)

    def test_sends_region_header(self):
        self.assertEqual(dakanu_api.HEADERS["Host"], "dakanu.cn")
        self.assertEqual(dakanu_api.HEADERS["X-Karabi-Region"], "cn")


class ErrorTextTest(unittest.TestCase):
    def test_translates_session_required(self):
        body = json.dumps({"ok": False, "code": "session_required",
                           "error": "查询会话不可用或已过期"}).encode("utf-8")
        response = dakanu_api.Response(409, body)
        self.assertEqual(dakanu_api._error_text(response), "网站查询服务暂时不可用，请稍后重试")

    def test_keeps_other_errors(self):
        body = json.dumps({"ok": False, "error": "上游服务繁忙"}).encode("utf-8")
        self.assertEqual(dakanu_api._error_text(dakanu_api.Response(500, body)), "上游服务繁忙")

    def test_falls_back_to_status_code(self):
        self.assertEqual(dakanu_api._error_text(dakanu_api.Response(502, b"<html>")), "HTTP 502")


class RecognizerTest(unittest.TestCase):
    def test_sample_screenshot(self):
        self.assertEqual(recognizer.recognize(SAMPLE), EXPECTED_NAMES)

    def test_other_layout_rows_are_found(self):
        # 1280x720、蓝队在上方的另一套布局：行定位必须找到 10 行，常见名字要能正确识别
        # 小图混合中英文名 OCR 有误差，靠查询时的“近似匹配”兜底，这里只要求行定位和部分名字可靠
        names = recognizer.recognize(SAMPLE_SMALL)
        self.assertEqual(len(names), 10)
        self.assertGreaterEqual(sum(1 for name in names if name in SMALL_EXPECTED), 3)
        self.assertIn("山海天地之间", names)


if __name__ == "__main__":
    unittest.main()
