"""
CharacterArcEngine — V3.0 角色成长弧引擎.
Manages long-term character growth arcs across the novel.

Arc types: hero_journey, redemption, corruption, mentor, tragedy, side_character
Stage progression is event-driven: chapter events trigger stage advances.
"""

from typing import Dict, List, Optional, Any
from dataclasses import dataclass, field
from datetime import datetime


# ============================================================
# Arc Type Definitions
# ============================================================

ARC_TYPE_STAGES: Dict[str, List[str]] = {
    "hero_journey": [
        "ordinary_world", "call_to_adventure", "refusal_of_call",
        "meeting_mentor", "crossing_threshold", "trials",
        "abyss", "transformation", "atonement", "return",
    ],
    "redemption": ["fall", "awakening", "struggle", "atonement", "rebirth"],
    "corruption": ["ideal", "temptation", "compromise", "fall", "darkness"],
    "mentor": ["teaching", "testing", "letting_go", "sacrifice", "legacy"],
    "tragedy": ["glory", "hubris", "mistake", "fall", "ruin"],
    "side_character": ["assistance", "independence", "growth", "departure"],
}

STAGE_LABELS: Dict[str, str] = {
    "ordinary_world": "平凡世界", "call_to_adventure": "冒险召唤",
    "refusal_of_call": "拒绝召唤", "meeting_mentor": "导师出现",
    "crossing_threshold": "跨越阈限", "trials": "试炼之路",
    "abyss": "深渊/至暗时刻", "transformation": "转变/获得宝物",
    "atonement": "赎罪/回归之路", "return": "带着宝物回归",
    "fall": "堕落/坠落", "awakening": "觉醒", "struggle": "挣扎",
    "rebirth": "新生", "ideal": "理想", "temptation": "诱惑",
    "compromise": "妥协", "darkness": "黑化",
    "teaching": "传授", "testing": "考验", "letting_go": "放手",
    "sacrifice": "牺牲", "legacy": "传承",
    "glory": "辉煌", "hubris": "傲慢", "mistake": "失误", "ruin": "毁灭",
    "assistance": "辅助", "independence": "独立", "growth": "成长", "departure": "离开",
}

STAGE_TRIGGER_EVENTS: Dict[str, List[str]] = {
    "ordinary_world": ["APPEARANCE_CHANGE", "GOAL_UPDATE"],
    "call_to_adventure": ["GROWTH_MILESTONE", "PLOT_TWIST"],
    "refusal_of_call": ["EMOTIONAL_SHIFT", "GOAL_UPDATE"],
    "meeting_mentor": ["APPEARANCE_CHANGE", "RELATIONSHIP_CHANGE"],
    "crossing_threshold": ["GROWTH_MILESTONE", "PLOT_TWIST", "POWER_CHANGE"],
    "trials": ["GROWTH_MILESTONE", "EMOTIONAL_SHIFT", "POWER_CHANGE"],
    "abyss": ["TRAUMA_EVENT", "EMOTIONAL_SHIFT", "RELATIONSHIP_CHANGE"],
    "transformation": ["GROWTH_MILESTONE", "POWER_CHANGE", "EMOTIONAL_SHIFT"],
    "atonement": ["GROWTH_MILESTONE", "GOAL_UPDATE"],
    "return": ["GROWTH_MILESTONE", "APPEARANCE_CHANGE"],
    "fall": ["TRAUMA_EVENT", "EMOTIONAL_SHIFT"],
    "awakening": ["EMOTIONAL_SHIFT", "GROWTH_MILESTONE"],
    "struggle": ["EMOTIONAL_SHIFT", "GOAL_UPDATE"],
    "rebirth": ["GROWTH_MILESTONE", "APPEARANCE_CHANGE"],
    "darkness": ["TRAUMA_EVENT", "POWER_CHANGE"],
    "sacrifice": ["TRAUMA_EVENT", "GROWTH_MILESTONE"],
    "legacy": ["GROWTH_MILESTONE", "GOAL_UPDATE"],
    "glory": ["GROWTH_MILESTONE", "POWER_CHANGE"],
    "hubris": ["EMOTIONAL_SHIFT", "GOAL_UPDATE"],
    "mistake": ["TRAUMA_EVENT", "RELATIONSHIP_CHANGE"],
    "ruin": ["TRAUMA_EVENT", "RELATIONSHIP_CHANGE"],
    "departure": ["APPEARANCE_CHANGE", "RELATIONSHIP_CHANGE"],
}

