"""
Shared JSON extraction utility.
Replaces fragile regex-based JSON parsing with json.JSONDecoder.raw_decode,
which uses a proper state machine to handle nesting, escaping, and multi-line strings.
"""

import json
import re
from typing import Any, Optional, Union


def loads_with_repair(text: Any, max_repairs: int = 800) -> Optional[Any]:
    """json.loads with iterative repair of unescaped inner double quotes.

    Some models emit ASCII quotes inside JSON string values without escaping
    them（如 "聚落"裂谷营"，…" 或对话 "回来了。"）。Each JSONDecodeError
    points at/near the offending quote; escape it and retry until the document
    parses or no progress can be made.
    """
    if not isinstance(text, str) or not text.strip():
        return None
    s = text.strip()
    for _ in range(max_repairs):
        try:
            return json.loads(s)
        except json.JSONDecodeError as e:
            pos = e.pos
            j = pos if pos < len(s) and s[pos] == '"' else s.rfind('"', 0, pos)
            if j <= 0:
                return None
            if s[j - 1] == "\\":
                return None  # 已转义仍报错：非引号问题，放弃
            s = s[:j] + '\\"' + s[j + 1:]
    return None


def extract_json(text: str) -> Optional[Union[dict, list]]:
    """
    Extract and parse a JSON object or array from text that may contain
    surrounding prose, markdown fences, etc.

    Tries in order:
    1. json.loads() on the full text (after stripping markdown fences)
    2. raw_decode scanning for {} or [] at each candidate position

    Returns the parsed JSON value, or None if no valid JSON is found.
    """
    if not text or not text.strip():
        return None

    text = text.strip()

    # Strip markdown code fences
    if text.startswith("```"):
        text = re.sub(r'^```(?:json)?\s*', '', text)
        text = re.sub(r'\s*```\s*$', '', text)
        text = text.strip()

    # 1. Direct parse
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass

    # 2. Repair unescaped inner quotes (common LLM failure mode)
    repaired = loads_with_repair(text)
    if isinstance(repaired, (dict, list)):
        return repaired

    # 3. Scan for JSON with raw_decode
    decoder = json.JSONDecoder()
    # Collect candidate start positions for { and [
    candidates = []
    for ch in ('{', '['):
        idx = 0
        while True:
            idx = text.find(ch, idx)
            if idx == -1:
                break
            candidates.append(idx)
            idx += 1

    # Sort and try each position
    for start in sorted(candidates):
        try:
            data, _ = decoder.raw_decode(text[start:])
            if isinstance(data, (dict, list)):
                return data
        except json.JSONDecodeError:
            continue

    return None


def extract_json_from_markdown(text: str) -> Optional[Union[dict, list]]:
    """
    Like extract_json but first tries to find JSON inside ```json ... ``` fences.
    """
    match = re.search(r'```json\s*([\s\S]*?)\s*```', text)
    if match:
        result = extract_json(match.group(1))
        if result is not None:
            return result
    match = re.search(r'```\s*([\s\S]*?)\s*```', text)
    if match:
        result = extract_json(match.group(1))
        if result is not None:
            return result
    return extract_json(text)
