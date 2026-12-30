"""
PlotArcEngine — V3.2 主线弧线引擎.
Manages main story arc lifecycle with stage-based progression,
ensuring every chapter advances the main plot.
"""

from typing import Dict, List, Optional, Any
from dataclasses import dataclass, field


@dataclass
class PlotArcStage:
    order: int; name: str; objective: str = ""
    required_events: List[str] = field(default_factory=list)
    forbidden_events: List[str] = field(default_factory=list)
    recommended_conflicts: List[str] = field(default_factory=list)
    completed: bool = False; completed_chapter: int = 0

    def to_dict(self) -> dict:
        return {"order":self.order,"name":self.name,"objective":self.objective,
                "required_events":self.required_events,
                "forbidden_events":self.forbidden_events,
                "recommended_conflicts":self.recommended_conflicts,
                "completed":self.completed,"completed_chapter":self.completed_chapter}
    @classmethod
    def from_dict(cls, d: dict) -> "PlotArcStage":
        return cls(d.get("order",0), d.get("name",""), d.get("objective",""),
                   d.get("required_events",[]), d.get("forbidden_events",[]),
                   d.get("recommended_conflicts",[]),
                   d.get("completed",False), d.get("completed_chapter",0))


@dataclass
class PlotArc:
    id: str; name: str; arc_type: str = "main_quest"
    current_stage: int = 0; total_stages: int = 0
    stages: List[PlotArcStage] = field(default_factory=list)
    progress: float = 0.0; priority: int = 5
    status: str = "active"
    # V4.0
    completion_rate: float = 0.0
    expected_chapters: int = 80
    risk_level: str = "normal"  # normal / slow / fast

    def __post_init__(self):
        if self.stages and not self.total_stages:
            self.total_stages = len(self.stages)

    @property
    def current_stage_obj(self) -> Optional[PlotArcStage]:
        if 0 <= self.current_stage < len(self.stages):
            return self.stages[self.current_stage]
        return None

    @property
    def next_stage(self) -> Optional[PlotArcStage]:
        if self.current_stage + 1 < len(self.stages):
            return self.stages[self.current_stage + 1]
        return None

    def to_dict(self) -> dict:
        return {"id":self.id,"name":self.name,"arc_type":self.arc_type,
                "current_stage":self.current_stage,"total_stages":self.total_stages,
                "stages":[s.to_dict() for s in self.stages],
                "progress":self.progress,"priority":self.priority,"status":self.status}
    @classmethod
    def from_dict(cls, d: dict) -> "PlotArc":
        return cls(d.get("id",""), d.get("name",""), d.get("arc_type","main_quest"),
                   d.get("current_stage",0), d.get("total_stages",0),
                   [PlotArcStage.from_dict(s) for s in d.get("stages",[])],
                   d.get("progress",0.0), d.get("priority",5), d.get("status","active"))


class PlotArcEngine:
    """Manages main story arc lifecycle, stage progression, and prompt injection."""

    def __init__(self):
        self._arcs: Dict[str, PlotArc] = {}

    def create_arc(self, arc_id: str, name: str, stages: List[Dict[str, Any]],
                   arc_type: str = "main_quest", priority: int = 5) -> PlotArc:
        objs = [PlotArcStage(order=i, name=s["name"], objective=s.get("objective",""),
                required_events=s.get("required_events",[]),
                forbidden_events=s.get("forbidden_events",[]),
                recommended_conflicts=s.get("recommended_conflicts",[]))
                for i, s in enumerate(stages)]
        arc = PlotArc(id=arc_id, name=name, arc_type=arc_type, stages=objs,
                      total_stages=len(objs), current_stage=0, priority=priority)
        self._arcs[arc_id] = arc
        return arc

    def get_arc(self, arc_id: str) -> Optional[PlotArc]:
        return self._arcs.get(arc_id)

    def get_active_arcs(self) -> List[PlotArc]:
        return [a for a in self._arcs.values() if a.status == "active"]

    def advance_stage(self, arc: PlotArc, chapter: int) -> Optional[PlotArcStage]:
        cur = arc.current_stage_obj
        if cur and not cur.completed:
            cur.completed = True; cur.completed_chapter = chapter
        if arc.current_stage + 1 < arc.total_stages:
            arc.current_stage += 1
            arc.progress = min(1.0, arc.current_stage / max(1, arc.total_stages - 1))
            return arc.current_stage_obj
        arc.status = "completed"; arc.progress = 1.0
        return None

    def check_stage_completion(self, arc: PlotArc, chapter: int,
                               events: List[dict]) -> Dict[str, Any]:
        cur = arc.current_stage_obj
        if not cur: return {"completed": True, "reason": "no current stage"}
        ev_types = {e.get("event_type", e.get("type","")) for e in events}
        ev_text = " ".join(e.get("description", e.get("summary","")) for e in events)
        required = len(cur.required_events)
        met = sum(1 for r in cur.required_events if r in ev_text or r in ev_types)
        return {"completed": required > 0 and met >= required,
                "met": met, "required": required, "stage_name": cur.name,
                "forbidden_triggered": [f for f in cur.forbidden_events if f in ev_text]}

    def build_context(self, arc: PlotArc) -> str:
        cur = arc.current_stage_obj
        if not cur: return ""
        lines = [f"【主线推进 — 本章必须推进以下剧情】"]
        lines.append(f"主线: {arc.name} (进度: {arc.progress:.0%})")
        lines.append(f"当前阶段({arc.current_stage+1}/{arc.total_stages}): {cur.name}")
        lines.append(f"阶段目标: {cur.objective}")
        if cur.required_events:
            lines.append(f"必须事件: {', '.join(cur.required_events)}")
        if cur.forbidden_events:
            lines.append(f"禁止事件: {', '.join(cur.forbidden_events)}")
        if cur.recommended_conflicts:
            lines.append(f"推荐冲突: {', '.join(cur.recommended_conflicts)}")
        nxt = arc.next_stage
        if nxt: lines.append(f"下一阶段预告: {nxt.name} — {nxt.objective[:60]}")
        return "\n".join(lines)

    def build_all_context(self) -> str:
        parts = [self.build_context(a) for a in self._arcs.values() if a.status == "active"]
        return "\n\n".join(parts) if parts else ""

    def analyze_pacing(self, arc: PlotArc) -> Dict[str, Any]:
        issues = []
        cur = arc.current_stage_obj
        if cur and cur.completed_chapter == 0 and arc.current_stage > 2:
            issues.append(f"阶段 {cur.name} 可能停滞过久")
        done = sum(1 for s in arc.stages if s.completed)
        if done == 0 and arc.current_stage == 0:
            issues.append("主线尚未开始推进")
        return {"arc_name":arc.name,"progress":arc.progress,
                "stage":f"{arc.current_stage+1}/{arc.total_stages}",
                "status":arc.status,"issues":issues,
                "health":"good" if not issues else "warning"}

    def to_dict(self) -> dict:
        return {aid: a.to_dict() for aid, a in self._arcs.items()}

    @classmethod
    def from_dict(cls, d: dict) -> "PlotArcEngine":
        eng = cls()
        for aid, ad in d.items():
            eng._arcs[aid] = PlotArc.from_dict(ad)
        return eng