STAGE_GUIDANCE: Dict[str, str] = {
    "ordinary_world": "展示角色的日常生活和现状，为后续转变埋下伏笔",
    "call_to_adventure": "引入改变角色命运的事件或信息",
    "refusal_of_call": "角色犹豫不决，展现内部冲突",
    "meeting_mentor": "导师角色出现，提供指引或工具",
    "crossing_threshold": "角色做出不可逆的决定，进入新世界",
    "trials": "角色面临一系列考验，逐步成长但仍有不足",
    "abyss": "角色经历最大挫折或失去，达到情绪最低点",
    "transformation": "角色从深渊中获得新的认知或力量",
    "atonement": "角色用新获得的能力修正过去的错误",
    "return": "角色回归，带着成长后的新视角",
    "fall": "角色因自身缺陷而失败或堕落",
    "awakening": "角色意识到自己的错误或真实处境",
    "struggle": "角色在旧习惯和新认知之间挣扎",
    "rebirth": "角色完成转变，以新身份出发",
    "teaching": "导师传授关键技能或智慧",
    "testing": "导师考验弟子",
    "letting_go": "导师意识到弟子已能独立",
    "sacrifice": "导师为弟子或大局做出牺牲",
    "legacy": "导师的精神或智慧被传承下去",
    "glory": "角色处于巅峰，展示其成就",
    "hubris": "角色因骄傲自满开始犯错",
    "mistake": "角色的错误选择导致严重后果",
    "ruin": "角色彻底失败或毁灭",
}


@dataclass
class ArcStageRecord:
    """A single stage transition record."""
    stage: str
    chapter: int
    trigger_event: str
    timestamp: str = field(default_factory=lambda: datetime.now().isoformat())

    def to_dict(self) -> dict:
        return {"stage": self.stage, "chapter": self.chapter,
                "trigger_event": self.trigger_event, "timestamp": self.timestamp}

    @classmethod
    def from_dict(cls, d: dict) -> "ArcStageRecord":
        return cls(stage=d.get("stage", ""), chapter=d.get("chapter", 0),
                   trigger_event=d.get("trigger_event", ""),
                   timestamp=d.get("timestamp", ""))


@dataclass
class CharacterArc:
    """Character growth arc."""
    character_id: str
    character_name: str = ""
    arc_type: str = "hero_journey"
    current_stage: str = "ordinary_world"
    driving_need: str = ""
    internal_conflict: str = ""
    transformation_goal: str = ""
    progress: float = 0.0
    stage_history: List[ArcStageRecord] = field(default_factory=list)

    @property
    def stage_label(self) -> str:
        return STAGE_LABELS.get(self.current_stage, self.current_stage)

    @property
    def remaining_stages(self) -> List[str]:
        stages = ARC_TYPE_STAGES.get(self.arc_type, [])
        try:
            return stages[stages.index(self.current_stage) + 1:]
        except ValueError:
            return stages

    def to_dict(self) -> dict:
        return {
            "character_id": self.character_id, "character_name": self.character_name,
            "arc_type": self.arc_type, "current_stage": self.current_stage,
            "driving_need": self.driving_need, "internal_conflict": self.internal_conflict,
            "transformation_goal": self.transformation_goal, "progress": self.progress,
            "stage_history": [r.to_dict() for r in self.stage_history],
        }

    @classmethod
    def from_dict(cls, d: dict) -> "CharacterArc":
        return cls(
            character_id=d.get("character_id", ""),
            character_name=d.get("character_name", ""),
            arc_type=d.get("arc_type", "hero_journey"),
            current_stage=d.get("current_stage", "ordinary_world"),
            driving_need=d.get("driving_need", ""),
            internal_conflict=d.get("internal_conflict", ""),
            transformation_goal=d.get("transformation_goal", ""),
            progress=d.get("progress", 0.0),
            stage_history=[ArcStageRecord.from_dict(r) for r in d.get("stage_history", [])],
        )


