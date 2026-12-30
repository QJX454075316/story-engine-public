"""
RelationshipEvolutionEngine — V3.0 关系演化引擎.
Upgrades from static labels to dynamic 8-stage evolution with trajectory tracking.
Stages: stranger→acquaintance→cooperation→trust→reliance→bond→soulbound
                                                          ↘ rift→betrayal→hostile
"""

from typing import Dict, List, Optional, Any, Tuple
from dataclasses import dataclass, field


STAGE_LABELS: Dict[str, str] = {
    "stranger": "陌生", "acquaintance": "接触", "cooperation": "合作",
    "trust": "信任", "reliance": "依赖", "bond": "羁绊",
    "soulbound": "生死与共", "rift": "裂痕", "betrayal": "背叛", "hostile": "敌对",
}

STAGE_THRESHOLDS: List[Tuple[str, Dict[str, Tuple[float, float]]]] = [
    ("stranger",    {}),
    ("acquaintance", {"trust": (10, 100), "affection": (0, 100)}),
    ("cooperation",  {"trust": (25, 100), "affection": (15, 100)}),
    ("trust",        {"trust": (50, 100), "respect": (30, 100)}),
    ("reliance",     {"affection": (50, 100), "dependency": (20, 100)}),
    ("bond",         {"affection": (70, 100), "trust": (70, 100)}),
    ("soulbound",    {"affection": (85, 100), "trust": (85, 100)}),
    ("rift",         {"trust": (20, 50), "hostility": (20, 100)}),
    ("betrayal",     {"hostility": (50, 100), "trust": (0, 40)}),
    ("hostile",      {"hostility": (70, 100), "trust": (0, 20)}),
]

EVOLUTION_PATHS: Dict[str, List[str]] = {
    "stranger": ["acquaintance"], "acquaintance": ["cooperation"],
    "cooperation": ["trust", "rift"], "trust": ["reliance", "rift"],
    "reliance": ["bond", "rift"], "bond": ["soulbound", "rift"],
    "soulbound": ["rift"], "rift": ["betrayal", "trust"],
    "betrayal": ["hostile", "rift"], "hostile": [],
}

TRAJECTORY_TYPES: Dict[str, List[str]] = {
    "romance":     ["stranger", "acquaintance", "cooperation", "trust", "reliance", "bond", "soulbound"],
    "mentorship":  ["stranger", "acquaintance", "cooperation", "trust", "reliance"],
    "rivalry":     ["stranger", "acquaintance", "rift", "hostile"],
    "brotherhood": ["stranger", "acquaintance", "cooperation", "trust", "bond", "soulbound"],
    "betrayal":    ["trust", "rift", "betrayal", "hostile"],
}

TRAJECTORY_LABELS: Dict[str, str] = {
    "romance": "恋爱线", "mentorship": "师徒线", "rivalry": "宿敌线",
    "brotherhood": "兄弟线", "betrayal": "背叛线",
}

STAGE_GUIDANCE: Dict[str, str] = {
    "stranger": "初次见面，注意第一印象",
    "acquaintance": "关系初级阶段，可安排进一步接触",
    "cooperation": "安排合作任务，为信任建立打下基础",
    "trust": "信任已建立，可安排考验展示真实想法",
    "reliance": "角色开始依赖对方，可展示情感脆弱面",
    "bond": "深厚羁绊阶段，可安排重大抉择考验关系",
    "soulbound": "生死与共，可安排牺牲/拯救类高潮",
    "rift": "关系出现裂痕，可安排误解/背叛/立场冲突",
    "betrayal": "背叛后，可安排复仇/悔恨/原谅主题",
    "hostile": "敌对状态，可安排正面对抗或第三方调解",
}


@dataclass
class StageTransition:
    from_stage: str; to_stage: str; chapter: int; trigger: str
    dimension_snapshot: Dict[str, float] = field(default_factory=dict)
    def to_dict(self) -> dict:
        return {"from_stage": self.from_stage, "to_stage": self.to_stage,
                "chapter": self.chapter, "trigger": self.trigger,
                "dimension_snapshot": self.dimension_snapshot}
    @classmethod
    def from_dict(cls, d: dict) -> "StageTransition":
        return cls(d.get("from_stage",""), d.get("to_stage",""),
                   d.get("chapter",0), d.get("trigger",""),
                   d.get("dimension_snapshot",{}))


