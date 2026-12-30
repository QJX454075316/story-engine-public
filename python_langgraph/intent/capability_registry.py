"""Known execution capabilities without limiting the semantic intent space."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, Optional

from .intent_rules import INTENT_RULES as _INTENT_RULES


@dataclass(frozen=True)
class Capability:
    id: str
    domain: str
    handler: str
    description: str
    is_side_effect: bool = True


_DEFINITIONS = [
    ("create_work", "management", "create_work", "创建新小说作品", True),
    ("generate_roles", "novel", "generate_roles", "创建/生成新角色", True),
    ("modify_roles", "management", "modify_roles", "修改现有角色", True),
    ("generate_worldview", "novel", "generate_worldview", "生成世界观设定", True),
    ("update_canon", "management", "update_canon", "更新 Canon OS / 隐藏设定", True),
    ("generate_timeview", "novel", "generate_timeview", "生成时间观设定", True),
    ("generate_timeline", "novel", "generate_timeline", "生成时间线", True),
    ("generate_outline", "novel", "generate_outline", "生成故事大纲", True),
    ("split_outline", "management", "split_outline", "拆分大纲为章节", True),
    ("generate_plot", "novel", "generate_plot", "生成剧情设计", True),
    ("write_chapter", "novel", "write_chapter", "续写/写章节", True),
    ("delete_chapter", "management", "delete_chapter", "删除指定章节并保留可恢复备份", True),
    ("rewrite_text", "novel", "rewrite_text", "改写/润色文本", True),
    ("expand_content", "novel", "expand_content", "扩写/丰富内容", True),
    ("generate_dialogue", "novel", "generate_dialogue", "生成角色对话", True),
    ("generate_title", "novel", "generate_title", "生成标题/命名", True),
    ("analyze_chapter", "analysis", "analyze_chapter", "分析章节", False),
    ("summarize_chapter", "analysis", "summarize_chapter", "总结/概括章节", False),
    ("check_consistency", "analysis", "check_consistency", "检查设定一致性", False),
    ("chat", "chat", "chat", "闲聊对话", False),
    ("creative_edit", "novel", "smart_loop", "开放式创作修改", True),
]

CAPABILITIES: Dict[str, Capability] = {
    item[0]: Capability(
        id=item[0],
        domain=_INTENT_RULES[item[0]].domain if item[0] in _INTENT_RULES else item[1],
        handler=item[2], description=item[3], is_side_effect=item[4],
    )
    for item in _DEFINITIONS
}


def get_capability(intent: str) -> Optional[Capability]:
    return CAPABILITIES.get(str(intent or "").strip().lower())


def normalize_open_intent(raw_intent: str) -> str:
    value = str(raw_intent or "").strip().lower()
    if not value:
        return ""
    return value if value in CAPABILITIES else "creative_edit"
