"""数字对账：正文里的日期/金额/时刻 vs `.novel/facts.json` 事实账本。

为什么需要这一层
----------------
章节是有损的。摘要会被截断、跨三章以上的细节进不了上下文，于是每一章都在凭
记忆重造数字：第 2 章写「到家十一点四十」，第 4 章写「二十三点四十七出楼」，
两组数字从没碰过面，读者一算就穿帮。这类错误规则检查器一条都抓不到——因为它
只查称呼、性格、世界观禁忌，给 100 分。

本模块把「数字」从正文里抽出来单独对账，只做算术级判断：

- ``future_date``       正文日期晚于故事当前时间（写了还没发生的事）
- ``retired_value``     复活了账本里标记为「已废弃」的错值
- ``unregistered_money`` 金额不在账本里
- ``clock_stale``       本章比账本记录的那章更新，故事时间已推进但账本没跟上
- ``no_time_anchor``    整章没有明确日期或时刻，时间不落地

**抓不到的**：同一件事换了个说法（「三个不同的收款抬头」vs「收款方是同一家」）、
事件序列缺环（门禁只有「出」没有「进」）、物件悄悄换人。这些是语义级矛盾，
规则层不假装能查，需要人对着账本读一遍。

纯函数、无第三方依赖、不调模型。``connector/bin/server.py`` 里有一份自包含移植，
两份逻辑需保持一致。
"""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Tuple

FACTS_FILE = ".novel/facts.json"

# 中文数字 -> 数值。支持「四十七」「四百七十」「三百一十」「一万」。
CN_DIGITS: Dict[str, int] = {
    "零": 0, "〇": 0, "一": 1, "二": 2, "两": 2, "三": 3, "四": 4,
    "五": 5, "六": 6, "七": 7, "八": 8, "九": 9,
}
CN_UNITS: Dict[str, int] = {"十": 10, "百": 100, "千": 1000, "万": 10000, "亿": 100000000}

_DATE_RE = re.compile(
    r"(\d{1,2}|[一二三四五六七八九十]{1,3})\s*月\s*"
    r"(\d{1,2}|[一二三四五六七八九十]{1,3})\s*[日号]"
)
_TIME_COLON_RE = re.compile(r"(?<![\d:])(\d{1,2})\s*[:：]\s*(\d{2})(?![\d:])")
_TIME_POINT_RE = re.compile(
    r"(?<![\d.])(凌晨|清晨|早上|上午|中午|下午|傍晚|晚上|夜里|半夜)?\s*"
    r"(\d{1,2}|[一二三四五六七八九十]{1,3})\s*点\s*"
    r"(\d{1,2}|[一二三四五六七八九十]{1,3})?\s*(分)?"
)
_MONEY_RE = re.compile(
    r"(?<![\d.])(\d{1,9}(?:\.\d+)?|[一二三四五六七八九十百千]{1,6})\s*(万|亿)"
)

# 日期前出现这些词时说明是回忆/往年，不参与「未来日期」判定
_PAST_MARKERS = ("去年", "前年", "上一年", "那一年", "往年", "早些年", "六年前", "五年前")
# 这些词说明是有意的未来时间（计划/约定），不报
_FUTURE_INTENT_MARKERS = ("计划", "预计", "约定", "定在", "到期")

# 正文太短时不查「时间不落地」：开篇片段、纯对话段本来就可以没有时刻
_TIME_ANCHOR_MIN_LENGTH = 800


def cn_to_int(text: Any) -> Optional[int]:
    """中文数字转 int。失败返回 None。支持到「亿」。"""
    if text is None:
        return None
    text = str(text).strip()
    if not text:
        return None
    if text.isdigit():
        return int(text)

    total = 0
    section = 0
    number = 0
    matched = False
    for ch in text:
        if ch in CN_DIGITS:
            number = CN_DIGITS[ch]
            matched = True
        elif ch in CN_UNITS:
            unit = CN_UNITS[ch]
            matched = True
            if unit >= 10000:
                section = (section + number) * unit
                total += section
                section = 0
            else:
                if number == 0:
                    number = 1
                section += number * unit
            number = 0
        else:
            return None
    if not matched:
        return None
    return total + section + number


