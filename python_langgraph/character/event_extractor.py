"""
Event Extractor — extracts character-state-changing events from generated chapter text.

Called after WriterAgent returns chapter content. Uses LLM with temperature=0.1
to produce structured CharacterEvent lists.
"""

import asyncio
import json
from typing import Awaitable, Callable, Dict, List, Optional, Any
from dataclasses import dataclass, field
from enum import Enum
from datetime import datetime
from ..core.logger import get_logger as _get_logger
_logger = _get_logger("character.event_extractor")



class EventType(Enum):
    APPEARANCE_CHANGE = "appearance_change"
    EMOTIONAL_SHIFT = "emotional_shift"
    RELATIONSHIP_CHANGE = "relationship_change"
    GOAL_UPDATE = "goal_update"
    TRAUMA_EVENT = "trauma_event"
    GROWTH_MILESTONE = "growth_milestone"
    POWER_CHANGE = "power_change"
    PHYSICAL_CHANGE = "physical_change"


@dataclass
class CharacterEvent:
    """A state-changing event extracted from chapter text."""
    event_type: EventType
    character_id: str
    character_name: str = ""
    description: str = ""
    chapter_id: int = 0
    emotion_deltas: Dict[str, float] = field(default_factory=dict)
    location_change: str = ""
    injury: str = ""
    relationship_changes: List[Dict[str, Any]] = field(default_factory=list)
    goal_updates: List[Dict[str, Any]] = field(default_factory=list)
    trauma_intensity: float = 0.0
    growth_description: str = ""
    power_delta: float = 0.0
    timestamp: str = ""

    def to_dict(self) -> dict:
        return {"event_type": self.event_type.value, "character_id": self.character_id, "character_name": self.character_name, "description": self.description, "chapter_id": self.chapter_id, "emotion_deltas": self.emotion_deltas, "location_change": self.location_change, "injury": self.injury, "relationship_changes": self.relationship_changes, "goal_updates": self.goal_updates, "trauma_intensity": self.trauma_intensity, "growth_description": self.growth_description, "power_delta": self.power_delta, "timestamp": self.timestamp or datetime.now().isoformat()}

    @classmethod
    def from_dict(cls, d: dict) -> "CharacterEvent":
        et = d.get("event_type", "")
        if isinstance(et, str):
            try:
                et = EventType(et)
            except ValueError:
                et = EventType.GROWTH_MILESTONE
        return cls(event_type=et, character_id=d.get("character_id", ""), character_name=d.get("character_name", ""), description=d.get("description", ""), chapter_id=d.get("chapter_id", 0), emotion_deltas=d.get("emotion_deltas", {}), location_change=d.get("location_change", ""), injury=d.get("injury", ""), relationship_changes=d.get("relationship_changes", []), goal_updates=d.get("goal_updates", []), trauma_intensity=d.get("trauma_intensity", 0.0), growth_description=d.get("growth_description", ""), power_delta=d.get("power_delta", 0.0), timestamp=d.get("timestamp", ""))


