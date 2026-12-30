"""Shared data classes and helpers for SmartLoop and its extracted mixins.

Kept in a standalone module so the mixins in smart_loop_goal/outline/progress.py
can import these without a circular dependency on smart_loop.py.
"""

import json
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Dict, List, Optional


def _context_has_content(val) -> bool:
    """Check if a context JSON string value has actual content (not empty object/array)."""
    if not val:
        return False
    if not isinstance(val, str):
        return bool(val)
    try:
        data = json.loads(val)
        if isinstance(data, dict):
            return len(data) > 0
        if isinstance(data, list):
            return len(data) > 0
        return True
    except (json.JSONDecodeError, TypeError):
        return bool(val)


# ============================================================
# Data Classes
# ============================================================

@dataclass
class GoalAnalysis:
    """Deep analysis of what the user really wants."""
    primary_goal: str
    goal_type: str          # create_world, write_chapters, revise_content, query_info, mixed
    subtasks_needed: List[str] = field(default_factory=list)
    estimated_chapters: int = 0
    priority_order: List[str] = field(default_factory=list)
    success_criteria: str = ""
    notes: str = ""
    target_volume: str = ""  # e.g. "第一卷" if user wants to replace chapters in a volume
    target_chapter_start: int = 0
    target_chapter_end: int = 0

    def to_dict(self) -> dict:
        return {
            "primary_goal": self.primary_goal,
            "goal_type": self.goal_type,
            "subtasks_needed": self.subtasks_needed,
            "estimated_chapters": self.estimated_chapters,
            "priority_order": self.priority_order,
            "success_criteria": self.success_criteria,
            "notes": self.notes,
            "target_volume": self.target_volume,
            "target_chapter_start": self.target_chapter_start,
            "target_chapter_end": self.target_chapter_end,
        }


@dataclass
class LoopTask:
    """A single task in the smart loop queue."""
    id: str
    intent: str
    description: str
    priority: int = 0
    dependencies: List[str] = field(default_factory=list)
    status: str = "pending"
    retry_count: int = 0
    max_retries: int = 2
    result: Optional[Dict] = None
    error: str = ""
    replan_of: str = ""
    failure: Dict[str, Any] = field(default_factory=dict)
    # v7.4 P4: optional resource declarations for resource-aware scheduling.
    # When left as None, the batcher derives resources from the intent mapping.
    reads: Optional[List[str]] = None
    writes: Optional[List[str]] = None
    parallel_safe: Optional[bool] = None

    def to_dict(self) -> dict:
        return {
            "id": self.id, "intent": self.intent, "description": self.description,
            "priority": self.priority, "dependencies": self.dependencies,
            "status": self.status, "retry_count": self.retry_count,
            "error": self.error, "replan_of": self.replan_of,
            "failure": dict(self.failure),
        }


@dataclass
class LoopState:
    """Current state of the smart loop execution."""
    run_id: str
    goal: GoalAnalysis
    task_queue: List[LoopTask] = field(default_factory=list)
    completed_tasks: List[LoopTask] = field(default_factory=list)
    failed_tasks: List[LoopTask] = field(default_factory=list)
    iteration: int = 0
    phase: str = "idle"
    started_at: str = ""
    goal_achieved: bool = False
    stop_reason: str = ""
    consecutive_replan_failures: int = 0
    failure_replan_count: int = 0
    max_failure_replans: int = 2
    failure_records: List[Dict[str, Any]] = field(default_factory=list)
    _replan_task_ids: list = field(default_factory=list)

    def to_dict(self) -> dict:
        total = len(self.completed_tasks) + len(self.task_queue) + len(self.failed_tasks)
        done = len(self.completed_tasks)
        return {
            "run_id": self.run_id,
            "goal": self.goal.to_dict(),
            "iteration": self.iteration,
            "phase": self.phase,
            "pending_tasks": len(self.task_queue),
            "completed_tasks": done,
            "failed_tasks": len(self.failed_tasks),
            "goal_achieved": self.goal_achieved,
            "stop_reason": self.stop_reason,
            "failure_replan_count": self.failure_replan_count,
            "max_failure_replans": self.max_failure_replans,
            "progress": f"{done}/{total}" if total > 0 else "0/0",
        }


@dataclass
class LoopResult:
    """v6.5: Standardized SmartLoop output."""
    run_id: str = ""
    goal_achieved: bool = False
    stop_reason: str = ""
    total_iterations: int = 0
    tasks_completed: int = 0
    tasks_failed: int = 0
    chapters_generated: int = 0
    total_words: int = 0
    elapsed_seconds: float = 0.0
    critic_score: Optional[float] = None
    final_content: str = ""
    progress_log: List[Dict] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)
    suggested_next: str = ""

    def to_dict(self) -> dict:
        return {
            "run_id": self.run_id,
            "goal_achieved": self.goal_achieved,
            "stop_reason": self.stop_reason,
            "total_iterations": self.total_iterations,
            "tasks_completed": self.tasks_completed,
            "tasks_failed": self.tasks_failed,
            "chapters_generated": self.chapters_generated,
            "total_words": self.total_words,
            "elapsed_seconds": self.elapsed_seconds,
            "critic_score": self.critic_score,
            "final_content": self.final_content[:500] if self.final_content else "",
            "progress_log": self.progress_log[-10:],
            "warnings": self.warnings,
            "suggested_next": self.suggested_next,
        }


# ============================================================
# Smart Loop Engine
# ============================================================