def parse_date(value: Any) -> Optional[Tuple[int, int]]:
    """从「4月14日」「四月十四日」里取 (月, 日)。取不到返回 None。"""
    match = _DATE_RE.search(str(value or ""))
    if not match:
        return None
    month = cn_to_int(match.group(1))
    day = cn_to_int(match.group(2))
    if month is None or day is None:
        return None
    if not (1 <= month <= 12 and 1 <= day <= 31):
        return None
    return (month, day)


def extract_dates(text: str) -> List[Tuple[str, Tuple[int, int], int]]:
    """抽出所有「X月Y日」，返回 [(原始串, (月,日), 位置)]。"""
    out: List[Tuple[str, Tuple[int, int], int]] = []
    for match in _DATE_RE.finditer(text):
        pair = parse_date(match.group(0))
        if pair:
            out.append((match.group(0), pair, match.start()))
    return out


def extract_money(text: str) -> List[Tuple[str, int, int]]:
    """抽出所有「N万 / N亿」，返回 [(原始串, 数值, 位置)]。"""
    out: List[Tuple[str, int, int]] = []
    for match in _MONEY_RE.finditer(text):
        raw_number = match.group(1)
        if raw_number.replace(".", "", 1).isdigit():
            number: Optional[float] = float(raw_number)
        else:
            number = cn_to_int(raw_number)
        if number is None:
            continue
        unit = match.group(2)
        value = int(round(number * (10000 if unit == "万" else 100000000)))
        out.append((match.group(0).strip(), value, match.start()))
    return out


def extract_times(text: str) -> List[Tuple[str, int]]:
    """抽出所有明确时刻，统一成 'HH:MM'。"""
    out: List[Tuple[str, int]] = []
    for match in _TIME_COLON_RE.finditer(text):
        hour = int(match.group(1))
        minute = int(match.group(2))
        if 0 <= hour <= 24 and 0 <= minute <= 59:
            out.append(("%02d:%02d" % (hour, minute), match.start()))

    for match in _TIME_POINT_RE.finditer(text):
        prefix = match.group(1) or ""
        minute_text = match.group(3)
        minute_mark = match.group(4)
        # 没有时段前缀、也没有「分」、也没有分钟数：多半是「一点小事」「一点点」，
        # 不是时刻。宁可漏抽，不要误报。
        if not prefix and not minute_mark and not minute_text:
            continue
        hour = cn_to_int(match.group(2))
        minute = cn_to_int(minute_text) if minute_text else 0
        if hour is None or minute is None:
            continue
        if not (0 <= hour <= 24 and 0 <= minute <= 59):
            continue
        if prefix in ("下午", "傍晚", "晚上", "夜里") and hour < 12:
            hour += 12
        elif prefix == "半夜" and hour >= 12:
            hour -= 12
        out.append(("%02d:%02d" % (hour % 24, minute), match.start()))
    return out


def _issue(subtype: str, severity: str, description: str,
           suggestion: str = "", location: str = "", entity: str = "") -> Dict[str, Any]:
    return {
        "type": "numeric_drift",
        "subtype": subtype,
        "severity": severity,
        "description": description,
        "location": location,
        "suggestion": suggestion,
        "related_entity": entity,
    }