class EventExtractor:
    """Extracts CharacterEvent list from chapter text using LLM."""

    EXTRACT_PROMPT = """你是小说文本分析器。从下列章节内容中，提取每个角色的【状态变更事件】。

角色列表: {character_names}
章节内容:
{chapter_text}

请提取以下类型的事件（每种类型可有多个）：
- emotional_shift: 情绪转变（emotion_deltas 如 {{"愤怒": 3, "希望": -2}}）
- physical_change: 身体变化（location_change 位置改变, injury 受伤）
- relationship_change: 关系变化（relationship_changes 列表，每项含 target_name, dimension, delta, reason）
- goal_update: 目标更新（goal_updates 列表，每项含 title, progress 0-1, status）
- trauma_event: 创伤事件（trauma_intensity 0-10）
- growth_milestone: 成长里程碑（growth_description）
- power_change: 能力变化（power_delta 正负值）

只返回有实际变化的事件。无变化则返回空列表。

严格返回JSON格式:
[{{"event_type": "emotional_shift", "character_name": "角色名", "description": "发生了什么", "emotion_deltas": {{"愤怒": 2}}}}]"""

    def __init__(
        self,
        llm_fn: Optional[Callable[[str], str]] = None,
        async_llm_fn: Optional[Callable[[str], Awaitable[str]]] = None,
    ):
        self._llm_fn = llm_fn
        self._async_llm_fn = async_llm_fn

    def extract_chapter_events(self, chapter_text: str, character_names: List[str], chapter_id: int = 0, model_config: Optional[Dict[str, Any]] = None) -> List[CharacterEvent]:
        if not chapter_text or not character_names:
            return []
        if not self._llm_fn:
            return self._fallback_extraction(chapter_text, character_names, chapter_id)
        prompt = self.EXTRACT_PROMPT.format(character_names=", ".join(character_names), chapter_text=chapter_text[:6000])
        try:
            response = self._llm_fn(prompt)
            data = self._parse_json(response)
            events = []
            for item in data:
                try:
                    et_str = item.get("event_type", "")
                    try:
                        et = EventType(et_str)
                    except ValueError:
                        continue
                    events.append(CharacterEvent(event_type=et, character_id=item.get("character_name", ""), character_name=item.get("character_name", ""), description=item.get("description", ""), chapter_id=chapter_id, emotion_deltas=item.get("emotion_deltas", {}), location_change=item.get("location_change", ""), injury=item.get("injury", ""), relationship_changes=item.get("relationship_changes", []), goal_updates=item.get("goal_updates", []), trauma_intensity=float(item.get("trauma_intensity", 0)), growth_description=item.get("growth_description", ""), power_delta=float(item.get("power_delta", 0)), timestamp=datetime.now().isoformat()))
                except Exception:
                    continue
            return events
        except Exception as e:
            _logger.error(f"LLM extraction failed: {e}")
            return self._fallback_extraction(chapter_text, character_names, chapter_id)

    async def extract_chapter_events_async(self, chapter_text: str, character_names: List[str], chapter_id: int = 0, model_config: Optional[Dict[str, Any]] = None) -> List[CharacterEvent]:
        if not chapter_text or not character_names:
            return []
        if not self._async_llm_fn:
            return await asyncio.to_thread(
                self.extract_chapter_events,
                chapter_text,
                character_names,
                chapter_id,
                model_config,
            )
        prompt = self.EXTRACT_PROMPT.format(character_names=", ".join(character_names), chapter_text=chapter_text[:6000])
        try:
            response = await self._async_llm_fn(prompt)
            data = self._parse_json(response)
            events = []
            for item in data:
                try:
                    et_str = item.get("event_type", "")
                    try:
                        et = EventType(et_str)
                    except ValueError:
                        continue
                    events.append(CharacterEvent(event_type=et, character_id=item.get("character_name", ""), character_name=item.get("character_name", ""), description=item.get("description", ""), chapter_id=chapter_id, emotion_deltas=item.get("emotion_deltas", {}), location_change=item.get("location_change", ""), injury=item.get("injury", ""), relationship_changes=item.get("relationship_changes", []), goal_updates=item.get("goal_updates", []), trauma_intensity=float(item.get("trauma_intensity", 0)), growth_description=item.get("growth_description", ""), power_delta=float(item.get("power_delta", 0)), timestamp=datetime.now().isoformat()))
                except Exception:
                    continue
            return events
        except Exception as e:
            _logger.error(f"Async LLM extraction failed: {e}")
            return self._fallback_extraction(chapter_text, character_names, chapter_id)

    def _fallback_extraction(self, text: str, character_names: List[str], chapter_id: int) -> List[CharacterEvent]:
        events = []
        for name in character_names:
            if name not in text:
                continue
            emotional = []
            for kw, emo in [("愤怒", "愤怒"), ("暴怒", "愤怒"), ("悲伤", "悲伤"), ("流泪", "悲伤"), ("恐惧", "恐惧"), ("害怕", "恐惧"), ("喜悦", "喜悦"), ("大笑", "喜悦"), ("震惊", "震惊"), ("绝望", "绝望")]:
                if kw in text:
                    emotional.append(emo)
            if emotional:
                events.append(CharacterEvent(event_type=EventType.EMOTIONAL_SHIFT, character_id=name, character_name=name, description=f"{name}经历了{emotional[0]}情绪", emotion_deltas={emotional[0]: 2.0}, chapter_id=chapter_id, timestamp=datetime.now().isoformat()))
            break
        return events

    def _parse_json(self, text: str) -> list:
        from ..core.json_utils import extract_json
        try:
            result = extract_json(text)
            if isinstance(result, list):
                return result
            if isinstance(result, dict) and "events" in result:
                return result["events"]
            return []
        except Exception:
            return []
