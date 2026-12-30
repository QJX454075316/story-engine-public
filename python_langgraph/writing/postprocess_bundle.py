"""Combined post-processing bundle for chapter outputs."""

import asyncio
import json
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable, Dict, List, Optional


@dataclass
class PostprocessBundleResult:
    events: List[Dict[str, Any]] = field(default_factory=list)
    facts: List[Dict[str, Any]] = field(default_factory=list)
    critic: Dict[str, Any] = field(default_factory=dict)
    raw: Dict[str, Any] = field(default_factory=dict)

    def to_artifact(self) -> Dict[str, Any]:
        return {
            "event_count": len(self.events),
            "fact_count": len(self.facts),
            "critic": self.critic,
            "events": self.events,
            "facts": self.facts,
        }


class PostprocessBundle:
    """Extract events, facts, and critic scores in one LLM call."""

    def __init__(
        self,
        llm_fn: Optional[Callable[[str, str], str]] = None,
        async_llm_fn: Optional[Callable[[str, str], Awaitable[str]]] = None,
    ):
        self.llm_fn = llm_fn
        self.async_llm_fn = async_llm_fn

    def run(
        self,
        chapter_text: str,
        chapter_id: int,
        character_names: List[str],
        scenes: List[dict] = None,
        behavior_constraints: str = "",
        critic_dimensions: Optional[Dict[str, Dict[str, Any]]] = None,
    ) -> PostprocessBundleResult:
        if not self.llm_fn or not chapter_text:
            return PostprocessBundleResult()

        system, user = self._build_prompt(
            chapter_text=chapter_text,
            chapter_id=chapter_id,
            character_names=character_names,
            scenes=scenes,
            behavior_constraints=behavior_constraints,
            critic_dimensions=critic_dimensions,
        )
        response = self.llm_fn(system, user)
        return self._result_from_response(response)

    async def arun(
        self,
        chapter_text: str,
        chapter_id: int,
        character_names: List[str],
        scenes: List[dict] = None,
        behavior_constraints: str = "",
        critic_dimensions: Optional[Dict[str, Dict[str, Any]]] = None,
    ) -> PostprocessBundleResult:
        if not chapter_text:
            return PostprocessBundleResult()
        if not self.async_llm_fn:
            if self.llm_fn:
                return await asyncio.to_thread(
                    self.run,
                    chapter_text=chapter_text,
                    chapter_id=chapter_id,
                    character_names=character_names,
                    scenes=scenes,
                    behavior_constraints=behavior_constraints,
                    critic_dimensions=critic_dimensions,
                )
            return PostprocessBundleResult()

        system, user = self._build_prompt(
            chapter_text=chapter_text,
            chapter_id=chapter_id,
            character_names=character_names,
            scenes=scenes,
            behavior_constraints=behavior_constraints,
            critic_dimensions=critic_dimensions,
        )
        response = await self.async_llm_fn(system, user)
        return self._result_from_response(response)

    def _build_prompt(
        self,
        *,
        chapter_text: str,
        chapter_id: int,
        character_names: List[str],
        scenes: List[dict] = None,
        behavior_constraints: str = "",
        critic_dimensions: Optional[Dict[str, Dict[str, Any]]] = None,
    ) -> tuple[str, str]:
        system = "你是小说章节后处理器。一次性抽取角色事件、故事事实和质量评分。严格返回JSON对象。"
        critic_schema = """  "critic": {{
    "overall_score": 80,
    "consistency": 80,
    "character_fidelity": 80,
    "scene_completeness": 80,
    "pacing": 80,
    "emotion": 80,
    "issues": [],
    "passed": true
  }}"""
        dimension_lines = self._format_dimensions(critic_dimensions)
        if dimension_lines:
            critic_schema = """  "critic": {{
    "overall_score": 80,
    "consistency": 80,
    "character_fidelity": 80,
    "scene_completeness": 80,
    "pacing": 80,
    "emotion": 80,
    "extra_scores": {{"<题材维度名>": 0-100}},
    "issues": [],
    "passed": true
  }}"""
            dimension_lines = (
                "\n\n评审时还必须按以下题材专属性质打分（extra_scores 的键为维度名）：\n"
                + dimension_lines
            )
        user = f"""章节编号：{chapter_id}
角色列表：{", ".join(character_names or [])}

【场景计划】
{json.dumps(scenes or [], ensure_ascii=False)[:2000]}

【行为约束】
{behavior_constraints[:1200]}

【章节文本】
{chapter_text[:6000]}
{dimension_lines}
返回JSON对象：
{{
  "events": [
    {{
      "event_type": "emotional_shift/relationship_change/goal_update/trauma_event/growth_milestone/power_change/physical_change",
      "character_name": "角色名",
      "description": "事件描述",
      "emotion_deltas": {{}},
      "relationship_changes": [],
      "goal_updates": []
    }}
  ],
  "facts": [
    {{
      "fact_type": "CHARACTER_FACT/LOCATION_FACT/OBJECT_FACT/EVENT_FACT/MYSTERY_FACT/SECRET_FACT",
      "content": "客观事实",
      "confidence": 0.9,
      "importance": 7,
      "visibility": "all/restricted/secret"
    }}
  ],
{critic_schema}
}}"""
        return system, user

    @staticmethod
    def _format_dimensions(critic_dimensions: Optional[Dict[str, Dict[str, Any]]]) -> str:
        """Render genre critic dimensions as prompt lines (best-effort)."""
        try:
            from ..critic_agent import CriticAgent
            return CriticAgent._format_extra_dimensions(critic_dimensions)
        except Exception:
            return ""

    def _result_from_response(self, response: str) -> PostprocessBundleResult:
        data = self._parse_json(response)
        return PostprocessBundleResult(
            events=data.get("events", []) if isinstance(data.get("events"), list) else [],
            facts=data.get("facts", []) if isinstance(data.get("facts"), list) else [],
            critic=data.get("critic", {}) if isinstance(data.get("critic"), dict) else {},
            raw=data,
        )

    def _parse_json(self, text: str) -> Dict[str, Any]:
        from ..core.json_utils import extract_json
        data = extract_json(text or "")
        return data if isinstance(data, dict) else {}
