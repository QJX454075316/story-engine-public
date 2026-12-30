"""
ChapterGoalEngine — V4.0 章节目标引擎.
Defines MUST/SHOULD/MUST-NOT per chapter, Priority 0 injection.
"""

from typing import Dict, List, Optional, Any
from dataclasses import dataclass, field


@dataclass
class ChapterGoal:
    chapter_id: int; objective: str = ""
    required_events: List[str] = field(default_factory=list)
    optional_events: List[str] = field(default_factory=list)
    forbidden_events: List[str] = field(default_factory=list)
    success_conditions: List[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {k:v for k,v in self.__dict__.items()}
    @classmethod
    def from_dict(cls, d: dict) -> "ChapterGoal":
        return cls(**{k:v for k,v in d.items() if k in cls.__dataclass_fields__})


class ChapterGoalEngine:
    """Per-chapter goal management: what must/can/cannot happen."""

    def __init__(self):
        self._goals: Dict[int, ChapterGoal] = {}

    def set_goal(self, ch: int, objective: str = "", required=None, optional=None,
                 forbidden=None, success=None) -> ChapterGoal:
        g = ChapterGoal(ch, objective, required or [], optional or [],
                        forbidden or [], success or [])
        self._goals[ch] = g; return g

    def get_goal(self, ch: int) -> Optional[ChapterGoal]:
        return self._goals.get(ch)

    def derive_from_context(self, ch: int, plot_stage: Optional[dict] = None,
                            foreshadow_due: Optional[list] = None,
                            conflicts: Optional[list] = None) -> ChapterGoal:
        req, opt, forbid = [], [], []
        if plot_stage:
            req.extend(plot_stage.get("required_events", []))
            forbid.extend(plot_stage.get("forbidden_events", []))
        if foreshadow_due:
            for f in foreshadow_due:
                opt.append(f"暗示伏笔:{f.get('content','')[:50]}")
        if conflicts:
            for c in conflicts[:2]:
                req.append(f"推进冲突:{c.get('title','')}")
        return self.set_goal(ch, objective=plot_stage.get("objective","") if plot_stage else "",
                             required=req, optional=opt, forbidden=forbid)

    def build_context(self, ch: int) -> str:
        g = self._goals.get(ch)
        if not g: return ""
        lines = [f"【本章目标 — 第{ch}章必须完成】"]
        if g.objective: lines.append(f"目标: {g.objective}")
        if g.required_events:
            lines.append("必须发生:"); lines.extend(f"  ✓ {e}" for e in g.required_events)
        if g.forbidden_events:
            lines.append("禁止发生:"); lines.extend(f"  ✗ {e}" for e in g.forbidden_events)
        if g.optional_events:
            lines.append("可选:"); lines.extend(f"  ○ {e}" for e in g.optional_events[:3])
        if g.success_conditions:
            lines.append("成功标准:"); lines.extend(f"  → {c}" for c in g.success_conditions)
        return "\n".join(lines)

    def check_completion(self, ch: int, events: List[dict]) -> dict:
        g = self._goals.get(ch)
        if not g: return {"completed":True,"reason":"no goals"}
        txt = " ".join(e.get("description",e.get("summary","")) for e in events)
        met = sum(1 for r in g.required_events if r in txt)
        bad = [f for f in g.forbidden_events if f in txt]
        return {"completed": met >= len(g.required_events) if g.required_events else True,
                "met": met, "total": len(g.required_events),
                "forbidden": bad, "passed": not bad}

    def to_dict(self) -> dict:
        return {str(k):v.to_dict() for k,v in self._goals.items()}
    @classmethod
    def from_dict(cls, d: dict) -> "ChapterGoalEngine":
        eng = cls()
        for k,v in d.items(): eng._goals[int(k)] = ChapterGoal.from_dict(v)
        return eng