def check_numeric_drift(
    text: str,
    facts: Optional[Dict[str, Any]],
    chapter_order: Optional[int] = None,
) -> List[Dict[str, Any]]:
    """对账：正文 vs 账本。facts 为 None 时返回空列表（未启用数字对账）。"""
    if not isinstance(facts, dict):
        return []

    text = text or ""
    issues: List[Dict[str, Any]] = []

    # ---- 0. 先收集已废弃的错值 ----
    # 同一个值既可能是「未来日期」又是「已废弃错值」。后者能告诉用户改成哪个值，
    # 信息量大得多，所以优先报 retired_value，未来日期分支跳过它。
    retired_items = [i for i in (facts.get("retired") or []) if isinstance(i, dict)]
    retired_keys = set()
    for item in retired_items:
        bad = str(item.get("value") or "").strip()
        if not bad:
            continue
        retired_keys.add(bad)
        pair = parse_date(bad)
        if pair:
            retired_keys.add("d:%d-%d" % pair)

    # ---- 1. 未来日期 ----
    reported_values = set()
    clock = facts.get("story_clock")
    clock_chapter = 0
    if isinstance(clock, dict):
        try:
            clock_chapter = int(clock.get("chapter") or 0)
        except (TypeError, ValueError):
            clock_chapter = 0

    # 本章在账本记录的那章之后 → 故事时间本来就该往前走，不做「未来日期」判定，
    # 只提醒账本该更新了。否则第 5 章写第 6 天会被自己上一章的账本判违规。
    clock_stale = bool(chapter_order) and clock_chapter > 0 and int(chapter_order) > clock_chapter
    if clock_stale:
        issues.append(_issue(
            "clock_stale", "low",
            "本章是第%s章，账本 story_clock 还停在第%s章（%s）" % (
                chapter_order, clock_chapter,
                (clock.get("date") if isinstance(clock, dict) else "") or "未填"),
            "把 story_clock 更新到本章的时间；否则「未来日期」判定会失效",
            entity="story_clock",
        ))

    clock_pair = parse_date(clock.get("date")) if isinstance(clock, dict) else None
    if clock_pair and not clock_stale:
        for raw, pair, position in extract_dates(text):
            if raw in retired_keys or ("d:%d-%d" % pair) in retired_keys:
                continue
            delta = (pair[0] - clock_pair[0]) * 31 + (pair[1] - clock_pair[1])
            if not (0 < delta <= 180):
                continue
            window = text[max(0, position - 30):position + 10]
            if any(marker in window for marker in _PAST_MARKERS):
                continue
            if any(marker in window for marker in _FUTURE_INTENT_MARKERS):
                continue
            issues.append(_issue(
                "future_date", "high",
                "正文日期「%s」晚于故事当前时间「%s」，这件事还没发生" % (
                    raw, clock.get("date")),
                "改成当前时间之前的日期，或把 story_clock 往后推；"
                "若是有意的未来计划，请在句子里点明「计划/预计」",
                location="附近: ...%s..." % window.strip(),
                entity=raw,
            ))
            reported_values.add(raw)

    # ---- 2. 已废弃的错值复活 ----
    for item in retired_items:
        bad = str(item.get("value") or "").strip()
        if not bad or bad not in text or bad in reported_values:
            continue
        issues.append(_issue(
            "retired_value", "medium",
            "正文出现已废弃的数值「%s」" % bad,
            "改用「%s」。原因：%s" % (
                item.get("replaced_by") or "账本里的正确值",
                item.get("reason") or "该值已确认有误"),
            entity=bad,
        ))

    # ---- 3. 未登记的金额 ----
    known = set()
    for item in (facts.get("money") or []):
        if isinstance(item, dict) and item.get("value") is not None:
            try:
                known.add(int(item["value"]))
            except (TypeError, ValueError):
                continue
    if known:
        seen = set()
        for raw, value, position in extract_money(text):
            if value in known or value in seen:
                continue
            seen.add(value)
            issues.append(_issue(
                "unregistered_money", "low",
                "金额「%s」不在事实账本里" % raw,
                "如果是本章新增的真实事实，补进 %s；如果写错了，对回账本里的值" % FACTS_FILE,
                location="附近: ...%s..." % text[max(0, position - 20):position + 20].strip(),
                entity=raw,
            ))
            if len(seen) >= 5:
                break

    # ---- 4. 时间不落地 ----
    if len(text) >= _TIME_ANCHOR_MIN_LENGTH and not extract_dates(text) and not extract_times(text):
        issues.append(_issue(
            "no_time_anchor", "low",
            "本章正文没有任何明确的日期或时刻，无法与故事时间对账",
            "至少给出一个时间锚点（几点、第几天、几月几日），读者和账本都需要它",
        ))

    return issues


