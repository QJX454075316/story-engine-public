"""
Scene Director — P1 of Story Engine v6.
Breaks each Scene into 2-4 DirectorBeats so the Writer no longer decides pacing.
Writer receives precise beat-level instruction: tension target, emotion target,
suggested word count, dialogue hints, character focus.
"""

import asyncio
from typing import Dict, List, Optional, Any
from dataclasses import dataclass, field


@dataclass
class DirectorBeat:
    order: int
    beat_type: str            # pressure / reveal / deflection / climax / transition
    description: str
    target_tension: float     # 0-100
    target_emotion: str       # 紧张 / 好奇 / 感动 / 震撼 / 释然 / 悲伤 / 期待
    suggested_words: int
    character_focus: str = ""
    dialogue_hint: str = ""


@dataclass
class DirectedScene:
    scene_index: int
    scene_objective: str
    beats: List[DirectorBeat]
    total_suggested_words: int = 0

    def __post_init__(self):
        if self.total_suggested_words == 0:
            self.total_suggested_words = sum(b.suggested_words for b in self.beats)


class SceneDirector:
    """
    Converts ScenePlan into DirectorBeat sequences.
    Writer Agent receives the output and focuses solely on prose execution.

    Beat types:
    - pressure: apply pressure to raise tension
    - reveal: reveal information that advances the plot
    - deflection: subvert expectations, create twists
    - climax: the scene's peak moment
    - transition: bridge between beats or scenes
    """

    DRAMA_BEAT_PATTERNS: Dict[str, List[str]] = {
        "reveal":       ["pressure", "reveal", "climax"],
        "reversal":     ["pressure", "deflection", "climax"],
        "escalation":   ["pressure", "pressure", "climax"],
        "delay":        ["transition", "pressure", "reveal"],
        "misdirection": ["pressure", "deflection", "reveal"],
        "two_beat":     ["pressure", "climax"],
        "four_beat":    ["pressure", "reveal", "deflection", "climax"],
    }

    BEAT_WORD_RATIOS = {
        "pressure": 0.30,
        "reveal": 0.30,
        "deflection": 0.25,
        "climax": 0.25,
        "transition": 0.15,
    }

    def __init__(self, llm_fn=None, async_llm_fn=None):
        self.llm_fn = llm_fn
        self.async_llm_fn = async_llm_fn

    def direct(self, scene_plan: dict,
               style_profile: Optional[dict] = None) -> DirectedScene:
        """
        Convert a single scene plan into a beat sequence.

        Args:
            scene_plan: {index, title, objective, conflict, characters, ...}
            style_profile: optional {pace, dialogue_ratio, ...} from StyleEngine
        """
        objective = scene_plan.get("objective", "")
        pattern_key = self._pick_pattern(scene_plan)
        beat_types = self.DRAMA_BEAT_PATTERNS.get(pattern_key, self.DRAMA_BEAT_PATTERNS["reveal"])
        target_words = scene_plan.get("target_words", 1500)

        characters = scene_plan.get("characters", [])
        focus_char = characters[0] if characters else ""

        beats = []
        for i, bt in enumerate(beat_types):
            ratio = self.BEAT_WORD_RATIOS.get(bt, 0.25)
            beat = DirectorBeat(
                order=i + 1,
                beat_type=bt,
                description=self._describe_beat(bt, objective, scene_plan, i, len(beat_types)),
                target_tension=self._tension_for_beat(bt, scene_plan, i, len(beat_types)),
                target_emotion=self._emotion_for_beat(bt, scene_plan),
                suggested_words=int(target_words * ratio),
                character_focus=focus_char,
                dialogue_hint=self._dialogue_hint(bt, scene_plan),
            )
            beats.append(beat)

        scene_index = scene_plan.get("index", 0)
        if isinstance(scene_index, str):
            try:
                scene_index = int(scene_index)
            except ValueError:
                scene_index = 0

        return DirectedScene(
            scene_index=scene_index,
            scene_objective=objective,
            beats=beats,
        )

    def direct_chapter(self, scene_plans: List[dict],
                       style_profile: Optional[dict] = None) -> List[DirectedScene]:
        """Convert all scene plans for a chapter into directed scenes."""
        directed = []
        for sp in scene_plans:
            directed.append(self.direct(sp, style_profile))
        return directed

    def direct_with_llm(self, scene_plans: List[dict],
                        context: str = "",
                        style_profile: Optional[dict] = None) -> List[DirectedScene]:
        """
        Use LLM to generate richer beat descriptions and emotional arcs.
        Falls back to rule-based direct() if no llm_fn or on error.
        """
        if not self.llm_fn:
            return self.direct_chapter(scene_plans, style_profile)

        system = ("你是场景导演。将每个场景拆分为2-4个节拍（beat）。"
                  "每个节拍需要：beat_type（pressure/reveal/deflection/climax/transition）、"
                  "description、target_tension、target_emotion、character_focus。返回严格JSON数组。")

        scenes_text = "\n\n".join(
            f"场景{i+1}: {sp.get('title','')} - 目标:{sp.get('objective','')} "
            f"冲突:{sp.get('conflict','')} 角色:{','.join(sp.get('characters',[]))}"
            for i, sp in enumerate(scene_plans)
        )

        user = f"""上下文:
{context[:2000]}

场景列表:
{scenes_text}

为每个场景生成节拍序列。返回JSON数组:
[{{"scene_index":0, "beats":[{{"order":1, "beat_type":"pressure", "description":"...",
"target_tension":30, "target_emotion":"紧张", "character_focus":"角色名"}}]}}]"""

        try:
            response = self.llm_fn(system, user)
            from ..core.json_utils import extract_json
            data = extract_json(response)
            if isinstance(data, list):
                return self._parse_llm_output(data, scene_plans)
        except Exception:
            pass

        return self.direct_chapter(scene_plans, style_profile)

    async def direct_with_llm_async(
        self,
        scene_plans: List[dict],
        context: str = "",
        style_profile: Optional[dict] = None,
    ) -> List[DirectedScene]:
        """Native-async scene direction with the same rule fallback as sync."""
        if not self.async_llm_fn:
            if self.llm_fn:
                return await asyncio.to_thread(
                    self.direct_with_llm,
                    scene_plans,
                    context,
                    style_profile,
                )
            return self.direct_chapter(scene_plans, style_profile)

        system = ("你是场景导演。将每个场景拆分为2-4个节拍（beat）。"
                  "每个节拍需要：beat_type（pressure/reveal/deflection/climax/transition）、"
                  "description、target_tension、target_emotion、character_focus。返回严格JSON数组。")
        scenes_text = "\n\n".join(
            f"场景{i+1}: {sp.get('title','')} - 目标:{sp.get('objective','')} "
            f"冲突:{sp.get('conflict','')} 角色:{','.join(sp.get('characters',[]))}"
            for i, sp in enumerate(scene_plans)
        )
        user = f"""上下文:
{context[:2000]}

场景列表:
{scenes_text}

为每个场景生成节拍序列。返回JSON数组:
[{{"scene_index":0, "beats":[{{"order":1, "beat_type":"pressure", "description":"...",
"target_tension":30, "target_emotion":"紧张", "character_focus":"角色名"}}]}}]"""
        try:
            response = await self.async_llm_fn(system, user)
            from ..core.json_utils import extract_json
            data = extract_json(response)
            if isinstance(data, list):
                return self._parse_llm_output(data, scene_plans)
        except Exception:
            pass
        return self.direct_chapter(scene_plans, style_profile)

    def to_prompt(self, directed: DirectedScene) -> str:
        """Convert a directed scene into a Writer prompt block."""
        lines = [f"## 场景 {directed.scene_index + 1}: {directed.scene_objective}"]
        lines.append(f"总建议字数: {directed.total_suggested_words}")
        lines.append("")
        for b in directed.beats:
            lines.append(f"### 节拍 {b.order}: {b.beat_type}")
            lines.append(f"- 描述: {b.description}")
            lines.append(f"- 目标紧张度: {b.target_tension}/100")
            lines.append(f"- 目标情绪: {b.target_emotion}")
            lines.append(f"- 建议字数: {b.suggested_words}")
            if b.character_focus:
                lines.append(f"- 聚焦角色: {b.character_focus}")
            if b.dialogue_hint:
                lines.append(f"- 对话提示: {b.dialogue_hint}")
            lines.append("")
        return "\n".join(lines)

    def to_chapter_prompt(self, directed_scenes: List[DirectedScene]) -> str:
        """Convert all directed scenes into a single Writer prompt block."""
        parts = []
        for ds in directed_scenes:
            parts.append(self.to_prompt(ds))
            parts.append("---\n")
        return "\n".join(parts)

    # ================================================================
    # Internal helpers
    # ================================================================

    def _pick_pattern(self, scene_plan: dict) -> str:
        conflict = scene_plan.get("conflict", "")
        objective = scene_plan.get("objective", "")
        combined = f"{conflict} {objective}".lower()

        if any(w in combined for w in ["反转", "逆转", "转折", "reversal", "twist"]):
            return "reversal"
        if any(w in combined for w in ["升级", "激化", "爆发", "escalation", "intensify"]):
            return "escalation"
        if any(w in combined for w in ["误导", "迷惑", "misdirection", "red herring"]):
            return "misdirection"
        if any(w in combined for w in ["拖延", "拖延时间", "delay", "stall"]):
            return "delay"
        return "reveal"

    def _describe_beat(self, beat_type: str, objective: str,
                       scene_plan: dict, idx: int, total: int) -> str:
        conflict = scene_plan.get("conflict", "")
        if beat_type == "pressure":
            if idx == 0:
                return f"通过环境或对手施加压力，为'{objective}'制造紧张开局"
            return f"持续加压，迫使角色做出选择，推动'{objective}'"
        elif beat_type == "reveal":
            return f"揭示关键信息，让'{objective}'出现突破口"
        elif beat_type == "deflection":
            return f"偏离预期方向，制造意外转折，改变'{objective}'的走向"
        elif beat_type == "climax":
            return f"场景最高点，'{conflict or objective}'在此刻达到顶峰"
        elif beat_type == "transition":
            return f"过渡衔接，为下一节拍的'{objective}'做铺垫"
        return f"推进'{objective}'"

    def _tension_for_beat(self, beat_type: str, scene_plan: dict,
                          idx: int, total: int) -> float:
        base = scene_plan.get("tension_target", 50)
        if beat_type == "pressure":
            return min(100, base + 10 + idx * 5)
        elif beat_type == "climax":
            return min(100, base + 25)
        elif beat_type == "deflection":
            return min(100, base + 15)
        elif beat_type == "reveal":
            return base + 5
        return base

    def _emotion_for_beat(self, beat_type: str, scene_plan: dict) -> str:
        if beat_type == "pressure":
            return "紧张"
        elif beat_type == "reveal":
            return "好奇"
        elif beat_type == "deflection":
            return "震撼"
        elif beat_type == "climax":
            return scene_plan.get("target_emotion", "紧张")
        return "期待"

    def _dialogue_hint(self, beat_type: str, scene_plan: dict) -> str:
        if beat_type == "pressure":
            return "短促对话，充满对抗性"
        elif beat_type == "reveal":
            return "对话中自然透露关键信息"
        elif beat_type == "deflection":
            return "对话中出现意外信息"
        elif beat_type == "climax":
            return "对话激烈，情绪爆发"
        return ""

    def _parse_llm_output(self, data: List[dict],
                          scene_plans: List[dict]) -> List[DirectedScene]:
        directed = []
        for item in data:
            beats_data = item.get("beats", [])
            beats = []
            for bd in beats_data:
                beats.append(DirectorBeat(
                    order=bd.get("order", len(beats) + 1),
                    beat_type=bd.get("beat_type", "reveal"),
                    description=bd.get("description", ""),
                    target_tension=bd.get("target_tension", 50),
                    target_emotion=bd.get("target_emotion", "好奇"),
                    suggested_words=bd.get("suggested_words", 400),
                    character_focus=bd.get("character_focus", ""),
                    dialogue_hint=bd.get("dialogue_hint", ""),
                ))
            directed.append(DirectedScene(
                scene_index=item.get("scene_index", len(directed)),
                scene_objective=item.get("scene_objective", ""),
                beats=beats,
            ))
        return directed