class CharacterArcEngine:
    """Manages evaluation, advancement, and prompt generation for character arcs."""

    def __init__(self):
        self._arcs: Dict[str, CharacterArc] = {}

    def create_arc(self, character_id: str, arc_type: str = "hero_journey",
                   character_name: str = "", driving_need: str = "",
                   internal_conflict: str = "",
                   transformation_goal: str = "") -> CharacterArc:
        stages = ARC_TYPE_STAGES.get(arc_type, ARC_TYPE_STAGES["hero_journey"])
        arc = CharacterArc(
            character_id=character_id, character_name=character_name,
            arc_type=arc_type, current_stage=stages[0],
            driving_need=driving_need, internal_conflict=internal_conflict,
            transformation_goal=transformation_goal, progress=0.0,
        )
        self._arcs[character_id] = arc
        return arc

    def create_default_arc(self, character_id: str, character_name: str = "",
                           tier: str = "B", profile: Optional[Any] = None) -> CharacterArc:
        """Infer default arc type from character tier and profile."""
        if tier in ("S", "A"):
            arc_type = "hero_journey"
        elif tier == "B":
            arc_type = "side_character"
        else:
            return self.create_arc(character_id, "side_character", character_name)

        need = ""; conflict = ""; goal = ""
        if profile is not None:
            if hasattr(profile, 'desires') and profile.desires:
                need = profile.desires[0] if isinstance(profile.desires, list) else str(profile.desires)
            if hasattr(profile, 'fears') and profile.fears:
                conflict = f"渴望{need}但恐惧{profile.fears[0]}" if need else ""
            if hasattr(profile, 'values') and profile.values:
                goal = f"坚守{profile.values[0]}"
        return self.create_arc(
            character_id=character_id, arc_type=arc_type,
            character_name=character_name,
            driving_need=need or "成长与超越",
            internal_conflict=conflict or "理想与现实的冲突",
            transformation_goal=goal or "成为更好的自己",
        )

    def get_arc(self, character_id: str) -> Optional[CharacterArc]:
        return self._arcs.get(character_id)

    def get_or_create_arc(self, character_id: str, tier: str = "B",
                          character_name: str = "",
                          profile: Optional[Any] = None) -> CharacterArc:
        arc = self._arcs.get(character_id)
        return arc if arc else self.create_default_arc(character_id, character_name, tier, profile)

    def evaluate_arc(self, arc: CharacterArc, current_chapter: int,
                     events: List[dict]) -> Dict[str, Any]:
        """Evaluate whether arc should advance. Returns {should_advance, next_stage, trigger_event, reason}."""
        stages = ARC_TYPE_STAGES.get(arc.arc_type, [])
        try:
            idx = stages.index(arc.current_stage)
        except ValueError:
            return {"should_advance": False, "reason": "unknown stage"}
        if idx >= len(stages) - 1:
            return {"should_advance": False, "reason": "final stage reached"}

        next_stage = stages[idx + 1]
        triggers = STAGE_TRIGGER_EVENTS.get(arc.current_stage, [])
        for event in events:
            ev_type = event.get("event_type", event.get("type", ""))
            if ev_type in triggers:
                return {
                    "should_advance": True, "next_stage": next_stage,
                    "trigger_event": ev_type,
                    "trigger_event_desc": event.get("description", event.get("summary", "")),
                    "reason": f"事件 {ev_type} 触发: {arc.current_stage} → {next_stage}",
                }
        return {"should_advance": False, "current_stage": arc.current_stage,
                "reason": "no matching trigger event"}

    def advance_stage(self, arc: CharacterArc, next_stage: str,
                      chapter: int, trigger_event: str = "") -> CharacterArc:
        arc.stage_history.append(ArcStageRecord(
            stage=next_stage, chapter=chapter, trigger_event=trigger_event))
        arc.current_stage = next_stage
        stages = ARC_TYPE_STAGES.get(arc.arc_type, [])
        if stages:
            try:
                arc.progress = min(1.0, stages.index(next_stage) / max(1, len(stages) - 1))
            except ValueError:
                pass
        return arc

    def evaluate_all(self, chapter: int, events: List[dict]) -> List[Dict[str, Any]]:
        results = []
        for char_id, arc in self._arcs.items():
            ev = self.evaluate_arc(arc, chapter, events)
            if ev.get("should_advance"):
                self.advance_stage(arc, ev["next_stage"], chapter, ev.get("trigger_event", ""))
                results.append({
                    "character_id": char_id, "arc_type": arc.arc_type,
                    "old_stage": ev.get("current_stage", ""), "new_stage": ev["next_stage"],
                    "trigger": ev.get("trigger_event", ""), "reason": ev.get("reason", ""),
                })
        return results

    def get_stage_prompt(self, arc: CharacterArc) -> str:
        """Generate prompt text for ScenePlanner injection."""
        lines = [f"【角色弧线: {arc.character_name or arc.character_id}】"]
        arc_labels = {"hero_journey": "英雄之旅", "redemption": "救赎之路",
                      "corruption": "堕落之路", "mentor": "导师传承",
                      "tragedy": "悲剧命运", "side_character": "配角成长"}
        lines.append(f"弧线类型: {arc_labels.get(arc.arc_type, arc.arc_type)}")
        lines.append(f"当前阶段: {arc.stage_label} ({arc.current_stage})")
        lines.append(f"进度: {arc.progress:.0%}")
        if arc.remaining_stages:
            lines.append(f"下一阶段: {STAGE_LABELS.get(arc.remaining_stages[0], arc.remaining_stages[0])}")
        if arc.driving_need:
            lines.append(f"内驱力: {arc.driving_need}")
        if arc.internal_conflict:
            lines.append(f"内部冲突: {arc.internal_conflict}")
        if arc.transformation_goal:
            lines.append(f"转变目标: {arc.transformation_goal}")
        guidance = STAGE_GUIDANCE.get(arc.current_stage, "")
        if guidance:
            lines.append(f"写作指导: {guidance}")
        if arc.stage_history:
            lines.append("近期阶段变化:")
            for rec in arc.stage_history[-3:]:
                label = STAGE_LABELS.get(rec.stage, rec.stage)
                lines.append(f"  第{rec.chapter}章 → {label} (触发: {rec.trigger_event})")
        return "\n".join(lines)

    def get_all_arcs_prompt(self) -> str:
        parts = [self.get_stage_prompt(a) for a in self._arcs.values()]
        return "【角色弧线总览】\n" + "\n\n".join(parts) if parts else ""

    def analyze_arc_health(self, arc: CharacterArc) -> Dict[str, Any]:
        issues = []
        stages = ARC_TYPE_STAGES.get(arc.arc_type, [])
        if stages and arc.progress < 0.1 and arc.current_stage == "ordinary_world":
            if arc.stage_history:
                issues.append("弧线可能在平凡世界阶段停留过久")
        if arc.stage_history:
            historical = {r.stage for r in arc.stage_history}
            for s in stages:
                s_idx = stages.index(s)
                cur_idx = stages.index(arc.current_stage) if arc.current_stage in stages else -1
                if cur_idx > s_idx and s not in historical and s != arc.current_stage:
                    issues.append(f"可能跳过阶段: {STAGE_LABELS.get(s, s)}")
                    break
        return {"character_id": arc.character_id, "arc_type": arc.arc_type,
                "current_stage": arc.current_stage, "progress": arc.progress,
                "stages_completed": len(arc.stage_history), "issues": issues,
                "health": "good" if not issues else "warning"}

    def to_dict(self) -> dict:
        return {cid: arc.to_dict() for cid, arc in self._arcs.items()}

    @classmethod
    def from_dict(cls, d: dict) -> "CharacterArcEngine":
        engine = cls()
        for cid, arc_data in d.items():
            engine._arcs[cid] = CharacterArc.from_dict(arc_data)
        return engine
