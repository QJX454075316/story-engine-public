"""Combined planning bundle for premium chapter generation."""

import json
from dataclasses import dataclass, field
from typing import Any, Dict, List

from .scene_planner import BeatRecord, ScenePlan


@dataclass
class PlanningBundleResult:
    scenes: List[ScenePlan] = field(default_factory=list)
    directed_prompt: str = ""
    dialogue_prompt: str = ""
    drama_guidance: str = ""
    raw: Dict[str, Any] = field(default_factory=dict)

    def to_artifact(self) -> Dict[str, Any]:
        return {
            "scene_count": len(self.scenes),
            "scenes": [_scene_to_dict(s) for s in self.scenes],
            "directed_prompt": self.directed_prompt,
            "dialogue_prompt": self.dialogue_prompt,
            "drama_guidance": self.drama_guidance,
            "directed_prompt_chars": len(self.directed_prompt or ""),
            "dialogue_prompt_chars": len(self.dialogue_prompt or ""),
            "drama_guidance_chars": len(self.drama_guidance or ""),
            "raw_keys": list((self.raw or {}).keys()),
        }

    @classmethod
    def from_artifact(cls, payload: Dict[str, Any]) -> "PlanningBundleResult":
        bundle = cls()
        bundle.scenes = PlanningBundle()._to_result({"scenes": payload.get("scenes", [])}).scenes
        bundle.directed_prompt = payload.get("directed_prompt", "")
        bundle.dialogue_prompt = payload.get("dialogue_prompt", "")
        bundle.drama_guidance = payload.get("drama_guidance", "")
        bundle.raw = payload
        return bundle


