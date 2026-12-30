"""connector/bin/server.py 的单元测试（零依赖，用标准库 unittest）。

**为什么需要这个文件**：连接器是零依赖移植版，逻辑与主仓库
`python_langgraph/numeric_drift.py` 重复（一份 377 行 + 一份移植进 1595 行 server.py）。
主仓库那份有 20 多个测试，连接器这份此前一行测试都没有——而 MCP 正是实际在用的路径。
两边已经漂移过一次（`1.5万` 抽不到、空账本仍渲染两行空话），靠人眼比对才发现。

跑法（不需要 pytest，跟连接器本身一样零依赖）：

    /usr/bin/python3 -m unittest discover -s connector/tests -v
"""

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
BIN = HERE.parent / "bin"
sys.path.insert(0, str(BIN))

import server  # noqa: E402


# ---------------------------------------------------------------- 夹具

FACTS = {
    "version": 1,
    "story_clock": {"chapter": 4, "date": "4月14日", "label": "审计组进场当天上午"},
    "dates": [
        {"id": "d1", "value": "三月一日", "label": "第一笔专项采购", "chapter": 2},
    ],
    "money": [
        {"id": "m1", "value": 4700000, "display": "四百七十万", "label": "第一笔原件", "chapter": 3},
    ],
    "times": [
        {"id": "t1", "value": "23:29", "label": "林墨离开公司", "chapter": 4},
    ],
    "objects": [
        {"id": "o1", "name": "档案室钥匙", "count": 3, "holders": ["行政部", "经理", "老周"], "chapter": 3},
    ],
    "promises": [
        {"id": "p1", "who": "IT 男孩", "what": "16:00 前归还电脑", "chapter": 4},
    ],
    "retired": [
        {"value": "五月九日", "replaced_by": "三月三十一日", "reason": "故事当前时间未到"},
    ],
}


def build_work(root: Path, *, facts=FACTS, chapters=None, threads=None):
    """在 root 下造一个最小作品目录。"""
    root.mkdir(parents=True, exist_ok=True)
    (root / "chapters").mkdir(exist_ok=True)
    (root / ".novel").mkdir(exist_ok=True)

    (root / "characters.json").write_text(json.dumps({
        "char_lin": {"static": {"name": "林墨", "identity": "对账员"}},
        "char_chen": {"name": "陈默", "traits": ["冷静"]},
    }, ensure_ascii=False), encoding="utf-8")
    (root / "worldviews.json").write_text(json.dumps({
        "world_name": "现代都市", "taboos": ["枪"],
    }, ensure_ascii=False), encoding="utf-8")

    for item in (chapters or [{"order": 1, "title": "第一章", "content": "林墨走进办公室。"}]):
        (root / "chapters" / ("%03d.json" % item["order"])).write_text(
            json.dumps(item, ensure_ascii=False), encoding="utf-8")

    if facts is not None:
        (root / ".novel" / "facts.json").write_text(
            json.dumps(facts, ensure_ascii=False), encoding="utf-8")
    if threads is not None:
        (root / ".novel" / "threads.json").write_text(
            json.dumps({"threads": threads}, ensure_ascii=False), encoding="utf-8")
    return root


class TempWorkCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()


# ---------------------------------------------------------------- 中文数字

class ChineseNumberTest(unittest.TestCase):
    def test_units_and_tens(self):
        cases = {"一": 1, "十": 10, "十五": 15, "二十三": 23, "四十七": 47, "九十七": 97}
        for text, want in cases.items():
            self.assertEqual(server._cn_to_int(text), want, text)

    def test_hundreds(self):
        self.assertEqual(server._cn_to_int("三百一十"), 310)
        self.assertEqual(server._cn_to_int("四百七十"), 470)

    def test_arabic_passthrough(self):
        self.assertEqual(server._cn_to_int("23"), 23)

    def test_garbage_returns_none(self):
        for text in ("", "abc", "一点"):
            self.assertIsNone(server._cn_to_int(text), text)


# ---------------------------------------------------------------- 抽取

