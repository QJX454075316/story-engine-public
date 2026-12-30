"""Chapter number parsing helpers shared by CLI, Agent OS, and pipelines."""

from __future__ import annotations

import re
from typing import Any, Dict, List


_CN_DIGITS = {
    "零": 0,
    "〇": 0,
    "一": 1,
    "二": 2,
    "两": 2,
    "三": 3,
    "四": 4,
    "五": 5,
    "六": 6,
    "七": 7,
    "八": 8,
    "九": 9,
}
_CN_UNITS = {"十": 10, "百": 100, "千": 1000}


def parse_chapter_number(value: Any) -> int:
    """Parse Arabic or simple Chinese chapter numbers from mixed text."""
    if value is None or isinstance(value, bool):
        return 0
    if isinstance(value, (int, float)):
        number = int(value)
        return number if number > 0 else 0

    text = str(value).strip()
    if not text:
        return 0
    if text.isdigit():
        return int(text)

    explicit = re.search(r"第\s*([一二两三四五六七八九十百千零〇\d]+)\s*章", text)
    if explicit:
        return _parse_number_token(explicit.group(1))

    match = re.search(r"\d+", text)
    if match:
        return int(match.group(0))

    cn_match = re.search(r"[一二两三四五六七八九十百千零〇]+", text)
    if cn_match:
        return _parse_chinese_number(cn_match.group(0))
    return 0


def parse_explicit_chapter_number(value: Any) -> int:
    """Parse only explicit chapter labels such as 第五章 or chapter_005."""
    if value is None or isinstance(value, bool):
        return 0
    if isinstance(value, (int, float)):
        number = int(value)
        return number if number > 0 else 0

    text = str(value).strip()
    if not text:
        return 0
    explicit = re.search(r"第\s*([一二两三四五六七八九十百千零〇\d]+)\s*章", text)
    if explicit:
        return _parse_number_token(explicit.group(1))
    chapter_label = re.search(r"\bchapter[\s_-]*0*(\d+)\b", text, re.IGNORECASE)
    if chapter_label:
        return int(chapter_label.group(1))
    return 0


def next_chapter_id_from_chapters(chapters: List[Dict[str, Any]]) -> int:
    """Return the smallest missing positive chapter order."""
    orders = sorted({
        order for idx, chapter in enumerate(chapters or [])
        if (order := chapter_order_from_data(chapter, idx + 1)) > 0
    })
    expected = 1
    for order in orders:
        if order > expected:
            return expected
        if order == expected:
            expected += 1
    return expected


def chapter_order_from_data(chapter: Dict[str, Any], fallback: int = 0) -> int:
    if not isinstance(chapter, dict):
        return fallback
    for key in ("order", "chapter_order", "chapterIndex", "chapter_id"):
        parsed = parse_chapter_number(chapter.get(key))
        if parsed > 0:
            return parsed
    for key in ("title", "id"):
        parsed = parse_chapter_number(chapter.get(key))
        if parsed > 0:
            return parsed
    return fallback


def _parse_number_token(token: str) -> int:
    token = str(token or "").strip()
    if not token:
        return 0
    if token.isdigit():
        return int(token)
    return _parse_chinese_number(token)


def _parse_chinese_number(text: str) -> int:
    total = 0
    current = 0
    for char in str(text or ""):
        if char in _CN_DIGITS:
            current = _CN_DIGITS[char]
        elif char in _CN_UNITS:
            unit = _CN_UNITS[char]
            total += (current or 1) * unit
            current = 0
    total += current
    return total
