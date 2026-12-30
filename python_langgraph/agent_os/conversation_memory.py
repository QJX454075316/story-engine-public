"""Lightweight conversation memory for Agent OS goals."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Optional

from ..core.logger import get_logger as _get_logger
from ..core.storage import read_file_safe, write_file

_logger = _get_logger("agent_os.conversation_memory")


MEMORY_SCHEMA_VERSION = "1.1"


@dataclass
class ConversationMemory:
    """Persistent memory for the current work's active user goal."""

    work_path: str
    active_goal: str = ""
    active_goal_request: Dict[str, Any] = field(default_factory=dict)
    goal_stack: list[Dict[str, Any]] = field(default_factory=list)
    last_status: str = ""
    updated_at: str = ""

    @classmethod
    def path_for(cls, work_path: str | Path) -> Path:
        return Path(work_path).expanduser() / ".novel" / "agent_os_memory.json"

    @classmethod
    def load(cls, work_path: str | Path) -> "ConversationMemory":
        path = cls.path_for(work_path)
        data = read_file_safe(path)
        if not isinstance(data, dict):
            data = {}
        return cls(
            work_path=str(Path(work_path).expanduser()),
            active_goal=str(data.get("active_goal") or ""),
            active_goal_request=data.get("active_goal_request") if isinstance(data.get("active_goal_request"), dict) else {},
            goal_stack=[dict(item) for item in data.get("goal_stack", []) if isinstance(item, dict)],
            last_status=str(data.get("last_status") or ""),
            updated_at=str(data.get("updated_at") or ""),
        )

    @classmethod
    def from_context(cls, context: Dict[str, Any]) -> Optional["ConversationMemory"]:
        work_path = context.get("work_path") or context.get("project_path")
        if not work_path:
            return None
        try:
            return cls.load(str(work_path))
        except Exception as exc:
            _logger.debug(f"conversation memory load failed for {work_path!r}: {exc}")
            return None

    def remember_goal(self, goal: str, goal_request: Dict[str, Any] | None = None, status: str = "running") -> None:
        text = str(goal or "").strip()
        if not text:
            return
        if self.active_goal and self.active_goal != text:
            self.goal_stack.append({
                **dict(self.active_goal_request or {}),
                "raw_text": self.active_goal,
                "status": self.last_status,
            })
            self.goal_stack = self.goal_stack[-8:]
        self.active_goal = text
        self.active_goal_request = dict(goal_request or {})
        self.last_status = status
        self.updated_at = datetime.now().isoformat(timespec="seconds")

    def resolve_message(self, message: str) -> str:
        text = str(message or "").strip()
        if self.active_goal and self._is_continue_message(text):
            return self.active_goal
        return text

    def save(self) -> None:
        path = self.path_for(self.work_path)
        write_file(path, {
            "schema_version": MEMORY_SCHEMA_VERSION,
            "active_goal": self.active_goal,
            "active_goal_request": self.active_goal_request,
            "goal_stack": [dict(item) for item in self.goal_stack[-8:]],
            "last_status": self.last_status,
            "updated_at": self.updated_at or datetime.now().isoformat(timespec="seconds"),
        })

    def to_dict(self) -> Dict[str, Any]:
        return {
            "active_goal": self.active_goal,
            "active_goal_request": dict(self.active_goal_request),
            "goal_stack": [dict(item) for item in self.goal_stack[-8:]],
            "last_status": self.last_status,
            "updated_at": self.updated_at,
        }

    @staticmethod
    def _is_continue_message(text: str) -> bool:
        compact = "".join(str(text or "").split())
        if compact in {"继续", "接着", "继续执行", "接着来", "继续跑", "继续生成", "继续写"}:
            return True
        return compact.startswith(("继续后续", "继续剩下", "继续任务", "接着继续"))
