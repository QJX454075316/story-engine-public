"""
Conflict Engine — runtime conflict detection, escalation, and resolution.
Drives dramatic tension through opposing character goals.
"""

import json
from typing import Dict, List, Optional, Callable, Any
from dataclasses import dataclass, field
from datetime import datetime

from .character.character_goals import GoalManager, CharacterGoal, GoalStatus


# ============================================================
# Conflict status state machine
# ============================================================

CONFLICT_STATUSES = ["latent", "escalating", "active", "climax", "resolving", "resolved"]

CONFLICT_TRANSITIONS = {
    "latent": {"escalating", "active", "resolved"},
    "escalating": {"active", "resolved"},
    "active": {"climax", "resolving", "resolved"},
    "climax": {"resolving", "resolved"},
    "resolving": {"resolved"},
    "resolved": set(),
}

RESOLUTION_TYPES = [
    "compromise", "victory_a", "victory_b", "mutual_destruction",
    "third_party_intervention", "transformation",
]


# ============================================================
# Dataclass
# ============================================================

@dataclass
class ActiveConflict:
    """A runtime conflict between characters driven by opposing goals."""
    id: str
    work_id: str
    conflict_type: str                        # From ConflictType enum
    title: str
    description: str = ""
    participant_ids: List[str] = field(default_factory=list)
    goal_ids: List[str] = field(default_factory=list)
    status: str = "latent"
    # V4.0
    pressure: float = 0.0
    expected_climax_chapter: int = 0
    resolution_options: List[str] = field(default_factory=list)
    escalation_level: int = 1
    stakes: str = ""
    origin_event: str = ""
    events: List[dict] = field(default_factory=list)
    tension_contribution: int = 0
    resolution_summary: str = ""
    template_used: str = ""
    created_at: str = ""
    updated_at: str = ""
    resolved_at: Optional[str] = None

    def to_dict(self) -> dict:
        return {
            "id": self.id, "work_id": self.work_id, "conflict_type": self.conflict_type,
            "title": self.title, "description": self.description,
            "participant_ids": self.participant_ids, "goal_ids": self.goal_ids,
            "status": self.status, "escalation_level": self.escalation_level,
            "stakes": self.stakes, "origin_event": self.origin_event,
            "events": self.events, "tension_contribution": self.tension_contribution,
            "resolution_summary": self.resolution_summary,
            "template_used": self.template_used,
            "created_at": self.created_at, "updated_at": self.updated_at,
            "resolved_at": self.resolved_at,
        }

    @classmethod
    def from_dict(cls, d: dict) -> "ActiveConflict":
        return cls(
            id=d.get("id", ""), work_id=d.get("work_id", ""),
            conflict_type=d.get("conflict_type", "relationship"),
            title=d.get("title", ""), description=d.get("description", ""),
            participant_ids=d.get("participant_ids", []),
            goal_ids=d.get("goal_ids", []),
            status=d.get("status", "latent"),
            escalation_level=d.get("escalation_level", 1),
            stakes=d.get("stakes", ""), origin_event=d.get("origin_event", ""),
            events=d.get("events", []),
            tension_contribution=d.get("tension_contribution", 0),
            resolution_summary=d.get("resolution_summary", ""),
            template_used=d.get("template_used", ""),
            created_at=d.get("created_at", ""), updated_at=d.get("updated_at", ""),
            resolved_at=d.get("resolved_at"),
        )

    def is_active(self) -> bool:
        return self.status in ("escalating", "active", "climax")

    def is_resolved(self) -> bool:
        return self.status == "resolved"


# ============================================================
# ConflictManager
# ============================================================