def summarize_facts(facts: Optional[Dict[str, Any]], max_items: int = 12) -> List[str]:
    """把账本渲染成「照抄清单」，用于注入写作 prompt。

    与 ``check_numeric_drift`` 不同，这是给人/模型看的自然语言，措辞要硬——
    账本里已经确立的数字，写作时一个字都不该改。
    """
    if not isinstance(facts, dict):
        return []

    lines = ["【已确立的事实｜照抄，不许改】"]
    lines.append(
        "下面这些数字/物件/承诺已经写进前文。本章凡提到它们，一字不改照抄；"
        "本章新造的数字，交稿时补进 %s。" % FACTS_FILE
    )

    clock = facts.get("story_clock")
    if isinstance(clock, dict) and (clock.get("date") or clock.get("time")):
        tag = "（%s）" % clock.get("label") if clock.get("label") else ""
        when = " ".join(str(x) for x in (clock.get("date"), clock.get("time")) if x)
        line = "- 故事当前时间：%s%s" % (when, tag)
        if clock.get("date"):
            line += "。本章不能早于这个时间；要把时间往后推可以，但交稿时先把 story_clock 更新到本章"
        lines.append(line)

    def _fmt_money(item: Dict[str, Any]) -> str:
        value = item.get("value")
        shown = "{:,}".format(int(value)) if str(value).isdigit() else value
        return "%s（= %s）「%s」第%s章" % (
            item.get("display") or value, shown,
            item.get("label") or "未标注", item.get("chapter") or "?")

    sections = [
        ("dates", "日期", lambda i: "%s「%s」第%s章" % (
            i.get("value"), i.get("label") or "未标注", i.get("chapter") or "?")),
        ("money", "金额", _fmt_money),
        ("times", "时刻", lambda i: "%s「%s」第%s章" % (
            i.get("value"), i.get("label") or "未标注", i.get("chapter") or "?")),
        ("objects", "物件", lambda i: "%s%s〔%s〕第%s章" % (
            i.get("name"),
            (" × %s" % i.get("count")) if i.get("count") is not None else "",
            "、".join(str(h) for h in (i.get("holders") or [])) or (i.get("label") or "未标注"),
            i.get("chapter") or "?")),
    ]
    for key, title, render in sections:
        items = facts.get(key) or []
        if not isinstance(items, list):
            continue
        rows = []
        for item in items[:max_items]:
            if not isinstance(item, dict):
                continue
            try:
                rows.append(render(item))
            except Exception:
                continue
        if rows:
            lines.append("- %s：%s" % (title, "；".join(rows)))

    promises = facts.get("promises") or []
    if isinstance(promises, list):
        open_items = []
        for item in promises[:8]:
            if not isinstance(item, dict):
                continue
            if str(item.get("status") or "open") != "open":
                continue
            open_items.append("%s 承诺「%s」（第%s章，本章应有交代）" % (
                item.get("maker") or "某人", item.get("content") or "",
                item.get("chapter") or "?"))
        if open_items:
            lines.append("- 未兑现的承诺：%s" % "；".join(open_items))

    retired = facts.get("retired") or []
    if isinstance(retired, list):
        bad = [str(i.get("value")) for i in retired if isinstance(i, dict) and i.get("value")]
        if bad:
            lines.append("- 已经废掉的错值（一个都不许再出现）：%s" % "、".join(bad))

    # 只有开头的说明、没有任何实际条目时，别把空账本当事实讲给模型听
    if len(lines) <= 2:
        return []

    return lines
