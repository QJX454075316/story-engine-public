"""
Character Goal System — structured goal management for autonomous characters.
Provides hierarchical goals with decomposition, progress tracking, and state machine.
"""

import json
from enum import Enum
from typing import Dict, List, Optional, Callable, Any
from dataclasses import dataclass, field
from datetime import datetime
from ..core.logger import get_logger as _get_logger
_logger = _get_logger("character.character_goals")



# ============================================================
# Enums
# ============================================================

class GoalStatus(str, Enum):
    PENDING = "pending"
    ACTIVE = "active"
    COMPLETED = "completed"
    FAILED = "failed"
    ABANDONED = "abandoned"
    BLOCKED = "blocked"


class GoalPriority(int, Enum):
    CRITICAL = 0
    HIGH = 1
    NORMAL = 2
    LOW = 3


class GoalCategory(str, Enum):
    SHORT_TERM = "short_term"
    LONG_TERM = "long_term"
    LIFELONG = "lifelong"


# State machine: valid transitions
VALID_TRANSITIONS = {
    GoalStatus.PENDING: {GoalStatus.ACTIVE, GoalStatus.ABANDONED},
    GoalStatus.ACTIVE: {GoalStatus.COMPLETED, GoalStatus.FAILED, GoalStatus.BLOCKED, GoalStatus.ABANDONED},
    GoalStatus.BLOCKED: {GoalStatus.ACTIVE, GoalStatus.ABANDONED},
    GoalStatus.COMPLETED: {GoalStatus.ABANDONED},
    GoalStatus.FAILED: {GoalStatus.PENDING, GoalStatus.ABANDONED},
    GoalStatus.ABANDONED: set(),
}

# Role-based priority labels
PRIORITY_LABELS = {
    GoalPriority.CRITICAL: "生死攸关",
    GoalPriority.HIGH: "重要",
    GoalPriority.NORMAL: "普通",
    GoalPriority.LOW: "次要",
}


# ============================================================
# Dataclass
# ============================================================