class ConflictManager:
    """
    Detects, escalates, and resolves conflicts driven by character goals.
    Bridges the existing ConflictType enum and CONFLICT_TEMPLATES with runtime state.
    """

    def __init__(self, db, goal_manager: GoalManager,
                 llm_fn: Optional[Callable] = None):
        """
        Args:
            db: WorldStateDB instance
            goal_manager: GoalManager instance
            llm_fn: optional callable(system, user) -> str
        """
        self.db = db
        self.goal_manager = goal_manager
        self.llm_fn = llm_fn

    # ================================================================
    # CRUD
    # ================================================================

    def create_conflict(self, work_id: str, conflict_type: str, title: str,
                        description: str = "", participant_ids: Optional[List[str]] = None,
                        goal_ids: Optional[List[str]] = None, stakes: str = "",
                        origin_event: str = "", template_used: str = "",
                        tension_contribution: int = 0) -> ActiveConflict:
        cid = self.db.create_conflict(
            work_id=work_id, conflict_type=conflict_type, title=title,
            description=description, participant_ids=participant_ids or [],
            goal_ids=goal_ids or [], stakes=stakes, origin_event=origin_event,
            template_used=template_used, tension_contribution=tension_contribution,
        )
        return self.get_conflict(cid)

    def get_conflict(self, conflict_id: str) -> Optional[ActiveConflict]:
        d = self.db.get_conflict(conflict_id)
        return ActiveConflict.from_dict(d) if d else None

    def get_active_conflicts(self, work_id: str,
                             character_id: Optional[str] = None) -> List[ActiveConflict]:
        conflicts = self.db.get_active_conflicts(work_id, character_id=character_id)
        return [ActiveConflict.from_dict(c) for c in conflicts]

    def get_all_conflicts(self, work_id: str, status: Optional[str] = None) -> List[ActiveConflict]:
        conflicts = self.db.get_active_conflicts(work_id, status=status)
        return [ActiveConflict.from_dict(c) for c in conflicts]

    def update_conflict(self, conflict_id: str, **kwargs) -> bool:
        return self.db.update_conflict(conflict_id, **kwargs)

    def delete_conflict(self, conflict_id: str) -> bool:
        return self.db.delete_conflict(conflict_id)

    # ================================================================
    # Status transitions
    # ================================================================

    def _transition_status(self, conflict_id: str, new_status: str) -> bool:
        conflict = self.get_conflict(conflict_id)
        if not conflict:
            return False
        valid = CONFLICT_TRANSITIONS.get(conflict.status, set())
        if new_status not in valid:
            return False
        updates: Dict[str, Any] = {"status": new_status}
        if new_status == "resolved":
            updates["resolved_at"] = datetime.now().isoformat()
        return self.db.update_conflict(conflict_id, **updates)

    # ================================================================
    # Escalation / De-escalation
    # ================================================================

    def escalate(self, conflict_id: str, delta: int = 1, event: Optional[str] = None) -> Optional[ActiveConflict]:
        conflict = self.get_conflict(conflict_id)
        if not conflict:
            return None
        new_level = min(10, conflict.escalation_level + delta)
        updates = {"escalation_level": new_level}

        # Status transitions based on level
        if conflict.status == "latent" and new_level >= 3:
            updates["status"] = "escalating"
        elif conflict.status == "escalating" and new_level >= 6:
            updates["status"] = "active"
        elif conflict.status == "active" and new_level >= 8:
            updates["status"] = "climax"

        # Tension contribution scales with level
        updates["tension_contribution"] = new_level * 5

        if event:
            self.add_conflict_event(conflict_id, "escalation", event)

        self.db.update_conflict(conflict_id, **updates)
        return self.get_conflict(conflict_id)

    def de_escalate(self, conflict_id: str, delta: int = 1,
                    event: Optional[str] = None) -> Optional[ActiveConflict]:
        conflict = self.get_conflict(conflict_id)
        if not conflict:
            return None
        new_level = max(1, conflict.escalation_level - delta)
        updates = {"escalation_level": new_level}

        if conflict.status == "climax" and new_level < 8:
            updates["status"] = "resolving"
        elif conflict.status == "active" and new_level < 5:
            updates["status"] = "escalating"
        elif conflict.status == "resolving" and new_level <= 2:
            updates["status"] = "resolved"
            updates["resolved_at"] = datetime.now().isoformat()

        updates["tension_contribution"] = new_level * 5

        if event:
            self.add_conflict_event(conflict_id, "de_escalation", event)

        self.db.update_conflict(conflict_id, **updates)
        return self.get_conflict(conflict_id)

    def resolve(self, conflict_id: str, resolution_type: str,
                summary: str) -> Optional[ActiveConflict]:
        if resolution_type not in RESOLUTION_TYPES:
            return None
        now = datetime.now().isoformat()
        updates = {
            "status": "resolved", "resolved_at": now,
            "resolution_summary": summary, "escalation_level": 1,
            "tension_contribution": 0,
        }
        self.db.update_conflict(conflict_id, **updates)
        self.add_conflict_event(conflict_id, "resolution",
                                f"冲突解决({resolution_type}): {summary}")
        return self.get_conflict(conflict_id)

    # ================================================================
    # Conflict detection
    # ================================================================

    def detect_conflicts(self, work_id: str) -> List[dict]:
        """
        Scan all characters' active goals and find opposing pairs.
        Returns list of candidate conflict specs for review/creation.
        """
        all_goals = self.goal_manager.get_all_work_goals(work_id)
        if not all_goals:
            return []

        active_goals = [g for g in all_goals if g.status == GoalStatus.ACTIVE.value]
        if len(active_goals) < 2:
            return []

        candidates = []
        checked_pairs = set()

        for i, ga in enumerate(active_goals):
            for gb in active_goals[i + 1:]:
                if ga.character_id == gb.character_id:
                    continue
                pair_key = tuple(sorted([ga.character_id, gb.character_id]))
                if pair_key in checked_pairs:
                    continue
                checked_pairs.add(pair_key)

                pairs_detail = self.goal_manager.get_conflicting_goal_pairs(
                    work_id, ga.character_id, gb.character_id
                )
                for pair in pairs_detail:
                    if pair["conflict_score"] > 0.4:
                        candidates.append({
                            "character_a": ga.character_id,
                            "character_b": gb.character_id,
                            "goal_a": pair["goal_a"],
                            "goal_b": pair["goal_b"],
                            "conflict_score": pair["conflict_score"],
                            "reason": pair["reason"],
                            "suggested_type": self._infer_conflict_type(ga, gb),
                        })

        return sorted(candidates, key=lambda x: x["conflict_score"], reverse=True)

    def detect_and_create_conflicts(self, work_id: str) -> List[ActiveConflict]:
        """Detect conflicts and auto-create the high-confidence ones."""
        candidates = self.detect_conflicts(work_id)
        created = []
        for c in candidates:
            if c["conflict_score"] < 0.5:
                continue
            # Check if a conflict already exists between these characters with same goals
            existing = self.get_active_conflicts(work_id)
            already_exists = any(
                set(c["character_a"]) & set(e.participant_ids) and
                set(c["character_b"]) & set(e.participant_ids)
                for e in existing
            )
            if already_exists:
                continue

            conflict = self.create_conflict(
                work_id=work_id,
                conflict_type=c["suggested_type"],
                title=f"{c['character_a']} vs {c['character_b']}: {c['goal_a']['title'][:20]}",
                description=c["reason"],
                participant_ids=[c["character_a"], c["character_b"]],
                goal_ids=[c["goal_a"]["id"], c["goal_b"]["id"]],
                stakes=f"{c['goal_a']['title']} / {c['goal_b']['title']}",
                origin_event=f"目标冲突: {c['reason']}",
                tension_contribution=int(c["conflict_score"] * 30),
            )
            created.append(conflict)
        return created

    def _infer_conflict_type(self, ga: CharacterGoal, gb: CharacterGoal) -> str:
        text = ga.title + ga.description + gb.title + gb.description
        keywords = {
            "resource": ["资源", "夺取", "获得", "宝物", "财富", "抢夺", "争夺"],
            "power_gap": ["实力", "修炼", "提升", "击败", "打败", "战胜"],
            "revenge": ["复仇", "报仇", "仇恨", "恩怨"],
            "secret": ["秘密", "真相", "隐藏", "揭露", "隐瞒"],
            "relationship": ["关系", "感情", "信任", "背叛", "友情", "爱情"],
            "ideology": ["理念", "信念", "正义", "道义", "信仰"],
            "survival": ["生存", "活命", "危机", "绝境", "逃"],
            "competition": ["竞争", "比赛", "比试", "争夺", "胜出"],
        }
        for ctype, kws in keywords.items():
            for kw in kws:
                if kw in text:
                    return ctype
        return "relationship"

    # ================================================================
    # Event logging
    # ================================================================

    def add_conflict_event(self, conflict_id: str, event_type: str,
                           description: str) -> None:
        conflict = self.get_conflict(conflict_id)
        if not conflict:
            return
        events = list(conflict.events)
        events.append({
            "timestamp": datetime.now().isoformat(),
            "type": event_type,
            "description": description,
        })
        self.db.update_conflict(conflict_id, events=events)

    # ================================================================
    # Auto-escalation trigger check
    # ================================================================

    def check_escalation_triggers(self, work_id: str,
                                  story_state=None) -> List[ActiveConflict]:
        """Check all active conflicts and auto-escalate if conditions warrant."""
        active = self.get_active_conflicts(work_id)
        escalated = []

        for conflict in active:
            if conflict.is_resolved():
                continue
            should_escalate = False
            delta = 0

            # Trigger: story tension is high and conflict is latent
            if story_state:
                tension = getattr(story_state, "tension", 50)
                if tension > 70 and conflict.status == "latent":
                    should_escalate = True
                    delta = 2
                elif tension > 80 and conflict.status == "escalating":
                    should_escalate = True
                    delta = 1
                elif tension > 90 and conflict.status in ("active", "climax"):
                    # Nearing climax, don't escalate further automatically
                    pass

            # Trigger: conflict has been dormant for too long
            if conflict.events:
                last_event = conflict.events[-1]
                last_ts = last_event.get("timestamp", "")
                if last_ts:
                    try:
                        last_time = datetime.fromisoformat(last_ts)
                        hours_since = (datetime.now() - last_time).total_seconds() / 3600
                        if hours_since > 3 and conflict.status in ("escalating", "active"):
                            should_escalate = True
                            delta = 1
                    except (ValueError, TypeError):
                        pass

            if should_escalate and delta > 0:
                result = self.escalate(conflict.id, delta=delta,
                                       event="自动升级: 触发条件满足")
                if result:
                    escalated.append(result)

        return escalated

    # ================================================================
    # Narrative formatting
    # ================================================================

    def get_conflict_narrative(self, conflict_id: str) -> str:
        conflict = self.get_conflict(conflict_id)
        if not conflict:
            return "冲突不存在"

        lines = [
            f"【冲突】{conflict.title}",
            f"类型: {conflict.conflict_type} | 状态: {conflict.status} | 升级等级: {conflict.escalation_level}/10",
            f"参与角色: {', '.join(conflict.participant_ids)}",
            f"利害关系: {conflict.stakes or '未指定'}",
        ]

        if conflict.events:
            lines.append("\n事件时间线:")
            for e in conflict.events[-8:]:
                ts = e.get("timestamp", "")[:16]
                et = e.get("type", "")
                desc = e.get("description", "")[:100]
                lines.append(f"  [{ts}] [{et}] {desc}")

        if conflict.resolution_summary:
            lines.append(f"\n解决: {conflict.resolution_summary}")

        return "\n".join(lines)

    def get_all_conflicts_narrative(self, work_id: str) -> str:
        conflicts = self.get_active_conflicts(work_id)
        if not conflicts:
            return "当前无活跃冲突"

        lines = ["【当前冲突状况】"]
        for c in conflicts:
            tension_bar = "█" * c.escalation_level + "░" * (10 - c.escalation_level)
            lines.append(
                f"  - {c.title} [{c.status}] [{tension_bar}] {c.escalation_level}/10"
            )
        return "\n".join(lines)

    # ================================================================
    # Tension integration
    # ================================================================

    def get_total_tension_contribution(self, work_id: str) -> int:
        """Sum of tension contributions from all active conflicts."""
        active = self.get_active_conflicts(work_id)
        return sum(c.tension_contribution for c in active if c.is_active())

    # V3.2: WriterAgent prompt injection
    def build_context(self, work_id: str) -> str:
        conflicts = self.get_active_conflicts(work_id)
        if not conflicts: return ""
        lines = ["【活跃冲突 — 本章必须涉及以下冲突】"]
        for c in conflicts:
            if not c.is_active(): continue
            lines.append(f"冲突: {c.title} ({c.conflict_type})")
            lines.append(f"  状态: {c.status} | 升级: {c.escalation_level}/10")
            if c.participant_ids:
                lines.append(f"  参与: {', '.join(c.participant_ids[:4])}")
            if c.stakes: lines.append(f"  赌注: {c.stakes[:100]}")
            pressure = self._get_escalation_pressure(c)
            if pressure > 0.5:
                lines.append(f"  ⚠ 升级压力: {pressure:.0%} — 建议安排推进场景")
        return "\n".join(lines)

    def get_active_for_chapter(self, work_id: str,
                               chars: Optional[List[str]] = None) -> List[Dict[str, Any]]:
        conflicts = self.get_active_conflicts(work_id)
        if chars:
            conflicts = [c for c in conflicts if any(p in c.participant_ids for p in chars)]
        return [{"id":c.id,"title":c.title,"type":c.conflict_type,"status":c.status,
                 "escalation":c.escalation_level,"stakes":c.stakes,"participants":c.participant_ids}
                for c in conflicts if c.is_active()]

    def suggest_conflict_for_stage(self, stage: Dict[str, Any]) -> List[Dict[str, Any]]:
        recs = stage.get("recommended_conflicts", [])
        return [{"type":t,"desc":f"推荐冲突: {t}","usage":"在本章场景中引入此冲突"}
                for t in recs]

    def _get_escalation_pressure(self, conflict: Any) -> float:
        lv = conflict.escalation_level; st = conflict.status
        return {"latent": 0.8 if lv >= 2 else 0.3,
                "escalating": 0.7 if lv >= 5 else 0.5,
                "active": 0.6 if lv >= 7 else 0.4}.get(st, 0.2)