class ExtractTest(unittest.TestCase):
    def test_date_pair(self):
        self.assertEqual(server._date_pair("四月十一日"), (4, 11))
        self.assertEqual(server._date_pair("4月14日"), (4, 14))
        self.assertIsNone(server._date_pair("四月"))

    def test_extract_money(self):
        got = {value for _raw, value, _pos in server._extract_money("四十七万，四百七十万")}
        self.assertEqual(got, {470000, 4700000})

    def test_extract_money_decimal(self):
        """1.5万 曾抽不到——cn_to_int 遇小数点返回 None。"""
        got = {value for _raw, value, _pos in server._extract_money("合同金额 1.5万")}
        self.assertEqual(got, {15000})

    def test_extract_dates(self):
        raw = [r for r, _pair, _pos in server._extract_dates("三月一日和 3月31日")]
        self.assertEqual(len(raw), 2)

    def test_extract_times_clock_format(self):
        got = [value for value, _pos in server._extract_times("二十三点二十九分，23:29 出楼")]
        self.assertIn("23:29", got)

    def test_times_no_false_positive(self):
        """「重点」「一点小事」「一点点」不是时刻——这是误报防护的主战场。"""
        for text in ("这是重点。", "有一点小事。", "一点点而已。"):
            self.assertEqual(server._extract_times(text), [], text)


# ---------------------------------------------------------------- 数字对账

class NumericDriftTest(unittest.TestCase):
    def subtypes(self, text, facts=FACTS, order=4):
        return [i["subtype"] for i in server.check_numeric_drift(text, facts, order)]

    def test_no_facts_returns_empty(self):
        self.assertEqual(server.check_numeric_drift("五月九日，四十七万。", None, 4), [])
        self.assertEqual(server.check_numeric_drift("五月九日。", {}, 4), [])

    def test_retired_value(self):
        """已废弃的值要报 retired_value（带「改用哪个值」），而不是笼统的未来日期。"""
        self.assertIn("retired_value", self.subtypes("卷宗上写着五月九日。"))
        self.assertNotIn("future_date", self.subtypes("卷宗上写着五月九日。"))

    def test_future_date(self):
        self.assertIn("future_date", self.subtypes("五月一日，审计进场。"))

    def test_far_future_not_flagged(self):
        """超过 180 天视为跨年/远期，不报——避免把「明年一月」误判成写错。"""
        self.assertNotIn("future_date", self.subtypes("十二月一日，审计进场。"))

    def test_registered_date_passes(self):
        self.assertEqual(self.subtypes("三月一日，第一笔。"), [])

    def test_unregistered_money(self):
        self.assertIn("unregistered_money", self.subtypes("四十七万。"))

    def test_registered_money_passes(self):
        self.assertNotIn("unregistered_money", self.subtypes("四百七十万。"))

    def test_clock_stale(self):
        self.assertIn("clock_stale", self.subtypes("林墨合上卷宗。", order=5))

    def test_no_time_anchor_only_for_long_text(self):
        long_text = "林墨合上卷宗。" * 200
        self.assertIn("no_time_anchor", self.subtypes(long_text))
        self.assertNotIn("no_time_anchor", self.subtypes("林墨合上卷宗。"))

    def test_issue_shape(self):
        issue = server.check_numeric_drift("五月九日。", FACTS, 4)[0]
        for key in ("type", "subtype", "severity", "description"):
            self.assertIn(key, issue)
        self.assertEqual(issue["type"], "numeric_drift")


# ---------------------------------------------------------------- 账本合并

class FactMergeTest(unittest.TestCase):
    def test_idempotent(self):
        base = {"version": 1, "money": [{"value": 4700000, "label": "第一笔"}]}
        scanned = {"money": [{"value": 4700000}, {"value": 310000}]}
        merged, added, _skipped = server._merge_facts(base, scanned)
        self.assertEqual(added, 1)
        self.assertEqual(len(merged["money"]), 2)

    def test_retired_values_never_absorbed(self):
        base = {"version": 1, "dates": [], "retired": [{"value": "五月九日"}]}
        merged, added, skipped = server._merge_facts(base, {"dates": [{"value": "五月九日"}]})
        self.assertEqual(added, 0)
        self.assertEqual(skipped, 1)
        self.assertEqual(merged["dates"], [])

    def test_date_key_normalization(self):
        """「三月一日」和「3月1日」必须算同一条，否则每次扫描都重复追加。"""
        base = {"version": 1, "dates": [{"value": "三月一日"}]}
        merged, added, _skipped = server._merge_facts(base, {"dates": [{"value": "3月1日"}]})
        self.assertEqual(added, 0)
        self.assertEqual(len(merged["dates"]), 1)

    def test_base_untouched(self):
        base = {"version": 1, "money": []}
        server._merge_facts(base, {"money": [{"value": 10000}]})
        self.assertEqual(base["money"], [], "合并不得就地修改传入的账本")


# ---------------------------------------------------------------- 检查入口