@dataclass
class RelationshipTrajectory:
    source_id: str; target_id: str
    trajectory_type: str = ""; current_stage: str = "stranger"
    stages: List[StageTransition] = field(default_factory=list)

    def record_transition(self, to_stage: str, chapter: int, trigger: str, dims: Dict[str, float]):
        self.stages.append(StageTransition(self.current_stage, to_stage, chapter, trigger, dict(dims)))
        self.current_stage = to_stage

    def get_evolution_summary(self) -> str:
        if not self.stages: return STAGE_LABELS.get(self.current_stage, self.current_stage)
        return " | ".join(f"第{t.chapter}章: {STAGE_LABELS.get(t.from_stage,t.from_stage)}→{STAGE_LABELS.get(t.to_stage,t.to_stage)}" for t in self.stages[-5:])

    def to_dict(self) -> dict:
        return {"source_id":self.source_id,"target_id":self.target_id,
                "trajectory_type":self.trajectory_type,"current_stage":self.current_stage,
                "stages":[s.to_dict() for s in self.stages]}
    @classmethod
    def from_dict(cls, d: dict) -> "RelationshipTrajectory":
        return cls(d.get("source_id",""), d.get("target_id",""),
                   d.get("trajectory_type",""), d.get("current_stage","stranger"),
                   [StageTransition.from_dict(s) for s in d.get("stages",[])])


class RelationshipEvolutionEngine:
    """Evolves relationships based on dimension changes and event triggers."""

    def __init__(self):
        self._trajectories: Dict[Tuple[str, str], RelationshipTrajectory] = {}

    def get_trajectory(self, src: str, tgt: str) -> Optional[RelationshipTrajectory]:
        return self._trajectories.get((src, tgt))

    def get_or_create_trajectory(self, src: str, tgt: str, traj_type: str = "") -> RelationshipTrajectory:
        k = (src, tgt)
        if k not in self._trajectories:
            self._trajectories[k] = RelationshipTrajectory(src, tgt, traj_type or "")
        return self._trajectories[k]

    def evaluate_stage(self, dims: Dict[str, float]) -> str:
        best = "stranger"
        for stage, thresholds in STAGE_THRESHOLDS[1:]:
            if all(dims.get(d, 5.0) >= lo and dims.get(d, 5.0) <= hi for d, (lo, hi) in thresholds.items()):
                best = stage
        return best

    def evaluate_evolution(self, src: str, tgt: str, dims: Dict[str, float],
                           chapter: int, events: Optional[List[dict]] = None) -> Dict[str, Any]:
        new_stage = self.evaluate_stage(dims)
        traj = self.get_or_create_trajectory(src, tgt)
        if new_stage == traj.current_stage:
            return {"evolved": False, "current_stage": new_stage}

        valid = EVOLUTION_PATHS.get(traj.current_stage, [])
        if new_stage not in valid:
            return {"evolved": False, "current_stage": traj.current_stage,
                    "reason": f"skip from {traj.current_stage} to {new_stage} invalid"}

        trigger = "dimension_threshold"
        if events:
            for ev in events:
                if ev.get("event_type","") in ("RELATIONSHIP_CHANGE","EMOTIONAL_SHIFT","GROWTH_MILESTONE"):
                    trigger = ev.get("description", ev.get("summary", ev.get("event_type","")))
                    break

        traj.record_transition(new_stage, chapter, trigger, dims)
        return {"evolved": True, "from_stage": traj.stages[-1].from_stage,
                "new_stage": new_stage, "trigger": trigger,
                "prompt": self.get_evolution_prompt(src, tgt)}

    def get_evolution_prompt(self, src: str, tgt: str) -> str:
        traj = self._trajectories.get((src, tgt))
        if not traj: return ""
        lines = [f"【关系演化: {src} ↔ {tgt}】"]
        if traj.trajectory_type:
            lines.append(f"关系类型: {TRAJECTORY_LABELS.get(traj.trajectory_type, traj.trajectory_type)}")
        lines.append(f"当前阶段: {STAGE_LABELS.get(traj.current_stage, traj.current_stage)}")
        valid = EVOLUTION_PATHS.get(traj.current_stage, [])
        if valid:
            lines.append(f"可能发展: {', '.join(STAGE_LABELS.get(s, s) for s in valid)}")
        if traj.stages:
            lines.append(f"演化轨迹: {traj.get_evolution_summary()}")
        g = STAGE_GUIDANCE.get(traj.current_stage, "")
        if g: lines.append(f"写作指导: {g}")
        return "\n".join(lines)

    def to_dict(self) -> dict:
        return {f"{s}::{t}": traj.to_dict() for (s, t), traj in self._trajectories.items()}

    @classmethod
    def from_dict(cls, d: dict) -> "RelationshipEvolutionEngine":
        eng = cls()
        for k, v in d.items():
            traj = RelationshipTrajectory.from_dict(v)
            parts = k.split("::")
            if len(parts) == 2: eng._trajectories[(parts[0], parts[1])] = traj
        return eng
