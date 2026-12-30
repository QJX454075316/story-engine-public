#!/usr/bin/env python3
"""numeric_drift 纯函数层的回归防线。

这些抽取器的误报会直接变成「写作助手开始乱报错」——比漏报更难接受。
所以两类都要测：该抽到的必须抽到，不该抽的一句都不许抽。
"""

import unittest

from python_langgraph import numeric_drift as nd


class ChineseNumberTest(unittest.TestCase):
    def test_basic(self):
        self.assertEqual(nd.cn_to_int("四十七"), 47)
        self.assertEqual(nd.cn_to_int("四百七十"), 470)
        self.assertEqual(nd.cn_to_int("九十七"), 97)
        self.assertEqual(nd.cn_to_int("三百一十"), 310)
        self.assertEqual(nd.cn_to_int("十"), 10)

    def test_wan_unit(self):
        self.assertEqual(nd.cn_to_int("一万"), 10000)
        self.assertEqual(nd.cn_to_int("两万"), 20000)

    def test_arabic_passthrough(self):
        self.assertEqual(nd.cn_to_int("23"), 23)
        self.assertEqual(nd.cn_to_int("2026"), 2026)

    def test_invalid(self):
        self.assertIsNone(nd.cn_to_int(""))
        self.assertIsNone(nd.cn_to_int(None))
        self.assertIsNone(nd.cn_to_int("abc"))


class DateExtractionTest(unittest.TestCase):
    def test_chinese_and_arabic(self):
        self.assertEqual(nd.parse_date("四月十一日"), (4, 11))
        self.assertEqual(nd.parse_date("4月14日"), (4, 14))
        self.assertEqual(nd.parse_date("五月九号"), (5, 9))

    def test_out_of_range_rejected(self):
        self.assertIsNone(nd.parse_date("13月1日"))
        self.assertIsNone(nd.parse_date("没有日期"))

    def test_extract_returns_positions(self):
        text = "三月六日，四十七万。五月九日，十九万。"
        got = [pair for _raw, pair, _pos in nd.extract_dates(text)]
        self.assertEqual(got, [(3, 6), (5, 9)])


class MoneyExtractionTest(unittest.TestCase):
    def test_wan(self):
        got = {value for _raw, value, _pos in nd.extract_money("四十七万，三十一万")}
        self.assertEqual(got, {470000, 310000})

    def test_arabic_money(self):
        got = {value for _raw, value, _pos in nd.extract_money("470万和1.5万")}
        self.assertEqual(got, {4700000, 15000})

    def test_ignores_non_money_numbers(self):
        """「十七个文件」「三点十七分」不能被当成金额。"""
        self.assertEqual(nd.extract_money("导出十七个文件，少了两个。"), [])


class TimeExtractionTest(unittest.TestCase):
    def test_with_prefix(self):
        got = [value for value, _pos in nd.extract_times("凌晨三点十七分，有人进来了。")]
        self.assertEqual(got, ["03:17"])

    def test_with_fen_marker(self):
        """「十一点二十三分」没有时段前缀，但有「分」，应识别。"""
        got = [value for value, _pos in nd.extract_times("十一点二十三分，她导出文件。")]
        self.assertEqual(got, ["11:23"])

    def test_afternoon_prefix_converts_to_24h(self):
        got = [value for value, _pos in nd.extract_times("下午三点，会议室。")]
        self.assertEqual(got, ["15:00"])

    def test_colon_format(self):
        got = [value for value, _pos in nd.extract_times("时间 23:47，门禁记录。")]
        self.assertEqual(got, ["23:47"])

    def test_no_false_positive_on_idioms(self):
        """「重点」「一点小事」「一点点」不是时刻。"""
        text = "这是重点，有一点小事，一点点而已，有点累。"
        self.assertEqual(nd.extract_times(text), [])


class SummarizeFactsTest(unittest.TestCase):
    def test_renders_all_sections(self):
        facts = {
            "story_clock": {"date": "4月14日", "time": "09:00", "label": "审计进场"},
            "money": [{"value": 4700000, "display": "四百七十万", "label": "原件", "chapter": 3}],
            "promises": [{"maker": "IT 男孩", "content": "四点还电脑", "chapter": 4,
                          "status": "open"}],
            "retired": [{"value": "五月九日"}],
        }

        text = "\n".join(nd.summarize_facts(facts))

        self.assertIn("【已确立的事实", text)
        self.assertIn("4,700,000", text)
        self.assertIn("IT 男孩", text)
        self.assertIn("五月九日", text)

    def test_empty_facts_returns_empty(self):
        """空账本不该渲染出一段「本章没有事实」的空话塞进提示词。"""
        self.assertEqual(nd.summarize_facts(None), [])
        self.assertEqual(nd.summarize_facts({}), [])


class RetiredPriorityTest(unittest.TestCase):
    """同一个值既是「未来日期」又是「已废弃错值」时，只报后者。

    后者带着「改成哪个值」，前者只会说「这件事还没发生」。两条一起报是噪声，
    只报前者则把最有用的信息藏起来了——这个 bug 是连接器单元测试先抓到的。
    """

    def setUp(self):
        self.facts = {
            "story_clock": {"chapter": 4, "date": "4月14日"},
            "dates": [],
            "money": [],
            "retired": [{"value": "五月九日", "replaced_by": "三月三十一日", "reason": "未发生"}],
        }

    def test_retired_value_wins_over_future_date(self):
        issues = nd.check_numeric_drift("卷宗上写着五月九日。", self.facts, 4)
        subtypes = [i["subtype"] for i in issues]
        self.assertIn("retired_value", subtypes)
        self.assertNotIn("future_date", subtypes)

    def test_suggestion_contains_replacement(self):
        issues = nd.check_numeric_drift("卷宗上写着五月九日。", self.facts, 4)
        retired = [i for i in issues if i["subtype"] == "retired_value"][0]
        self.assertIn("三月三十一日", retired["suggestion"])

    def test_plain_future_date_still_reported(self):
        issues = nd.check_numeric_drift("五月一日，审计进场。", self.facts, 4)
        self.assertIn("future_date", [i["subtype"] for i in issues])


if __name__ == "__main__":
    unittest.main()
