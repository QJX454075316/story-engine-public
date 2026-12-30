"""
Scene Planner — plans scenes within a chapter based on arcs, character states, and relationships.

v3: Added LLM-powered plan_scenes_with_llm() for specific, actionable scene plans.
    Rule-driven plan_scenes() kept as fallback.
"""

import asyncio
import inspect
from typing import Dict, List, Optional
from dataclasses import dataclass, field
from ..core.logger import get_logger as _get_logger
_logger = _get_logger("writing.scene_planner")



@dataclass
class BeatRecord:
    """A single dramatic beat within a scene."""
    beat_type: str = ""         # pressure / deflection / reveal / relationship_shift / climax
    description: str = ""
    target_character: str = ""
    intensity: float = 5.0      # 0-10


@dataclass
class ScenePlan:
    """Scene plan with v3 enhancements: narrative goal, drama type, beats, tension."""
    title: str = ""
    objective: str = ""
    conflict: str = ""
    reveal: str = ""
    emotional_change: str = ""
    relationship_change: str = ""
    characters: List[str] = field(default_factory=list)
    location: str = ""
    word_count_target: int = 800
    scene_order: int = 0
    # P2: Narrative Goal
    reader_goal: str = ""       # 读者体验目标（悬念/紧张/感动/震撼/释然）
    emotion_goal: str = ""      # 场景情感目标（具体到角色的情感变化）
    # P3: Drama Type
    drama_type: str = ""        # reveal / reversal / escalation / delay / misdirection
    # P0: Beat Layer
    beats: List[BeatRecord] = field(default_factory=list)
    # P6: Tension Engine
    tension_start: float = 50.0
    tension_end: float = 60.0
    required_roles: List[str] = field(default_factory=list)