class PlanningBundle:
    """Plan scenes, beats, dialogue goals, and drama guidance in one LLM call."""

    def __init__(self, llm_fn=None, async_llm_fn=None):
        self.llm_fn = llm_fn
        self.async_llm_fn = async_llm_fn

    def plan(
        self,
        chapter_id: int,
        chapter_outline: str,
        timeline_hint: str = "",
        character_names: List[str] = None,
        character_states: Dict[str, Any] = None,
        relationships: Dict[str, Any] = None,
        target_char_min: int = 600,
        target_char_max: int = 1200,
    ) -> PlanningBundleResult:
        if not self.llm_fn:
            return PlanningBundleResult()
        system, user = self._build_messages(
            chapter_id=chapter_id,
            chapter_outline=chapter_outline,
            timeline_hint=timeline_hint,
            character_names=character_names or [],
            character_states=character_states or {},
            relationships=relationships or {},
            target_char_min=target_char_min,
            target_char_max=target_char_max,
        )
        response = self.llm_fn(system, user)
        data = self._parse_json(response)
        return self._to_result(data)

    async def aplan(
        self,
        chapter_id: int,
        chapter_outline: str,
        timeline_hint: str = "",
        character_names: List[str] = None,
        character_states: Dict[str, Any] = None,
        relationships: Dict[str, Any] = None,
        target_char_min: int = 600,
        target_char_max: int = 1200,
    ) -> PlanningBundleResult:
        if not self.async_llm_fn and not self.llm_fn:
            return PlanningBundleResult()
        system, user = self._build_messages(
            chapter_id=chapter_id,
            chapter_outline=chapter_outline,
            timeline_hint=timeline_hint,
            character_names=character_names or [],
            character_states=character_states or {},
            relationships=relationships or {},
            target_char_min=target_char_min,
            target_char_max=target_char_max,
        )
        if self.async_llm_fn:
            response = await self.async_llm_fn(system, user)
        else:
            response = self.llm_fn(system, user)
        data = self._parse_json(response)
        return self._to_result(data)

    def _build_messages(
        self,
        chapter_id: int,
        chapter_outline: str,
        timeline_hint: str,
        character_names: List[str],
        character_states: Dict[str, Any],
        relationships: Dict[str, Any],
        target_char_min: int,
        target_char_max: int,
    ) -> tuple[str, str]:
        system = (
            "你是小说章节总规划师。一次性完成本章场景、导演节拍、对话目标和戏剧指令。"
            "严格返回JSON对象，不要解释。"
        )
        user = self._build_prompt(
            chapter_id, chapter_outline, timeline_hint,
            character_names, character_states, relationships,
            target_char_min, target_char_max,
        )
        return system, user

    def _build_prompt(
        self,
        chapter_id: int,
        chapter_outline: str,
        timeline_hint: str,
        character_names: List[str],
        character_states: Dict[str, Any],
        relationships: Dict[str, Any],
        target_char_min: int,
        target_char_max: int,
    ) -> str:
        min_scenes, max_scenes = _scene_count_range(target_char_min, target_char_max)
        target_mid = max(1, (target_char_min + target_char_max) // 2)
        per_scene = max(500, target_mid // max(1, min_scenes))
        return f"""第{chapter_id}章规划。

【正文长度目标】
{target_char_min}-{target_char_max} 个中文字符。请规划 {min_scenes}-{max_scenes} 个场景，总 word_count_target 应覆盖正文下限，建议每场约 {per_scene} 字。长章必须拆出足够场景，不要只给2-3个大场景。

【章节大纲】
{chapter_outline}

【时间线】
{timeline_hint[:1000]}

【角色】
{", ".join(character_names)}

【角色状态摘要】
{json.dumps(_jsonable(character_states), ensure_ascii=False)[:1500]}

【关系摘要】
{json.dumps(_jsonable(relationships), ensure_ascii=False)[:1500]}

返回JSON对象：
{{
  "scenes": [
    {{
      "title": "场景标题",
      "objective": "叙事目标",
      "conflict": "具体冲突",
      "reveal": "揭示信息",
      "emotional_change": "情绪变化",
      "relationship_change": "关系变化",
      "characters": ["角色名"],
      "location": "地点",
      "word_count_target": {per_scene},
      "reader_goal": "读者体验目标",
      "emotion_goal": "场景情感目标",
      "drama_type": "reveal/reversal/escalation/delay/misdirection",
      "beats": [
        {{
          "beat_type": "pressure/reveal/deflection/relationship_shift/climax",
          "description": "节拍内容",
          "target_character": "影响角色",
          "intensity": 7.0
        }}
      ],
      "tension_start": 40,
      "tension_end": 70
    }}
  ],
  "directed_prompt": "给 WriterAgent 的节拍级写作指令",
  "dialogue_prompt": "对话目标、潜台词和权力关系指令",
  "drama_guidance": "每个场景的戏剧执行要点"
}}

要求：{min_scenes}-{max_scenes}个场景；各场景 word_count_target 之和不得低于 {target_char_min}；节拍必须具体；directed_prompt/dialogue_prompt/drama_guidance 可以直接拼入写作上下文。"""

    def _parse_json(self, text: str) -> Dict[str, Any]:
        from ..core.json_utils import extract_json
        data = extract_json(text or "")
        return data if isinstance(data, dict) else {}

    def _to_result(self, data: Dict[str, Any]) -> PlanningBundleResult:
        scenes = []
        for i, item in enumerate(data.get("scenes", []) or []):
            if not isinstance(item, dict):
                continue
            beats = []
            for beat in item.get("beats", []) or []:
                if isinstance(beat, dict):
                    beats.append(BeatRecord(
                        beat_type=beat.get("beat_type", ""),
                        description=beat.get("description", ""),
                        target_character=beat.get("target_character", ""),
                        intensity=float(beat.get("intensity", 5.0) or 5.0),
                    ))
            scenes.append(ScenePlan(
                title=item.get("title", ""),
                objective=item.get("objective", ""),
                conflict=item.get("conflict", ""),
                reveal=item.get("reveal", ""),
                emotional_change=item.get("emotional_change", ""),
                relationship_change=item.get("relationship_change", ""),
                characters=item.get("characters", []) or [],
                location=item.get("location", ""),
                word_count_target=int(item.get("word_count_target", 800) or 800),
                scene_order=int(item.get("scene_order", i + 1) or i + 1),
                reader_goal=item.get("reader_goal", ""),
                emotion_goal=item.get("emotion_goal", ""),
                drama_type=item.get("drama_type", ""),
                beats=beats,
                tension_start=float(item.get("tension_start", 50) or 50),
                tension_end=float(item.get("tension_end", 60) or 60),
                required_roles=item.get("required_roles", []) or [],
            ))
        return PlanningBundleResult(
            scenes=scenes,
            directed_prompt=data.get("directed_prompt", ""),
            dialogue_prompt=data.get("dialogue_prompt", ""),
            drama_guidance=data.get("drama_guidance", ""),
            raw=data,
        )


def _scene_to_dict(scene: ScenePlan) -> Dict[str, Any]:
    return {
        "title": scene.title,
        "objective": scene.objective,
        "conflict": scene.conflict,
        "reveal": scene.reveal,
        "emotional_change": scene.emotional_change,
        "relationship_change": scene.relationship_change,
        "characters": scene.characters,
        "location": scene.location,
        "word_count_target": scene.word_count_target,
        "scene_order": scene.scene_order,
        "reader_goal": scene.reader_goal,
        "emotion_goal": scene.emotion_goal,
        "drama_type": scene.drama_type,
        "beats": [b.__dict__ for b in scene.beats],
        "tension_start": scene.tension_start,
        "tension_end": scene.tension_end,
        "required_roles": scene.required_roles,
    }


def _jsonable(value: Any) -> Any:
    if hasattr(value, "to_dict") and callable(value.to_dict):
        return value.to_dict()
    if isinstance(value, dict):
        return {str(k): _jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonable(v) for v in value]
    if hasattr(value, "__dict__"):
        return _jsonable(vars(value))
    return value


def _scene_count_range(target_char_min: int, target_char_max: int) -> tuple[int, int]:
    target = target_char_min or target_char_max or 0
    if target >= 5000:
        return 5, 7
    if target >= 3000:
        return 4, 6
    if target >= 2500:
        return 4, 5
    if target >= 1500:
        return 3, 4
    return 2, 3
