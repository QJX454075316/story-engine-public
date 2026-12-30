"""Turn-local semantic state and deterministic reference resolution."""

from __future__ import annotations

from dataclasses import dataclass, field
import json
import re
from typing import Any, Dict, List


@dataclass
class ReferenceResolution:
    resolved_text: str
    references: List[Dict[str, Any]] = field(default_factory=list)
    unresolved: bool = False
    reason: str = ""


@dataclass
class ConversationState:
    goal_stack: List[Dict[str, Any]] = field(default_factory=list)
    recent_artifacts: Dict[str, List[Dict[str, Any]]] = field(default_factory=dict)

    @classmethod
    def from_context(cls, context: Dict[str, Any]) -> "ConversationState":
        context = context if isinstance(context, dict) else {}
        payload = context.get("conversation_state")
        payload = payload if isinstance(payload, dict) else {}
        goals = [
            dict(item) for item in (payload.get("goal_stack") or [])
            if isinstance(item, dict)
        ]
        active = context.get("active_goal")
        if isinstance(active, dict) and active:
            goals.append(dict(active))
        elif isinstance(active, str) and active.strip():
            goals.append({"raw_text": active.strip()})

        artifacts = {
            str(key): [dict(item) for item in value if isinstance(item, dict)]
            for key, value in (payload.get("recent_artifacts") or {}).items()
            if isinstance(value, list)
        }
        characters = _characters_from_context(context)
        if characters:
            artifacts["characters"] = characters
        return cls(goal_stack=goals[-8:], recent_artifacts=artifacts)

    def resolve(self, text: str) -> ReferenceResolution:
        raw = str(text or "").strip()
        ordinal = re.search(r"第([一二三四五六七八九十\d]+)个角色", raw)
        if ordinal:
            index = _ordinal_value(ordinal.group(1)) - 1
            characters = self.recent_artifacts.get("characters", [])
            if 0 <= index < len(characters):
                character = characters[index]
                name = str(character.get("name") or character.get("id") or "").strip()
                reference = {
                    "kind": "character",
                    "ordinal": index + 1,
                    "name": name,
                    "id": str(character.get("id") or name),
                }
                return ReferenceResolution(
                    resolved_text=f"{raw}\n[已解析指代：第{index + 1}个角色={name}]",
                    references=[reference],
                )
            return ReferenceResolution(
                resolved_text=raw,
                unresolved=True,
                reason=f"无法定位{ordinal.group(0)}",
            )

        if _has_goal_reference(raw):
            if not self.goal_stack:
                return ReferenceResolution(
                    resolved_text=raw,
                    unresolved=True,
                    reason="模糊指令缺少可解析的活动目标",
                )
            goal = dict(self.goal_stack[-1])
            label = _goal_label(goal)
            reference = {"kind": "goal", "raw_text": label, "value": goal}
            return ReferenceResolution(
                resolved_text=f"{raw}\n[已解析上一个目标：{label}]",
                references=[reference],
            )

        return ReferenceResolution(resolved_text=raw)


def _characters_from_context(context: Dict[str, Any]) -> List[Dict[str, Any]]:
    value = context.get("roles") or context.get("characters")
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except (TypeError, json.JSONDecodeError):
            return []
    if isinstance(value, dict):
        for key in ("items", "characters", "roles", "main_characters"):
            if isinstance(value.get(key), list):
                value = value[key]
                break
        else:
            value = list(value.values()) if value else []
    if not isinstance(value, list):
        return []
    result: List[Dict[str, Any]] = []
    for item in value:
        if isinstance(item, str) and item.strip():
            result.append({"id": item.strip(), "name": item.strip()})
        elif isinstance(item, dict):
            name = str(
                item.get("name") or item.get("角色名") or item.get("character_name") or ""
            ).strip()
            if name:
                result.append({"id": str(item.get("id") or name), "name": name})
    return result


def _ordinal_value(value: str) -> int:
    if str(value).isdigit():
        return int(value)
    digits = {"一": 1, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9}
    if value == "十":
        return 10
    if "十" in value:
        left, _, right = value.partition("十")
        return (digits.get(left, 1) * 10) + digits.get(right, 0)
    return digits.get(value, 0)


def _has_goal_reference(text: str) -> bool:
    compact = re.sub(r"\s+", "", str(text or ""))
    return bool(re.search(r"上次那个|上一个|之前那个|刚才那个|按这个|照这个|(^|把|给|对)它", compact))


def _goal_label(goal: Dict[str, Any]) -> str:
    return str(
        goal.get("raw_text")
        or goal.get("summary")
        or goal.get("primary_goal")
        or goal.get("primary_intent")
        or "上一个目标"
    ).strip()