class ScenePlanner:
    """Generates scene plans for a chapter. Uses LLM when available, falls back to rules."""

    def __init__(self, db=None, llm_fn=None, async_llm_fn=None):
        self.db = db
        self.llm_fn = llm_fn
        self.async_llm_fn = async_llm_fn

    # ================================================================
    # LLM-powered planning (v3 — primary path)
    # ================================================================

    def plan_scenes_with_llm(
        self,
        work_id: str,
        chapter_outline: str = "",
        chapter_arc: Optional[dict] = None,
        character_states: Optional[List[dict]] = None,
        relationships: Optional[List[dict]] = None,
        chapter_order: int = 0,
        timeline_context: str = "",
        min_scenes: int = 2,
        max_scenes: int = 5,
        character_arc_context: str = "",  # V3.0
        conflict_context: str = "",        # V3.2
    ) -> List[ScenePlan]:
        """
        Use LLM to generate specific, actionable scene plans.

        Falls back to rule-based plan_scenes() if llm_fn is not available or LLM fails.
        """
        if not self.llm_fn:
            return self.plan_scenes(
                work_id=work_id, chapter_arc=chapter_arc,
                character_states=character_states, relationships=relationships,
                chapter_outline=chapter_outline, chapter_order=chapter_order,
                min_scenes=min_scenes, max_scenes=max_scenes,
            )

        # Build a focused prompt for the LLM
        prompt = self._build_llm_planning_prompt(
            chapter_outline=chapter_outline,
            chapter_arc=chapter_arc,
            character_states=character_states,
            relationships=relationships,
            chapter_order=chapter_order,
            timeline_context=timeline_context,
            min_scenes=min_scenes,
            max_scenes=max_scenes,
            character_arc_context=character_arc_context,
            conflict_context=conflict_context,
        )

        try:
            # Support both calling conventions: llm_fn(prompt) and llm_fn(system=..., user=...)
            sig = inspect.signature(self.llm_fn)
            if len(sig.parameters) >= 2:
                response = self.llm_fn(
                    system="你是小说结构设计师。根据章节大纲和角色信息，为本章设计具体的场景计划。只返回JSON数组。",
                    user=prompt,
                )
            else:
                full_prompt = f"你是小说结构设计师。根据章节大纲和角色信息，为本章设计具体的场景计划。只返回JSON数组。\n\n{prompt}"
                response = self.llm_fn(full_prompt)
            scenes = self._parse_llm_scenes(response, min_scenes, max_scenes)
            if scenes:
                _logger.info(f"LLM planned {len(scenes)} scenes")
                return scenes
        except Exception as e:
            _logger.error(f"LLM planning failed: {e}, falling back to rules")

        # Fallback to rule-based
        return self.plan_scenes(
            work_id=work_id, chapter_arc=chapter_arc,
            character_states=character_states, relationships=relationships,
            chapter_outline=chapter_outline, chapter_order=chapter_order,
            min_scenes=min_scenes, max_scenes=max_scenes,
        )

    async def aplan_scenes_with_llm(
        self,
        work_id: str,
        chapter_outline: str = "",
        chapter_arc: Optional[dict] = None,
        character_states: Optional[List[dict]] = None,
        relationships: Optional[List[dict]] = None,
        chapter_order: int = 0,
        timeline_context: str = "",
        min_scenes: int = 2,
        max_scenes: int = 5,
        character_arc_context: str = "",
        conflict_context: str = "",
    ) -> List[ScenePlan]:
        """Native-async scene planning with the same rule fallback as sync."""
        if not self.async_llm_fn:
            if self.llm_fn:
                return await asyncio.to_thread(
                    self.plan_scenes_with_llm,
                    work_id=work_id,
                    chapter_outline=chapter_outline,
                    chapter_arc=chapter_arc,
                    character_states=character_states,
                    relationships=relationships,
                    chapter_order=chapter_order,
                    timeline_context=timeline_context,
                    min_scenes=min_scenes,
                    max_scenes=max_scenes,
                    character_arc_context=character_arc_context,
                    conflict_context=conflict_context,
                )
            return self.plan_scenes(
                work_id=work_id, chapter_arc=chapter_arc,
                character_states=character_states, relationships=relationships,
                chapter_outline=chapter_outline, chapter_order=chapter_order,
                min_scenes=min_scenes, max_scenes=max_scenes,
            )

        prompt = self._build_llm_planning_prompt(
            chapter_outline=chapter_outline,
            chapter_arc=chapter_arc,
            character_states=character_states,
            relationships=relationships,
            chapter_order=chapter_order,
            timeline_context=timeline_context,
            min_scenes=min_scenes,
            max_scenes=max_scenes,
            character_arc_context=character_arc_context,
            conflict_context=conflict_context,
        )
        system = "你是小说结构设计师。根据章节大纲和角色信息，为本章设计具体的场景计划。只返回JSON数组。"
        try:
            sig = inspect.signature(self.async_llm_fn)
            if len(sig.parameters) >= 2:
                response = await self.async_llm_fn(system, prompt)
            else:
                response = await self.async_llm_fn(f"{system}\n\n{prompt}")
            scenes = self._parse_llm_scenes(response, min_scenes, max_scenes)
            if scenes:
                _logger.info(f"Async LLM planned {len(scenes)} scenes")
                return scenes
        except Exception as e:
            _logger.error(f"Async LLM planning failed: {e}, falling back to rules")

        return self.plan_scenes(
            work_id=work_id, chapter_arc=chapter_arc,
            character_states=character_states, relationships=relationships,
            chapter_outline=chapter_outline, chapter_order=chapter_order,
            min_scenes=min_scenes, max_scenes=max_scenes,
        )

    def _build_llm_planning_prompt(
        self,
        chapter_outline: str = "",
        chapter_arc: Optional[dict] = None,
        character_states: Optional[List[dict]] = None,
        relationships: Optional[List[dict]] = None,
        chapter_order: int = 0,
        timeline_context: str = "",
        min_scenes: int = 2,
        max_scenes: int = 5,
        character_arc_context: str = "",  # V3.0
        conflict_context: str = "",        # V3.2
    ) -> str:
        """Build a focused prompt for LLM scene planning."""
        parts = []
        parts.append(f"请为第{chapter_order}章设计 {min_scenes}-{max_scenes} 个具体场景。")
        if conflict_context:
            parts.append(f"\n{conflict_context}")
        if chapter_outline:
            parts.append(f"\n【本章大纲】\n{chapter_outline}")

        if chapter_arc:
            title = chapter_arc.get("title", "")
            desc = chapter_arc.get("description", "")
            if title or desc:
                parts.append(f"\n【本章弧线】\n{title}: {desc}")

        if timeline_context:
            # Keep timeline brief
            tl_short = timeline_context[:800] if len(timeline_context) > 800 else timeline_context
            parts.append(f"\n【时间线参考】\n{tl_short}")

        if character_states:
            parts.append("\n【出场角色】")
            for cs in character_states[:6]:
                if hasattr(cs, 'to_dict'):
                    cs = cs.to_dict()
                if isinstance(cs, dict):
                    name = cs.get("character_name", cs.get("character_id", ""))
                    emotion = cs.get("emotional", {})
                    if isinstance(emotion, dict):
                        dominant = emotion.get("dominant_emotion", "")
                    else:
                        dominant = str(emotion) if emotion else ""
                    arc = cs.get("arc_stage", "")
                    parts.append(f"- {name}: 情绪={dominant}, 弧线阶段={arc}")

        if character_arc_context:
            parts.append(f"\n{character_arc_context}")

        if relationships:
            parts.append("\n【关键关系】")
            for r in relationships[:4]:
                if hasattr(r, 'to_dict'):
                    r = r.to_dict()
                if isinstance(r, dict):
                    s = r.get("source_name", r.get("source_id", ""))
                    t = r.get("target_name", r.get("target_id", ""))
                    h = r.get("hostility", 0)
                    a = r.get("affection", 0)
                    parts.append(f"- {s}↔{t}: 敌意={h:.0%}, 好感={a:.0%}")

        parts.append(f"""
\n【输出格式】返回JSON数组，每个元素是一个场景：
[
  {{
    "title": "场景标题（具体，如'雨夜现场勘查'而非'开场'）",
    "objective": "本场景的叙事目标",
    "conflict": "核心冲突（具体到角色间矛盾）",
    "reveal": "本场景揭示的信息",
    "emotional_change": "情感变化（如'冷静→警觉→决意追查'）",
    "relationship_change": "关系变化",
    "characters": ["出场角色名"],
    "required_roles": ["需要的NPC角色（如店小二、守卫），主角和已有配角不需要列在这里"],
    "location": "地点名称",
    "word_count_target": 字数分配,
    "reader_goal": "读者体验目标：悬念/紧张/感动/震撼/释然/悲伤",
    "emotion_goal": "场景情感目标（具体到这个场景让读者产生什么情绪）",
    "drama_type": "戏剧类型：reveal(揭示真相)/reversal(反转)/escalation(冲突升级)/delay(延宕蓄势)/misdirection(误导转向)",
    "beats": [
      {{"beat_type": "pressure/deflection/reveal/relationship_shift/climax", "description": "这个节拍的具体内容", "target_character": "主要影响角色", "intensity": 7.0}}
    ],
    "tension_start": 开场张力值(0-100),
    "tension_end": 结束张力值(0-100)
  }}
]

要求：
1. 场景之间要有因果递进，前一个场景的揭示驱动下一个场景的目标
2. 每个场景的冲突要具体到角色之间的立场/信息/目标矛盾
3. 揭示的信息要具体，与大纲中的关键事件对应
4. 情感变化要体现角色弧线推进
5. reader_goal 和 emotion_goal 要具体，不要泛泛写"紧张"
6. drama_type 从5种中选择最合适的
7. beats 设计2-4个节拍，确保场景有起承转合
8. tension_start/tension_end 要形成递进曲线，场景间张力应递升
9. required_roles 列出本场景需要但尚未注册的功能性NPC角色（如店小二、守卫、船夫等），用于系统自动生成或复用""")

        return "\n".join(parts)

    def _parse_llm_scenes(self, response: str, min_scenes: int, max_scenes: int) -> List[ScenePlan]:
        """Parse LLM JSON response into ScenePlan list with v3 fields."""
        import json
        import re

        def _extract_json(text: str):
            text = text.strip()
            if text.startswith("```"):
                lines = text.split("\n")
                text = "\n".join(lines[1:-1] if lines[-1].strip() == "```" else lines[1:])
            try:
                return json.loads(text)
            except json.JSONDecodeError:
                match = re.search(r'\[.*\]', text, re.DOTALL)
                if match:
                    try:
                        return json.loads(match.group())
                    except json.JSONDecodeError:
                        pass
            return None

        def _parse_beats(item: dict) -> List[BeatRecord]:
            beats_data = item.get("beats", [])
            if not isinstance(beats_data, list):
                return []
            return [BeatRecord(
                beat_type=b.get("beat_type", b.get("type", "")),
                description=b.get("description", b.get("desc", "")),
                target_character=b.get("target_character", b.get("target", "")),
                intensity=float(b.get("intensity", 5.0)),
            ) for b in beats_data if isinstance(b, dict)]

        data = _extract_json(response)
        if not isinstance(data, list):
            return []

        scenes = []
        for i, item in enumerate(data):
            if not isinstance(item, dict):
                continue
            scenes.append(ScenePlan(
                title=item.get("title", f"场景{i + 1}"),
                objective=item.get("objective", ""),
                conflict=item.get("conflict", ""),
                reveal=item.get("reveal", ""),
                emotional_change=item.get("emotional_change", ""),
                relationship_change=item.get("relationship_change", ""),
                characters=item.get("characters", []),
                location=item.get("location", ""),
                word_count_target=item.get("word_count_target", 800),
                scene_order=i + 1,
                reader_goal=item.get("reader_goal", ""),
                emotion_goal=item.get("emotion_goal", ""),
                drama_type=item.get("drama_type", ""),
                beats=_parse_beats(item),
                tension_start=float(item.get("tension_start", 50)),
                tension_end=float(item.get("tension_end", 60)),
                required_roles=item.get("required_roles", []),
            ))
        if scenes and len(scenes) >= min_scenes:
            return scenes[:max_scenes]
        return []

    # ================================================================
    # Rule-driven planning (fallback)
    # ================================================================

    def plan_scenes(
        self,
        work_id: str,
        chapter_arc: Optional[dict] = None,
        character_states: Optional[List[dict]] = None,
        relationships: Optional[List[dict]] = None,
        chapter_outline: str = "",
        chapter_order: int = 0,
        min_scenes: int = 2,
        max_scenes: int = 5,
    ) -> List[ScenePlan]:
        """Rule-driven scene planning. Returns 2-5 ScenePlan objects."""

        scenes: List[ScenePlan] = []

        # Source 1: Arc-based scene generation
        if chapter_arc:
            arc_scenes = self._scenes_from_arc(chapter_arc, chapter_order)
            scenes.extend(arc_scenes)

        # Source 2: Relationship-driven scene generation
        if relationships and len(scenes) < max_scenes:
            rel_scenes = self._scenes_from_relationships(relationships, character_states or [])
            scenes.extend(rel_scenes)

        # Source 3: Conflict-based scene generation
        active_conflicts = self._get_active_conflicts(work_id)
        if active_conflicts and len(scenes) < max_scenes:
            conflict_scenes = self._scenes_from_conflicts(active_conflicts, character_states or [])
            scenes.extend(conflict_scenes)

        # Source 4: Fallback from outline
        if len(scenes) < min_scenes:
            fallback = self._scenes_from_outline(chapter_outline, min_scenes - len(scenes))
            scenes.extend(fallback)

        # Trim to max and number
        scenes = scenes[:max_scenes]
        for i, s in enumerate(scenes):
            s.scene_order = i + 1

        return scenes

    def _scenes_from_arc(self, arc: dict, chapter_order: int) -> List[ScenePlan]:
        scenes: List[ScenePlan] = []
        description = arc.get("description", "")
        title = arc.get("title", "")
        arc_stage = arc.get("status", "planned")

        if arc_stage in ("planned", "active"):
            scenes.append(ScenePlan(
                title=f"{title} - 开场",
                objective=f"建立{title}的起点",
                conflict="外部环境与内在目标的初次碰撞",
                reveal="主角的当前处境和目标",
                emotional_change="平稳→警觉",
            ))
            if description:
                scenes.append(ScenePlan(
                    title=f"{title} - 发展",
                    objective=f"推进{title}的核心矛盾",
                    conflict="角色之间的立场冲突",
                    reveal=description[:80],
                    emotional_change="紧张→对抗",
                ))

        return scenes

    def _scenes_from_relationships(self, relationships: List[dict], character_states: List[dict]) -> List[ScenePlan]:
        scenes: List[ScenePlan] = []
        sorted_rels = sorted(relationships, key=lambda r: abs(r.get("hostility", 0.5) - 0.5), reverse=True)
        for rel in sorted_rels[:2]:
            source = rel.get("source_name", rel.get("source_id", ""))
            target = rel.get("target_name", rel.get("target_id", ""))
            hostility = rel.get("hostility", 0.5)
            affection = rel.get("affection", 0.5)

            if hostility > 0.6:
                scenes.append(ScenePlan(
                    title=f"对立 - {source} vs {target}",
                    objective=f"展现{source}与{target}之间的敌意",
                    conflict=f"{source}与{target}的正面交锋",
                    reveal=f"揭示{source}敌意的深层原因",
                    emotional_change="敌意→爆发",
                    relationship_change=f"{source}与{target}关系恶化",
                    characters=[n for n in [source, target] if n],
                ))
            elif affection > 0.6:
                scenes.append(ScenePlan(
                    title=f"羁绊 - {source}与{target}",
                    objective=f"深化{source}与{target}的情感纽带",
                    conflict="外部压力考验信任",
                    reveal=f"揭示{source}对{target}的真实感情",
                    emotional_change="疏离→靠近",
                    relationship_change=f"{source}与{target}关系升温",
                    characters=[n for n in [source, target] if n],
                ))

        return scenes

    def _scenes_from_conflicts(self, conflicts: List[dict], character_states: List[dict]) -> List[ScenePlan]:
        scenes: List[ScenePlan] = []
        for c in conflicts[:2]:
            title = c.get("title", "冲突场景")
            desc = c.get("description", "")
            participants = c.get("participant_ids", [])
            if isinstance(participants, str):
                import json
                participants = json.loads(participants)

            scenes.append(ScenePlan(
                title=f"冲突 - {title}",
                objective=f"推进冲突: {title}",
                conflict=desc[:120] if desc else title,
                reveal="冲突的深层根源",
                emotional_change="压抑→爆发",
                characters=participants if isinstance(participants, list) else [],
            ))
        return scenes

    def _scenes_from_outline(self, outline: str, count: int) -> List[ScenePlan]:
        scenes: List[ScenePlan] = []
        for i in range(count):
            scenes.append(ScenePlan(
                title=f"场景{i + 1}",
                objective=outline[:80] if outline else "推进剧情",
                conflict="角色面临选择",
                reveal="新的信息浮出水面",
                emotional_change="平静→波动",
            ))
        return scenes

    def _get_active_conflicts(self, work_id: str) -> List[dict]:
        if not self.db:
            return []
        try:
            conn = self.db.get_conn()
            rows = conn.execute(
                "SELECT * FROM active_conflicts WHERE work_id = ? AND status != 'resolved' ORDER BY escalation_level DESC",
                (work_id,),
            ).fetchall()
            return [dict(r) for r in rows]
        except Exception:

            return []