class CheckTextTest(TempWorkCase):
    def test_name_variant_detected(self):
        build_work(self.root)
        characters = server.load_characters(self.root)
        payload = server.check_text("林墨走进会议室。小林坐下。", characters, {}, None, None)
        self.assertFalse(payload["valid"])
        self.assertTrue(any(i["type"] == "character_name" for i in payload["issues"]))

    def test_taboo_is_critical(self):
        payload = server.check_text("他掏出一把枪。", [], {"taboos": ["枪"]}, None, None)
        self.assertEqual(payload["issues"][0]["severity"], "critical")

    def test_dimensions_include_numeric_drift(self):
        payload = server.check_text("林墨走进办公室。", [], {}, None, FACTS)
        self.assertIn("numeric_drift", payload["checked_by"]["dimensions"])
        self.assertIn("limits", payload["checked_by"])

    def test_facts_none_drops_dimension(self):
        payload = server.check_text("林墨走进办公室。", [], {}, None, None)
        self.assertNotIn("numeric_drift", payload["checked_by"]["dimensions"])

    def test_score_drops_with_issues(self):
        clean = server.check_text("林墨走进办公室。", [], {}, None, None)
        bad = server.check_text("他掏出一把枪。", [], {"taboos": ["枪"]}, None, None)
        self.assertEqual(clean["score"], 100)
        self.assertLess(bad["score"], 100)


# ---------------------------------------------------------------- 工具契约

class ToolContractTest(TempWorkCase):
    def test_check_consistency_missing_dir(self):
        payload = server.tool_check_consistency(str(self.root / "nope"))
        self.assertIn("error", payload)

    def test_check_consistency_inline_text_has_no_facts(self):
        payload = server.tool_check_consistency(None, text="林墨走进办公室。")
        self.assertTrue(payload["valid"])
        self.assertNotIn("numeric_drift", payload["checked_by"]["dimensions"])

    def test_check_consistency_reads_facts(self):
        build_work(self.root, chapters=[{"order": 4, "content": "卷宗上写着五月九日。"}])
        payload = server.tool_check_consistency(str(self.root), 4)
        self.assertFalse(payload["valid"])
        self.assertIn("numeric_drift", [i["type"] for i in payload["issues"]])

    def test_sync_facts_scan_never_writes(self):
        build_work(self.root, facts=None)
        payload = server.tool_sync_facts(str(self.root), mode="scan")
        self.assertFalse(payload["written"], "scan 必须明确声明没落盘")
        self.assertTrue(payload.get("warning"))
        self.assertFalse((self.root / ".novel" / "facts.json").exists())

    def test_sync_facts_write_persists(self):
        build_work(self.root, facts=None)
        payload = server.tool_sync_facts(str(self.root), mode="write")
        self.assertTrue(payload["written"])
        self.assertTrue((self.root / ".novel" / "facts.json").exists())

    def test_prepare_context_lists_open_threads_only(self):
        build_work(self.root, threads=[
            {"id": "t1", "title": "丢失的第二份文件", "status": "open"},
            {"id": "t2", "title": "卡被刷", "status": "resolved"},
        ])
        payload = server.tool_prepare_chapter_context(str(self.root), 2)
        titles = [t["title"] for t in payload["materials"]["open_threads"]]
        self.assertEqual(titles, ["丢失的第二份文件"])
        self.assertIn("instruction", payload)

    def test_list_chapters_orders_by_number(self):
        build_work(self.root, chapters=[
            {"order": 2, "content": "第二章"},
            {"order": 1, "content": "第一章"},
        ])
        payload = server.tool_list_chapters(str(self.root))
        self.assertEqual([c["order"] for c in payload["chapters"]], [1, 2])


# ---------------------------------------------------------------- list_works 过滤

class ListWorksTest(unittest.TestCase):
    def test_filters_missing_paths(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            alive = home / "book"
            alive.mkdir()
            (home / "recent-works.json").write_text(json.dumps({"works": [
                {"id": "w1", "title": "活着的作品", "path": str(alive)},
                {"id": "w2", "title": "已失效", "path": "/var/folders/gone/book"},
                {"id": "w3", "title": "路径为空", "path": None},
            ]}, ensure_ascii=False), encoding="utf-8")

            old = os.environ.get("AI_NOVEL_HOME")
            os.environ["AI_NOVEL_HOME"] = str(home)
            try:
                payload = server.tool_list_works()
            finally:
                if old is None:
                    os.environ.pop("AI_NOVEL_HOME", None)
                else:
                    os.environ["AI_NOVEL_HOME"] = old

            paths = [w["path"] for w in payload["works"]]
            self.assertEqual(paths, [str(alive)])
            # path 指向不存在目录 → missing；path 为空 → broken。两者分开报。
            self.assertEqual(payload["missing_count"], 1)
            self.assertEqual(payload["broken_count"], 1)
            self.assertTrue(all(w["exists"] for w in payload["works"]))


if __name__ == "__main__":
    unittest.main()