@dataclass
class CharacterGoal:
    """A structured goal for a character."""
    id: str
    work_id: str
    character_id: str
    title: str
    description: str = ""
    status: str = GoalStatus.PENDING.value
    priority: int = GoalPriority.NORMAL.value
    category: str = GoalCategory.SHORT_TERM.value
    progress: float = 0.0
    parent_goal_id: Optional[str] = None
    sub_goal_ids: List[str] = field(default_factory=list)
    blocking_goal_ids: List[str] = field(default_factory=list)
    milestones: List[dict] = field(default_factory=list)
    motivation: str = ""
    deadline: Optional[str] = None
    source: str = "user"
    created_at: str = ""
    updated_at: str = ""
    completed_at: Optional[str] = None

    def to_dict(self) -> dict:
        return {
            "id": self.id, "work_id": self.work_id, "character_id": self.character_id,
            "title": self.title, "description": self.description, "status": self.status,
            "priority": self.priority, "category": self.category, "progress": self.progress,
            "parent_goal_id": self.parent_goal_id, "sub_goal_ids": self.sub_goal_ids,
            "blocking_goal_ids": self.blocking_goal_ids, "milestones": self.milestones,
            "motivation": self.motivation, "deadline": self.deadline, "source": self.source,
            "created_at": self.created_at, "updated_at": self.updated_at,
            "completed_at": self.completed_at,
        }

    @classmethod
    def from_dict(cls, d: dict) -> "CharacterGoal":
        return cls(
            id=d.get("id", ""), work_id=d.get("work_id", ""),
            character_id=d.get("character_id", ""),
            title=d.get("title", ""), description=d.get("description", ""),
            status=d.get("status", "pending"), priority=d.get("priority", 2),
            category=d.get("category", "short_term"), progress=d.get("progress", 0.0),
            parent_goal_id=d.get("parent_goal_id"),
            sub_goal_ids=d.get("sub_goal_ids", []),
            blocking_goal_ids=d.get("blocking_goal_ids", []),
            milestones=d.get("milestones", []),
            motivation=d.get("motivation", ""), deadline=d.get("deadline"),
            source=d.get("source", "user"), created_at=d.get("created_at", ""),
            updated_at=d.get("updated_at", ""), completed_at=d.get("completed_at"),
        )

    def progress_display(self) -> str:
        pct = int(self.progress * 100)
        bar = "█" * (pct // 10) + "░" * (10 - pct // 10)
        return f"[{bar}] {pct}%"

    def is_blocked(self) -> bool:
        return self.status == GoalStatus.BLOCKED.value

    def is_active(self) -> bool:
        return self.status == GoalStatus.ACTIVE.value

    def is_completed(self) -> bool:
        return self.status == GoalStatus.COMPLETED.value


# ============================================================
# GoalManager
# ============================================================

class GoalManager:
    """
    Manages character goals with decomposition, progress tracking,
    and conflict detection between characters' goals.
    """

    def __init__(self, db, llm_fn: Optional[Callable] = None):
        """
        Args:
            db: WorldStateDB instance
            llm_fn: optional callable(system, user) -> str for LLM-assisted operations
        """
        self.db = db
        self.llm_fn = llm_fn

    # ================================================================
    # CRUD
    # ================================================================

    def create_goal(self, work_id: str, character_id: str, title: str,
                    description: str = "", priority: int = GoalPriority.NORMAL.value,
                    category: str = GoalCategory.SHORT_TERM.value,
                    motivation: str = "", deadline: Optional[str] = None,
                    parent_goal_id: Optional[str] = None,
                    source: str = "user",
                    milestones: Optional[List[dict]] = None) -> CharacterGoal:
        gid = self.db.create_goal(
            work_id=work_id, character_id=character_id, title=title,
            description=description, priority=priority, category=category,
            motivation=motivation, deadline=deadline, parent_goal_id=parent_goal_id,
            source=source, milestones=milestones,
        )
        return self.get_goal(gid)

    def get_goal(self, goal_id: str) -> Optional[CharacterGoal]:
        d = self.db.get_goal(goal_id)
        return CharacterGoal.from_dict(d) if d else None

    def get_character_goals(self, work_id: str, character_id: str) -> List[CharacterGoal]:
        return [CharacterGoal.from_dict(d) for d in self.db.get_character_goals(work_id, character_id)]

    def get_active_goals(self, work_id: str, character_id: str) -> List[CharacterGoal]:
        return [CharacterGoal.from_dict(d)
                for d in self.db.get_character_goals(work_id, character_id, status=GoalStatus.ACTIVE.value)]

    def get_all_work_goals(self, work_id: str, status: Optional[str] = None) -> List[CharacterGoal]:
        return [CharacterGoal.from_dict(d) for d in self.db.get_all_work_goals(work_id, status)]

    def update_goal(self, goal_id: str, **kwargs) -> bool:
        return self.db.update_goal(goal_id, **kwargs)

    def delete_goal(self, goal_id: str) -> bool:
        goal = self.get_goal(goal_id)
        if goal and goal.parent_goal_id:
            parent = self.get_goal(goal.parent_goal_id)
            if parent:
                new_subs = [s for s in parent.sub_goal_ids if s != goal_id]
                self.db.update_goal(parent.id, sub_goal_ids=new_subs)
        return self.db.delete_goal(goal_id)

    # ================================================================
    # State transitions
    # ================================================================

    def transition_status(self, goal_id: str, new_status: str) -> bool:
        goal = self.get_goal(goal_id)
        if not goal:
            return False
        old = GoalStatus(goal.status)
        new = GoalStatus(new_status)
        if new not in VALID_TRANSITIONS.get(old, set()):
            _logger.info(f"Invalid transition: {old.value} -> {new.value}")
            return False
        updates = {"status": new.value}
        if new == GoalStatus.COMPLETED:
            updates["completed_at"] = datetime.now().isoformat()
            updates["progress"] = 1.0
        elif new == GoalStatus.ACTIVE and old == GoalStatus.PENDING:
            updates["progress"] = 0.0
        elif new == GoalStatus.FAILED:
            updates["completed_at"] = datetime.now().isoformat()
        return self.db.update_goal(goal_id, **updates)

    # ================================================================
    # Progress tracking
    # ================================================================

    def update_progress(self, goal_id: str, delta: float,
                        event: Optional[str] = None) -> Optional[CharacterGoal]:
        goal = self.get_goal(goal_id)
        if not goal or goal.status != GoalStatus.ACTIVE.value:
            return None
        new_progress = min(1.0, max(0.0, goal.progress + delta))
        updates: Dict[str, Any] = {"progress": new_progress}

        # Update milestone progress if event provided
        if event and goal.milestones:
            for i, ms in enumerate(goal.milestones):
                if not ms.get("completed") and self._event_matches_milestone(event, ms):
                    goal.milestones[i]["completed"] = True
            updates["milestones"] = goal.milestones

        self.db.update_goal(goal_id, **updates)

        # Auto-complete
        if new_progress >= 1.0:
            self.transition_status(goal_id, GoalStatus.COMPLETED.value)
            # Auto-activate next sub-goal
            if goal.sub_goal_ids:
                for sgid in goal.sub_goal_ids:
                    sg = self.get_goal(sgid)
                    if sg and sg.status == GoalStatus.PENDING.value:
                        self.transition_status(sgid, GoalStatus.ACTIVE.value)
                        break

        # Check blocking — unblock children
        if goal.sub_goal_ids:
            for sgid in goal.sub_goal_ids:
                sg = self.get_goal(sgid)
                if sg and sg.status == GoalStatus.BLOCKED.value:
                    all_blockers_done = all(
                        self.get_goal(bgid) and self.get_goal(bgid).status == GoalStatus.COMPLETED.value
                        for bgid in sg.blocking_goal_ids
                    )
                    if all_blockers_done:
                        self.transition_status(sgid, GoalStatus.ACTIVE.value)

        return self.get_goal(goal_id)

    def _event_matches_milestone(self, event: str, milestone: dict) -> bool:
        desc = milestone.get("description", "")
        if not desc:
            return False
        # Simple keyword overlap
        event_words = set(event)
        ms_words = set(desc)
        overlap = len(event_words & ms_words)
        return overlap >= min(len(event_words), len(ms_words)) * 0.3

    # ================================================================
    # Decomposition (LLM-assisted)
    # ================================================================

    def decompose_goal(self, goal_id: str, character_profile: Optional[str] = None) -> List[CharacterGoal]:
        goal = self.get_goal(goal_id)
        if not goal:
            return []
        if not self.llm_fn:
            return self._rule_based_decompose(goal)

        system = "你是角色目标规划师。将角色的目标分解为3-5个具体的子目标。"
        user = f"""角色档案：{character_profile or '未知'}
目标：{goal.title}
描述：{goal.description}
动机：{goal.motivation}

请将这个目标分解为3-5个子目标（按顺序排列），每个子目标应该是一个具体的、可执行的小步骤。
只返回JSON数组，每个元素包含：title, description, motivation（可选）。
格式：[{{"title": "...", "description": "...", "motivation": "..."}}]"""

        try:
            response = self.llm_fn(system, user)
            data = self._extract_json(response)
            if isinstance(data, list) and len(data) > 0:
                sub_goals = []
                for i, item in enumerate(data):
                    sg = self.create_goal(
                        work_id=goal.work_id, character_id=goal.character_id,
                        title=item.get("title", f"子目标{i+1}"),
                        description=item.get("description", ""),
                        priority=goal.priority, category=GoalCategory.SHORT_TERM.value,
                        motivation=item.get("motivation", ""),
                        parent_goal_id=goal.id, source="llm_suggested",
                    )
                    sub_goals.append(sg)
                # Update parent with sub-goal IDs
                sub_ids = [sg.id for sg in sub_goals]
                self.db.update_goal(goal_id, sub_goal_ids=sub_ids)
                # Activate first sub-goal
                if sub_goals:
                    self.transition_status(sub_goals[0].id, GoalStatus.ACTIVE.value)
                return sub_goals
        except Exception as e:
            _logger.error(f"Decomposition LLM failed: {e}")

        return self._rule_based_decompose(goal)

    def _rule_based_decompose(self, goal: CharacterGoal) -> List[CharacterGoal]:
        steps = [
            {"title": f"规划{goal.title}", "description": f"制定{goal.title}的具体计划"},
            {"title": f"准备{goal.title}", "description": f"为{goal.title}收集资源和信息"},
            {"title": f"执行{goal.title}", "description": f"开始执行{goal.title}的核心步骤"},
        ]
        sub_goals = []
        for item in steps:
            sg = self.create_goal(
                work_id=goal.work_id, character_id=goal.character_id,
                title=item["title"], description=item["description"],
                priority=goal.priority, category=GoalCategory.SHORT_TERM.value,
                parent_goal_id=goal.id, source="rule_based",
            )
            sub_goals.append(sg)
        if sub_goals:
            self.db.update_goal(goal.id, sub_goal_ids=[sg.id for sg in sub_goals])
            self.transition_status(sub_goals[0].id, GoalStatus.ACTIVE.value)
        return sub_goals

    # ================================================================
    # Goal tree
    # ================================================================

    def get_goal_tree(self, goal_id: str) -> Optional[dict]:
        goal = self.get_goal(goal_id)
        if not goal:
            return None
        result = goal.to_dict()
        result["children"] = [
            self.get_goal_tree(sgid) for sgid in goal.sub_goal_ids
            if self.get_goal_tree(sgid)
        ]
        return result

    # ================================================================
    # Narrative formatting
    # ================================================================

    def get_goal_narrative(self, work_id: str, character_id: str) -> str:
        goals = self.get_character_goals(work_id, character_id)
        if not goals:
            return "暂无目标"

        active = [g for g in goals if g.status == GoalStatus.ACTIVE.value]
        pending = [g for g in goals if g.status == GoalStatus.PENDING.value]
        completed = [g for g in goals if g.status == GoalStatus.COMPLETED.value]

        lines = []
        if active:
            lines.append("【当前目标】")
            for g in sorted(active, key=lambda x: x.priority):
                lines.append(f"  - {g.title} {g.progress_display()}")
                if g.motivation:
                    lines.append(f"    动机: {g.motivation}")
        if pending:
            lines.append("【待执行目标】")
            for g in pending[:5]:
                lines.append(f"  - {g.title}")
        if completed:
            recent = sorted(completed, key=lambda x: x.completed_at or "", reverse=True)[:3]
            lines.append("【最近完成】")
            for g in recent:
                lines.append(f"  - {g.title} ✓")

        return "\n".join(lines)

    def get_all_characters_goal_narrative(self, work_id: str,
                                          character_ids: Optional[List[str]] = None) -> str:
        all_goals = self.get_all_work_goals(work_id)
        if not all_goals:
            return "暂无角色目标"

        # Group by character
        by_char: Dict[str, List[CharacterGoal]] = {}
        for g in all_goals:
            if character_ids and g.character_id not in character_ids:
                continue
            if g.status in (GoalStatus.PENDING.value, GoalStatus.ACTIVE.value):
                by_char.setdefault(g.character_id, []).append(g)

        lines = []
        for cid, goals in by_char.items():
            lines.append(f"【{cid}】")
            for g in sorted(goals, key=lambda x: x.priority):
                lines.append(f"  - [{PRIORITY_LABELS.get(GoalPriority(g.priority), '普通')}] {g.title} ({g.progress_display()})")
            lines.append("")
        return "\n".join(lines)

    # ================================================================
    # Goal suggestion (LLM-assisted)
    # ================================================================

    def suggest_next_goal(self, work_id: str, character_id: str,
                          character_profile: str = "",
                          story_context: str = "") -> Optional[dict]:
        if not self.llm_fn:
            return None

        existing = self.get_character_goals(work_id, character_id)
        existing_text = "\n".join(
            f"- [{g.status}] {g.title}: {g.description}" for g in existing[:10]
        )

        system = "你是角色目标顾问。基于角色当前状态和故事发展，建议角色的下一个目标。"
        user = f"""角色档案：{character_profile}
故事背景：{story_context}
现有目标：
{existing_text or '无'}

请为这个角色建议一个新目标，这个目标应该：
1. 符合角色的性格和动机
2. 推动故事发展
3. 具体可执行

只返回JSON：
{{"title": "...", "description": "...", "priority": 1-3, "category": "short_term/long_term/lifelong", "motivation": "..."}}"""

        try:
            response = self.llm_fn(system, user)
            data = self._extract_json(response)
            if data and data.get("title"):
                return data
        except Exception as e:
            _logger.error(f"Suggest goal LLM failed: {e}")
        return None

    # ================================================================
    # Conflict detection helpers
    # ================================================================

    def get_conflicting_goal_pairs(self, work_id: str,
                                   character_a: str,
                                   character_b: str) -> List[dict]:
        goals_a = self.get_active_goals(work_id, character_a)
        goals_b = self.get_active_goals(work_id, character_b)
        conflicts = []
        for ga in goals_a:
            for gb in goals_b:
                score = self._goal_conflict_score(ga, gb)
                if score > 0.3:
                    conflicts.append({
                        "goal_a": ga.to_dict(), "goal_b": gb.to_dict(),
                        "conflict_score": score,
                        "reason": self._explain_conflict(ga, gb, score),
                    })
        return sorted(conflicts, key=lambda x: x["conflict_score"], reverse=True)

    def _goal_conflict_score(self, a: CharacterGoal, b: CharacterGoal) -> float:
        score = 0.0
        # Simple keyword-based conflict detection
        a_words = set(a.title + a.description)
        b_words = set(b.title + b.description)
        opposition_keywords = {"打败", "战胜", "阻止", "抢先", "夺取", "保护", "隐藏", "揭露",
                               "获得", "独占", "竞争", "复仇", "对抗", "击败", "争夺",
                               "打败", "kill", "defeat", "stop", "steal", "protect", "hide",
                               "reveal", "compete", "revenge"}
        if a_words & opposition_keywords or b_words & opposition_keywords:
            score += 0.2
        # Overlap in subject matter
        overlap = len(a_words & b_words) / max(1, len(a_words | b_words))
        score += overlap * 0.4
        # If both goals target the same entity/resource
        if any(w in a.title for w in ["获得", "夺取", "保护", "得到"]) and \
           any(w in b.title for w in ["获得", "夺取", "保护", "得到"]):
            score += 0.3
        return min(1.0, score)

    def _explain_conflict(self, a: CharacterGoal, b: CharacterGoal, score: float) -> str:
        if score > 0.7:
            return f"目标「{a.title}」和「{b.title}」直接冲突"
        elif score > 0.5:
            return f"目标「{a.title}」和「{b.title}」存在竞争关系"
        return f"目标「{a.title}」和「{b.title}」可能相互影响"

    # ================================================================
    # Helpers
    # ================================================================

    def _extract_json(self, text: str) -> Any:
        from ..core.json_utils import extract_json
        return extract_json(text)


