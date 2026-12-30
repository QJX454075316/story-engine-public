"""Deterministic goal planning: intent + project state -> ordered GoalPlan.

Split out of ``goal_runner.py`` in v7.9 P1. ``goal_runner`` re-exports every
public name here so ``from ..agent_os.goal_runner import *`` keeps working.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from ..capability_registry import normalize_task_name
from ..intent.project_state_analyzer import ProjectState, ProjectStateAnalyzer

__all__ = ["GoalPlan", "GoalPlanner", "GoalStep"]


@dataclass
class GoalStep:
    intent: str
    description: str = ""
    source: str = "explicit"
    depends_on: List[str] = field(default_factory=list)
    reason: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "intent": self.intent,
            "description": self.description,
            "source": self.source,
            "depends_on": self.depends_on,
            "reason": self.reason,
        }


@dataclass
class GoalPlan:
    primary_goal: str
    steps: List[GoalStep] = field(default_factory=list)
    missing_prerequisites: List[str] = field(default_factory=list)
    project_state: Dict[str, Any] = field(default_factory=dict)
    rationale: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "primary_goal": self.primary_goal,
            "steps": [step.to_dict() for step in self.steps],
            "missing_prerequisites": list(self.missing_prerequisites),
            "project_state": dict(self.project_state),
            "rationale": self.rationale,
        }


class GoalPlanner:
    """Build a deterministic goal plan from intent + project state."""

    REQUIREMENTS: Dict[str, List[str]] = {
        "generate_roles": ["has_worldview"],
        "generate_outline": ["has_worldview", "has_roles"],
        "generate_timeline": ["has_outline"],
        "write_chapter": ["has_worldview", "has_roles", "has_outline", "has_timeline"],
    }

    REQUIREMENT_TO_TASK = {
        "has_worldview": "generate_worldview",
        "has_roles": "generate_roles",
        "has_outline": "generate_outline",
        "has_timeline": "generate_timeline",
    }

    TASK_TO_STATE = {
        "generate_worldview": "has_worldview",
        "generate_roles": "has_roles",
        "generate_outline": "has_outline",
        "split_outline": "has_outline",
        "generate_timeline": "has_timeline",
        "write_chapter": "has_chapters",
    }

    LABELS = {
        "generate_worldview": "公开世界观",
        "generate_roles": "角色设定",
        "generate_outline": "章节大纲",
        "generate_timeline": "时间线",
        "write_chapter": "章节正文",
        "update_canon": "隐藏设定/Canon OS",
    }

    def __init__(self, analyzer: Optional[ProjectStateAnalyzer] = None):
        self.analyzer = analyzer or ProjectStateAnalyzer()

    def build_plan(
        self,
        user_message: str,
        intent_result: Dict[str, Any],
        context: Optional[Dict[str, Any]] = None,
        model_config: Optional[Dict[str, Any]] = None,
    ) -> GoalPlan:
        context = context or {}
        state = self.analyzer.build_state(context)
        virtual_state = self._state_to_dict(state)
        base_steps = self._base_steps(user_message, intent_result, state)
        missing: List[str] = []
        steps: List[GoalStep] = []

        def append_with_prerequisites(step: GoalStep) -> None:
            intent = normalize_task_name(step.intent)
            for requirement in self.REQUIREMENTS.get(intent, []):
                if virtual_state.get(requirement):
                    continue
                if requirement not in missing:
                    missing.append(requirement)
                task_intent = self.REQUIREMENT_TO_TASK[requirement]
                append_with_prerequisites(GoalStep(
                    intent=task_intent,
                    description=self._prerequisite_description(task_intent, user_message),
                    source="prerequisite",
                    reason=f"{intent} 需要先具备 {requirement}",
                ))
            self._append_step(steps, step, virtual_state)

        for base_step in base_steps:
            append_with_prerequisites(base_step)

        primary = steps[-1].intent if steps else normalize_task_name(intent_result.get("intent", "") or "chat")
        return GoalPlan(
            primary_goal=primary,
            steps=steps,
            missing_prerequisites=missing,
            project_state=self._state_to_dict(state),
            rationale="根据用户目标和当前作品状态生成可执行链路",
        )

    def _base_steps(
        self,
        user_message: str,
        intent_result: Dict[str, Any],
        state: ProjectState,
    ) -> List[GoalStep]:
        decision = intent_result.get("decision") if isinstance(intent_result, dict) else {}
        decision_steps = (decision or {}).get("steps") or []
        if decision_steps:
            return [
                GoalStep(
                    intent=normalize_task_name(step.get("intent", "")),
                    description=step.get("description") or user_message,
                    source="explicit",
                    reason=(decision or {}).get("reason", ""),
                )
                for step in decision_steps
                if step.get("intent")
            ]

        intents = intent_result.get("intents") or []
        if not intents and intent_result.get("intent"):
            intents = [intent_result["intent"]]
        normalized = [normalize_task_name(item) for item in intents if item]
        normalized = [item for item in normalized if item and item not in {"chat", "unknown"}]

        if not normalized:
            state_decision = self.analyzer.analyze(user_message, state)
            if state_decision.suggested_action:
                normalized = [normalize_task_name(state_decision.suggested_action)]

        return [
            GoalStep(
                intent=intent,
                description=user_message,
                source="explicit",
                reason="来自用户意图识别",
            )
            for intent in self._dedupe(normalized)
        ]

    def _append_step(self, steps: List[GoalStep], step: GoalStep, virtual_state: Dict[str, Any]) -> None:
        intent = normalize_task_name(step.intent)
        if not intent:
            return
        if any(existing.intent == intent for existing in steps):
            state_key = self.TASK_TO_STATE.get(intent)
            if state_key:
                virtual_state[state_key] = True
            return
        depends_on = [steps[-1].intent] if steps else []
        steps.append(GoalStep(
            intent=intent,
            description=step.description or self._default_description(intent),
            source=step.source,
            depends_on=depends_on,
            reason=step.reason,
        ))
        state_key = self.TASK_TO_STATE.get(intent)
        if state_key:
            virtual_state[state_key] = True

    def _prerequisite_description(self, intent: str, user_message: str) -> str:
        label = self.LABELS.get(intent, intent)
        return f"为了完成「{user_message}」，先补全{label}。"

    def _default_description(self, intent: str) -> str:
        label = self.LABELS.get(intent, intent)
        return f"执行{label}"

    @staticmethod
    def _dedupe(items: List[str]) -> List[str]:
        seen = set()
        result = []
        for item in items:
            if item in seen:
                continue
            seen.add(item)
            result.append(item)
        return result

    @staticmethod
    def _state_to_dict(state: ProjectState) -> Dict[str, Any]:
        return {
            "has_roles": state.has_roles,
            "has_worldview": state.has_worldview,
            "has_outline": state.has_outline,
            "has_timeline": state.has_timeline,
            "has_chapters": state.has_chapters,
            "chapter_count": state.chapter_count,
            "has_genre": state.has_genre,
            "current_genre": state.current_genre,
            "total_words": state.total_words,
            "work_title": state.work_title,
        }
