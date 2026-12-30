"""Dynamic replanning helpers for Agent OS."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List

from .state_snapshot import ProjectStateSnapshot


@dataclass
class ReplanDecision:
    """Decision after comparing planned steps with current project state."""

    action: str = "continue"
    remaining_steps: List[Dict[str, Any]] = field(default_factory=list)
    skipped_steps: List[str] = field(default_factory=list)
    inserted_steps: List[Dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "action": self.action,
            "remaining_steps": list(self.remaining_steps),
            "skipped_steps": list(self.skipped_steps),
            "inserted_steps": list(self.inserted_steps),
        }


class DynamicReplanner:
    """Filter planned steps using the latest filesystem-backed state."""

    INTENT_STATE_FLAGS = {
        "generate_worldview": "has_public_worldview",
        "generate_roles": "has_roles",
        "generate_outline": "has_outline",
        "generate_timeline": "has_timeline",
        "write_chapter": "has_chapters",
    }

    def replan(self, steps: List[Dict[str, Any]], state: ProjectStateSnapshot) -> ReplanDecision:
        remaining: List[Dict[str, Any]] = []
        skipped: List[str] = []
        for step in steps:
            intent = str((step or {}).get("intent") or "").strip()
            flag = self.INTENT_STATE_FLAGS.get(intent)
            if flag and getattr(state, flag, False) and intent != "write_chapter":
                skipped.append(intent)
                continue
            remaining.append(dict(step))

        return ReplanDecision(
            action="continue" if remaining else "complete",
            remaining_steps=remaining,
            skipped_steps=skipped,
            inserted_steps=[],
        )
