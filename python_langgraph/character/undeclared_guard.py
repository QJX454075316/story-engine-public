"""写作后未申报角色名兜底检测（spec §3 一致性兜底）。

writer 违规起名却不走 new_minor_characters 申报时，此前系统静默放行。
本模块从写作结构化输出（characters_involved）与事件抽取结果
（CharacterEvent.character_name，dataclass 或 dict 形态均可）收集
候选名，对照 characters.json 全部已知名（major+minor）检出未申报
名字。只产出告警（pipeline issue），不自动收编——spec 明确保持
申报制纯度，不做文本抽取收编。
"""

import json
from pathlib import Path
from typing import Any, List

from ..core.logger import get_logger

_logger = get_logger("character.undeclared_guard")


def collect_candidate_names(chapter_output: Any, events: List[Any]) -> List[str]:
    """收集本章结构化输出中出现的角色名候选（保序去重、去空白）。"""
    seen = set()
    names: List[str] = []

    def _add(raw: Any) -> None:
        name = str(raw or "").strip()
        if name and name not in seen:
            seen.add(name)
            names.append(name)

    for raw in getattr(chapter_output, "characters_involved", None) or []:
        _add(raw)
    for ev in events or []:
        if isinstance(ev, dict):
            _add(ev.get("character_name"))
        else:
            _add(getattr(ev, "character_name", ""))
    return names


def load_known_names(work_path: str) -> set:
    """characters.json 全部已知名（major+minor）。文件缺失/损坏返回空集。"""
    chars_path = Path(work_path) / "characters.json"
    if not chars_path.exists():
        return set()
    try:
        loaded = json.loads(chars_path.read_text(encoding="utf-8"))
    except Exception as e:
        _logger.error(f"undeclared_guard: characters.json 解析失败，跳过检测: {e}")
        return set()
    if not isinstance(loaded, dict):
        return set()
    return {
        str(info.get("name")).strip()
        for info in loaded.values()
        if isinstance(info, dict) and info.get("name")
    }


def detect_undeclared_names(work_path: str, chapter_output: Any, events: List[Any]) -> List[str]:
    """返回候选名中 ∉ 已知名单的未申报名字（保序）。

    名单为空（无 characters.json 或不可解析）时返回空——无法判定时
    宁可漏报也不误报。
    """
    known = load_known_names(work_path)
    if not known:
        return []
    return [
        name for name in collect_candidate_names(chapter_output, events)
        if not _matches_known(name, known)
    ]


# 称呼变体（「林澈哥哥」「青梧」）与登记名互为子串即视为已知；较短一方
# 至少 2 字，避免单字姓氏把任意同姓新名字放行。
_MIN_ALIAS_LEN = 2


def _matches_known(name: str, known: set) -> bool:
    if name in known:
        return True
    for k in known:
        shorter = min(len(name), len(k))
        if shorter >= _MIN_ALIAS_LEN and (name in k or k in name):
            return True
    return False
