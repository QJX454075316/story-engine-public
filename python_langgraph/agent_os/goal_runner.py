"""Goal/state driven execution for the Python CLI entrypoint.

The older pipeline starts from a single intent. This layer starts from the
user goal, inspects project state, inserts missing prerequisites, then invokes
the existing orchestrator capabilities step by step.
"""

from __future__ import annotations

import re
import json
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

from ..core.logger import get_logger as _get_logger
from ..core.chapter_number import parse_explicit_chapter_number
from ..core.storage import read_file_safe, write_file
from ..outline_guard import merge_outline_payload
from ..planner import plan as detect_intent
from .ambiguity_gate import AmbiguityGate
from .conversation_memory import ConversationMemory
from .goal_interpreter import GoalInterpreter
from .goal_planner import GoalPlan, GoalPlanner, GoalStep
from .models import GateDecision, GoalRequest, VerificationResult
from .semantic_verifier import SemanticVerifier
from .state_snapshot import ProjectStateSnapshot, next_chapter_id_from_chapters
from ..intent.intent_decision import decide_intent

_logger = _get_logger("agent_os.goal_runner")

GOAL_RUN_SCHEMA_VERSION = "1.0"

__all__ = [
    "GOAL_RUN_SCHEMA_VERSION",
    "ConversationMemory",
    "GoalPlan",
    "GoalPlanner",
    "GoalRunner",
    "GoalStep",
    "build_goal_plan_preview",
    "goal_checkpoint_path",
    "list_goal_checkpoints",
    "load_goal_checkpoint",
    "save_goal_checkpoint",
]


def goal_checkpoint_path(work_path_or_file: str | Path) -> Path:
    """Return the latest GoalRun checkpoint path for a work folder or file path."""
    path = Path(work_path_or_file).expanduser()
    if path.suffix == ".json":
        return path
    return path / ".novel" / "goal_runs" / "latest.json"


def load_goal_checkpoint(work_path_or_file: str | Path) -> Dict[str, Any]:
    """Load the latest GoalRun checkpoint, returning {} when absent/corrupt."""
    path = goal_checkpoint_path(work_path_or_file)
    data = read_file_safe(path)
    if not isinstance(data, dict):
        return {}
    data["_file"] = str(path)
    try:
        stat = path.stat()
        data["_mtime"] = stat.st_mtime
    except OSError:
        pass
    return data


def save_goal_checkpoint(work_path_or_file: str | Path, data: Dict[str, Any]) -> Dict[str, Any]:
    """Persist a GoalRun checkpoint atomically."""
    path = goal_checkpoint_path(work_path_or_file)
    payload = dict(data or {})
    now = datetime.now().isoformat(timespec="seconds")
    payload.setdefault("schema_version", GOAL_RUN_SCHEMA_VERSION)
    payload.setdefault("created_at", now)
    payload.setdefault("goal_id", _checkpoint_goal_id(payload))
    payload["updated_at"] = now
    write_file(path, payload)
    if path.name == "latest.json":
        archive_path = path.parent / f"{payload['goal_id']}.json"
        write_file(archive_path, payload)
    payload["_file"] = str(path)
    return payload


def list_goal_checkpoints(work_path_or_file: str | Path) -> List[Dict[str, Any]]:
    """List known GoalRun checkpoint files, newest first."""
    latest_path = goal_checkpoint_path(work_path_or_file)
    goal_dir = latest_path.parent
    if not goal_dir.exists():
        return []
    checkpoints: List[Dict[str, Any]] = []
    for path in goal_dir.glob("*.json"):
        data = load_goal_checkpoint(path)
        if isinstance(data, dict) and data:
            checkpoints.append(data)
    checkpoints.sort(key=lambda item: (str(item.get("updated_at") or ""), float(item.get("_mtime") or 0)), reverse=True)
    return checkpoints


def _checkpoint_goal_id(payload: Dict[str, Any]) -> str:
    raw = str(payload.get("goal_id") or payload.get("created_at") or datetime.now().isoformat(timespec="seconds"))
    safe = re.sub(r"[^0-9A-Za-z_-]+", "_", raw).strip("_")
    if not safe.startswith("goal_"):
        safe = f"goal_{safe}"
    return safe[:80] or f"goal_{datetime.now().strftime('%Y%m%d%H%M%S')}"


def build_goal_plan_preview(user_message: str, context: Optional[Dict[str, Any]] = None) -> GoalPlan:
    """Build a GoalPlan without calling an LLM."""
    decision = decide_intent(user_message, context or {})
    intent_result = {
        "intent": decision.primary_intent,
        "intents": decision.all_intents or ([decision.primary_intent] if decision.primary_intent else []),
        "decision": decision.to_dict() if decision.confidence > 0 else {},
    }
    return GoalPlanner().build_plan(user_message, intent_result, context or {})


@dataclass
class _GoalRunState:
    """Per-run scratchpad shared by the ``GoalRunner.run()`` stages (module-private).

    Fields are filled in stage order: ``_resolve_goal_request`` → ``_build_goal_plan``
    → ``_execute_steps`` → ``_finalize_result``.
    """

    user_message: str
    resume_checkpoint: Dict[str, Any]
    effective_message: str
    conversation_memory: Any
    previous_active_goal: Dict[str, Any]
    previous_goal_stack: List[Dict[str, Any]]
    memory_metadata: Dict[str, Any]
    goal_request: GoalRequest
    initial_snapshot: ProjectStateSnapshot
    gate_decision: GateDecision
    intent_result: Dict[str, Any] = field(default_factory=dict)
    goal_plan: Optional[GoalPlan] = None
    decision_packet: Dict[str, Any] = field(default_factory=dict)
    results: List[Any] = field(default_factory=list)
    merged_sections: Dict[str, Any] = field(default_factory=dict)
    resume_completed_steps: List[str] = field(default_factory=list)
    resume_skipped_completed: List[str] = field(default_factory=list)
    skipped_steps: List[str] = field(default_factory=list)
    completed_steps: List[str] = field(default_factory=list)
    completed_count: int = 0
    last_result: Any = None


# Sentinel: ``_early_exit_result`` may legitimately return whatever the
# orchestrator returned (empty-plan passthrough), so ``None`` cannot mean "continue".
_NO_EARLY_EXIT = object()


class GoalRunner:
    """Execute a GoalPlan through the existing orchestrator task pipeline."""

    SECTION_FILE_NAMES = {
        "outline": "outline.json",
        "roles": "characters.json",
        "worldview": "worldviews.json",
        "timeline": "timelines.json",
    }

    STEP_STATE_REQUIREMENTS = {
        "generate_worldview": "has_worldview",
        "generate_roles": "has_roles",
        "generate_outline": "has_outline",
        "generate_timeline": "has_timeline",
    }

    def __init__(self, orchestrator: Any, planner: Optional[GoalPlanner] = None):
        self.orchestrator = orchestrator
        self.planner = planner or GoalPlanner()

    async def run(
        self,
        user_message: str,
        context: Optional[Dict[str, Any]] = None,
        progress_callback: Optional[Any] = None,
    ):
        context = context or {}
        state = self._resolve_goal_request(user_message, context)
        await self._build_goal_plan(state, context)
        early = await self._early_exit_result(state, context)
        if early is not _NO_EARLY_EXIT:
            return early
        failure = await self._execute_steps(state, context, progress_callback)
        if failure is not None:
            return failure
        return self._finalize_result(state, context)

    # ---- run() stages -------------------------------------------------

    def _resolve_goal_request(self, user_message: str, context: Dict[str, Any]) -> _GoalRunState:
        """Checkpoint → ConversationMemory → GoalInterpreter → AmbiguityGate."""
        resume_checkpoint = self._load_resume_checkpoint(context)
        raw_message = str(resume_checkpoint.get("user_message") or user_message or "")
        conversation_memory = ConversationMemory.from_context(context)
        previous_active_goal: Dict[str, Any] = {}
        previous_goal_stack: List[Dict[str, Any]] = []
        if conversation_memory and conversation_memory.active_goal:
            previous_goal_stack = [dict(item) for item in conversation_memory.goal_stack]
            previous_active_goal = dict(conversation_memory.active_goal_request or {})
            previous_active_goal.setdefault("raw_text", conversation_memory.active_goal)
            previous_goal_stack.append(dict(previous_active_goal))
        effective_message = raw_message
        memory_metadata: Dict[str, Any] = {}
        if not resume_checkpoint and conversation_memory:
            resolved_message = conversation_memory.resolve_message(raw_message)
            if resolved_message != raw_message:
                effective_message = resolved_message
                memory_metadata = {
                    "resolved_from": raw_message,
                    "effective_message": effective_message,
                }
        goal_request = GoalInterpreter().interpret(effective_message, context)
        if conversation_memory and effective_message:
            self._remember_goal(conversation_memory, effective_message, goal_request, "running")
        initial_snapshot = ProjectStateSnapshot.from_context(context)
        gate_decision = AmbiguityGate().decide(goal_request, initial_snapshot)
        return _GoalRunState(
            user_message=user_message,
            resume_checkpoint=resume_checkpoint,
            effective_message=effective_message,
            conversation_memory=conversation_memory,
            previous_active_goal=previous_active_goal,
            previous_goal_stack=previous_goal_stack,
            memory_metadata=memory_metadata,
            goal_request=goal_request,
            initial_snapshot=initial_snapshot,
            gate_decision=gate_decision,
        )

    async def _build_goal_plan(self, state: _GoalRunState, context: Dict[str, Any]) -> None:
        """detect_intent → planner.build_plan; fills intent_result / goal_plan / decision_packet."""
        intent_context = context
        if state.previous_active_goal and not context.get("active_goal"):
            intent_context = dict(context)
            intent_context["active_goal"] = state.previous_active_goal
        if state.previous_goal_stack:
            if intent_context is context:
                intent_context = dict(context)
            conversation_state = dict(intent_context.get("conversation_state") or {})
            conversation_state["goal_stack"] = state.previous_goal_stack[-8:]
            intent_context["conversation_state"] = conversation_state
        model_config = getattr(self.orchestrator, "model_config", {}) or {}
        state.intent_result = await detect_intent(state.effective_message, model_config, intent_context)
        if state.intent_result.get("decision"):
            context["intent_decision"] = state.intent_result["decision"]
        state.goal_plan = self.planner.build_plan(
            state.effective_message,
            state.intent_result,
            context,
            model_config,
        )
        state.decision_packet = state.intent_result.get("decision_packet") or {}

    async def _early_exit_result(self, state: _GoalRunState, context: Dict[str, Any]):
        """Clarification / empty plan / pending confirmation. Returns ``_NO_EARLY_EXIT`` to continue."""
        goal_plan = state.goal_plan
        decision_packet = state.decision_packet
        if decision_packet.get("requires_clarification") and not context.get("goal_clarified"):
            clarification = dict(decision_packet.get("clarification") or {})
            self._save_checkpoint(context, {
                "status": "needs_clarification",
                "user_message": state.effective_message,
                "goal_request": state.goal_request.to_dict(),
                "goal_gate": state.gate_decision.to_dict(),
                "goal_plan": goal_plan.to_dict(),
                "decision_packet": decision_packet,
                "goal_clarification": clarification,
                "completed_steps": [],
                "skipped_steps": [],
                "state_snapshot": state.initial_snapshot.to_dict(),
                "last_error": "目标需要进一步确认",
            })
            metadata = self._run_metadata(state, None)
            metadata["decision_packet"] = decision_packet
            metadata["goal_clarification"] = clarification
            return self._make_result(
                success=False,
                intent=str(decision_packet.get("primary_intent") or goal_plan.primary_goal),
                output={"clarification": clarification},
                metadata=metadata,
                error="目标需要进一步确认后才能执行",
            )

        if not goal_plan.steps:
            return await self.orchestrator.process_user_input(
                state.user_message,
                context,
                override_intent=None,
            )

        if state.gate_decision.action == "confirm" and not context.get("goal_confirmed"):
            self._save_checkpoint(context, {
                "status": "needs_confirmation",
                "user_message": state.effective_message,
                "goal_request": state.goal_request.to_dict(),
                "goal_gate": state.gate_decision.to_dict(),
                "goal_plan": goal_plan.to_dict(),
                "completed_steps": [],
                "skipped_steps": [],
                "state_snapshot": state.initial_snapshot.to_dict(),
                "last_error": "高风险目标需要确认后执行",
            })
            return self._make_result(
                success=False,
                intent=goal_plan.primary_goal,
                output={},
                metadata=self._run_metadata(state, None),
                error="需要确认后才能执行高风险目标",
            )
        return _NO_EARLY_EXIT

    async def _execute_steps(
        self,
        state: _GoalRunState,
        context: Dict[str, Any],
        progress_callback: Optional[Any],
    ):
        """Main step loop. Returns a failure result to short-circuit, or ``None`` when all steps passed."""
        goal_plan = state.goal_plan
        state.resume_completed_steps = self._dedupe_list(state.resume_checkpoint.get("completed_steps") or [])
        state.skipped_steps = list(state.resume_checkpoint.get("skipped_steps") or [])
        state.completed_steps = list(state.resume_completed_steps)
        self._save_run_checkpoint(
            state, context, "running",
            snapshot=state.initial_snapshot,
            resume=bool(state.resume_checkpoint),
        )
        total = len(goal_plan.steps)
        for index, step in enumerate(goal_plan.steps, start=1):
            self._refresh_context_from_workspace(context)
            task_payload = self._step_task_payload(step, index, total)
            if step.intent in state.resume_completed_steps:
                if self._checkpoint_step_state_satisfied(step, context):
                    state.completed_count += 1
                    if step.intent not in state.resume_skipped_completed:
                        state.resume_skipped_completed.append(step.intent)
                    _logger.info(f"GoalRunner resume skip completed {step.intent}")
                    continue
                state.completed_steps = [item for item in state.completed_steps if item != step.intent]
                state.skipped_steps = [item for item in state.skipped_steps if item != step.intent]
                _logger.info(f"GoalRunner resume rerun {step.intent}: checkpoint state is missing")
            if self._should_skip_satisfied_prerequisite(step, context):
                await self._skip_satisfied_step(state, context, step, task_payload, progress_callback)
                continue
            failure = await self._run_step(state, context, step, index, task_payload, progress_callback)
            if failure is not None:
                return failure
        return None

    def _finalize_result(self, state: _GoalRunState, context: Dict[str, Any]):
        """Completed checkpoint → metadata → conversation memory write-back → result."""
        self._save_run_checkpoint(state, context, "completed")
        metadata = self._run_metadata(state, state.last_result)
        if state.conversation_memory and state.effective_message:
            self._remember_goal(state.conversation_memory, state.effective_message, state.goal_request, "completed")
        output = dict(getattr(state.last_result, "output", {}) or {})
        if state.merged_sections:
            output["sections"] = state.merged_sections
        return self._make_result(
            success=True,
            intent=state.goal_plan.primary_goal,
            output=output,
            metadata=metadata,
            error=getattr(state.last_result, "error", "") if state.last_result else "",
        )

    # ---- step loop body -----------------------------------------------

    async def _skip_satisfied_step(
        self,
        state: _GoalRunState,
        context: Dict[str, Any],
        step: GoalStep,
        task_payload: Dict[str, Any],
        progress_callback: Optional[Any],
    ) -> None:
        if step.intent not in state.skipped_steps:
            state.skipped_steps.append(step.intent)
        if step.intent not in state.completed_steps:
            state.completed_steps.append(step.intent)
        state.completed_count += 1
        _logger.info(f"GoalRunner skip prerequisite {step.intent}: state already satisfied")
        self._save_run_checkpoint(state, context, "running", current_step=step.intent)
        if progress_callback:
            await self._emit_progress(progress_callback, {
                "type": "task_complete",
                "task": task_payload,
                "summary": "前置状态已满足，已跳过",
            })
            await self._emit_progress(progress_callback, {
                "type": "progress",
                "completed": state.completed_count,
                "total": len(state.goal_plan.steps),
                "failed": 0,
            })

    async def _run_step(
        self,
        state: _GoalRunState,
        context: Dict[str, Any],
        step: GoalStep,
        index: int,
        task_payload: Dict[str, Any],
        progress_callback: Optional[Any],
    ):
        """Execute one step. Returns a failure result, or ``None`` on success."""
        goal_plan = state.goal_plan
        total = len(goal_plan.steps)
        self._prepare_step_context(step, context, state.effective_message, state.goal_request, goal_plan)
        if progress_callback:
            await self._emit_progress(progress_callback, {
                "type": "goal_step",
                "index": index,
                "total": total,
                "intent": step.intent,
            })
            await self._emit_progress(progress_callback, {
                "type": "task_start",
                "task": task_payload,
            })
            await self._emit_progress(progress_callback, {
                "type": "progress",
                "completed": state.completed_count,
                "total": total,
                "failed": 0,
            })
        _logger.info(f"GoalRunner step {index}/{total}: {step.intent}")
        self._save_run_checkpoint(state, context, "running", current_step=step.intent)
        try:
            result = await self.orchestrator.process_user_input(
                step.description or state.effective_message,
                context,
                override_intent=step.intent,
            )
        except Exception as exc:
            return await self._interrupt_step(state, context, step, task_payload, exc, progress_callback)
        state.last_result = result
        state.results.append(result)
        self._merge_step_output(result, context, state.merged_sections)
        self._persist_structured_sections(context, getattr(result, "output", {}) or {})
        self._refresh_context_from_workspace(context)
        verification = SemanticVerifier().verify(
            state.goal_request,
            state.initial_snapshot,
            ProjectStateSnapshot.from_context(context),
        )
        if not verification.passed:
            return await self._fail_step(
                state, context, step, task_payload, result,
                self._verification_error(verification), progress_callback,
                checkpoint_extra={"goal_verification": verification.to_dict()},
                verification=verification,
            )
        if not getattr(result, "success", False):
            error_text = getattr(result, "error", "") or f"Goal step failed: {step.intent}"
            return await self._fail_step(state, context, step, task_payload, result, error_text, progress_callback)
        state_error = self._state_error_after_step(step, context)
        if state_error:
            error_text = f"{step.intent} 未更新项目状态：{state_error['required_state']} 仍为空"
            return await self._fail_step(
                state, context, step, task_payload, result, error_text, progress_callback,
                checkpoint_extra={"state_error": state_error},
                metadata_extra={"goal_state_error": state_error},
            )
        if step.intent not in state.completed_steps:
            state.completed_steps.append(step.intent)
        state.completed_count += 1
        if progress_callback:
            await self._emit_progress(progress_callback, {
                "type": "task_complete",
                "task": task_payload,
                "summary": getattr(result, "error", "") or "完成",
            })
            await self._emit_progress(progress_callback, {
                "type": "progress",
                "completed": state.completed_count,
                "total": total,
                "failed": 0,
            })
        self._save_run_checkpoint(state, context, "running", current_step=step.intent)
        return None

    async def _interrupt_step(
        self,
        state: _GoalRunState,
        context: Dict[str, Any],
        step: GoalStep,
        task_payload: Dict[str, Any],
        exc: Exception,
        progress_callback: Optional[Any],
    ):
        # F7: LLM 异常（403/连续失败）中断——终态 interrupted 并记录
        # 已完成步数，禁止落 completed（test11 第40章静默缺失根因）
        error_text = f"任务中断（{step.intent}）：{exc}"
        _logger.error(f"GoalRunner interrupted at {step.intent}: {exc}")
        if progress_callback:
            await self._emit_progress(progress_callback, {
                "type": "task_error",
                "task": task_payload,
                "error": error_text,
            })
        self._save_run_checkpoint(
            state, context, "interrupted",
            interrupted_step=step.intent,
            last_error=str(exc),
        )
        metadata = self._run_metadata(state, state.last_result)
        metadata["goal_interrupted"] = True
        metadata["goal_interrupted_step"] = step.intent
        return self._make_result(
            success=False,
            intent=step.intent,
            output={},
            metadata=metadata,
            error=error_text,
        )

    async def _fail_step(
        self,
        state: _GoalRunState,
        context: Dict[str, Any],
        step: GoalStep,
        task_payload: Dict[str, Any],
        result: Any,
        error_text: str,
        progress_callback: Optional[Any],
        *,
        checkpoint_extra: Optional[Dict[str, Any]] = None,
        metadata_extra: Optional[Dict[str, Any]] = None,
        verification: Optional[VerificationResult] = None,
    ):
        """Shared tail for verification / step-failure / state-error exits."""
        if progress_callback:
            await self._emit_progress(progress_callback, {
                "type": "task_error",
                "task": task_payload,
                "error": error_text,
            })
            await self._emit_progress(progress_callback, {
                "type": "progress",
                "completed": state.completed_count,
                "total": len(state.goal_plan.steps),
                "failed": 1,
            })
        self._save_run_checkpoint(
            state, context, "failed",
            failed_step=step.intent,
            last_error=error_text,
            **(checkpoint_extra or {}),
        )
        metadata = self._run_metadata(state, result, verification=verification)
        metadata.update(metadata_extra or {})
        return self._make_result(
            success=False,
            intent=step.intent,
            output=getattr(result, "output", {}) or {},
            metadata=metadata,
            error=error_text,
        )

    # ---- run-state helpers --------------------------------------------

    def _save_run_checkpoint(
        self,
        state: _GoalRunState,
        context: Dict[str, Any],
        status: str,
        *,
        snapshot: Optional[ProjectStateSnapshot] = None,
        **extra: Any,
    ) -> None:
        """Checkpoint with the common run fields; ``extra`` keys land before ``state_snapshot``."""
        payload: Dict[str, Any] = {
            "status": status,
            "user_message": state.effective_message,
            "goal_plan": state.goal_plan.to_dict(),
            "goal_request": state.goal_request.to_dict(),
            "goal_gate": state.gate_decision.to_dict(),
            "completed_steps": state.completed_steps,
            "skipped_steps": state.skipped_steps,
        }
        payload.update(extra)
        if snapshot is None:
            snapshot = ProjectStateSnapshot.from_context(context)
        payload["state_snapshot"] = snapshot.to_dict()
        self._save_checkpoint(context, payload)

    def _run_metadata(
        self,
        state: _GoalRunState,
        last_result: Any,
        verification: Optional[VerificationResult] = None,
    ) -> Dict[str, Any]:
        return self._metadata(
            state.goal_plan,
            state.completed_count,
            state.merged_sections,
            last_result,
            state.skipped_steps,
            state.resume_skipped_completed,
            goal_request=state.goal_request,
            gate_decision=state.gate_decision,
            verification=verification,
            memory_metadata=state.memory_metadata,
        )

    @staticmethod
    def _remember_goal(conversation_memory: Any, message: str, goal_request: GoalRequest, status: str) -> None:
        conversation_memory.remember_goal(message, goal_request.to_dict(), status=status)
        try:
            conversation_memory.save()
        except Exception as exc:
            _logger.warning(f"Conversation memory save failed (non-fatal): {exc}")

    def _load_resume_checkpoint(self, context: Dict[str, Any]) -> Dict[str, Any]:
        if not context.get("resume_goal_run"):
            return {}
        checkpoint_path = context.get("resume_goal_checkpoint_path")
        if checkpoint_path:
            return load_goal_checkpoint(checkpoint_path)
        work_path = self._work_path(context)
        return load_goal_checkpoint(work_path) if work_path else {}

    def _save_checkpoint(self, context: Dict[str, Any], payload: Dict[str, Any]) -> None:
        work_path = self._work_path(context)
        if not work_path:
            return
        try:
            existing = load_goal_checkpoint(work_path)
            data = dict(existing or {})
            data.pop("_file", None)
            data.pop("_mtime", None)
            data.update(payload or {})
            save_goal_checkpoint(work_path, data)
        except Exception as exc:
            _logger.warning(f"GoalRunner checkpoint save failed (non-fatal): {exc}")

    def _state_snapshot(self, context: Dict[str, Any]) -> Dict[str, Any]:
        return self.planner._state_to_dict(self.planner.analyzer.build_state(context))

    @staticmethod
    def _work_path(context: Dict[str, Any]) -> str:
        return str(context.get("work_path") or context.get("project_path") or "")

    def _prepare_step_context(
        self,
        step: GoalStep,
        context: Dict[str, Any],
        user_message: str,
        goal_request: GoalRequest,
        goal_plan: GoalPlan,
    ) -> None:
        context.setdefault("context_os_enabled", True)
        context["goal_request"] = goal_request.to_dict()
        context["goal_plan"] = goal_plan.to_dict()
        context["goal_constraints"] = list(goal_request.constraints)
        context["goal_forbidden_actions"] = list(goal_request.forbidden_actions)
        context["current_goal_step"] = step.to_dict()
        if step.intent != "write_chapter":
            return
        explicit = self._extract_chapter_no(step.description) or self._extract_chapter_no(user_message)
        if explicit:
            context["chapter_id"] = explicit
            context["chapter_index"] = explicit
            context["next_chapter_id"] = explicit
            context.setdefault("_explicit_chapter_id", explicit)
            return
        if context.get("chapter_id") or context.get("chapter_index"):
            return
        chapters = context.get("chapters") or []
        if isinstance(chapters, list):
            next_id = next_chapter_id_from_chapters(chapters)
            context["chapter_id"] = next_id
            context.setdefault("next_chapter_id", next_id)

    def _merge_step_output(self, result: Any, context: Dict[str, Any], merged_sections: Dict[str, Any]) -> None:
        output = getattr(result, "output", {}) or {}
        if isinstance(output, dict):
            context["previous_result"] = {
                "success": bool(getattr(result, "success", False)),
                "raw_response": output.get("raw_response") or output.get("content") or "",
                "metadata": output.get("metadata") if isinstance(output.get("metadata"), dict) else {},
                "sections": list((output.get("sections") or {}).keys()) if isinstance(output.get("sections"), dict) else [],
            }
            context["last_result"] = context["previous_result"]
        sections = output.get("sections") if isinstance(output, dict) else {}
        if isinstance(sections, dict):
            merged_sections.update(sections)
            for key, value in sections.items():
                context[key] = value

    def _persist_structured_sections(self, context: Dict[str, Any], output: Dict[str, Any]) -> None:
        work_path = self._work_path(context)
        if not work_path or not isinstance(output, dict):
            return
        sections = output.get("sections")
        if not isinstance(sections, dict):
            return
        root = Path(work_path).expanduser()
        for section_name, value in sections.items():
            file_name = self.SECTION_FILE_NAMES.get(str(section_name))
            if not file_name:
                continue
            parsed = self._section_payload(section_name, value)
            if parsed is None:
                continue
            try:
                file_path = root / file_name
                if str(section_name) == "outline":
                    parsed = merge_outline_payload(read_file_safe(file_path) or {}, parsed)
                write_file(file_path, parsed)
                _logger.info(f"GoalRunner persisted {section_name} to {file_path}")
            except Exception as exc:
                _logger.warning(f"GoalRunner persist section failed ({section_name}): {exc}")

    def _section_payload(self, section_name: str, value: Any) -> Optional[Dict[str, Any]]:
        parsed = self._decode_section_value(value)
        if parsed is None:
            return None
        if section_name == "outline":
            if isinstance(parsed, list):
                return {"items": parsed}
            return parsed if isinstance(parsed, dict) else {"raw": str(value or "")}
        if section_name == "roles":
            if isinstance(parsed, list):
                return {
                    str(item.get("id") or item.get("name") or f"char_{idx + 1}"): item
                    for idx, item in enumerate(parsed)
                    if isinstance(item, dict)
                }
            return parsed if isinstance(parsed, dict) else {"raw": str(value or "")}
        if section_name in {"worldview", "timeline"}:
            if isinstance(parsed, list):
                return {
                    str(item.get("id") or item.get("name") or f"{section_name}_{idx + 1}"): item
                    for idx, item in enumerate(parsed)
                    if isinstance(item, dict)
                }
            return parsed if isinstance(parsed, dict) else {"raw": str(value or "")}
        return parsed if isinstance(parsed, dict) else None

    @staticmethod
    def _decode_section_value(value: Any) -> Any:
        if isinstance(value, (dict, list)):
            return value
        text = str(value or "").strip()
        if not text:
            return None
        match = re.search(r"```(?:json)?\s*([\s\S]*?)\s*```", text)
        if match:
            text = match.group(1).strip()
        try:
            return json.loads(text)
        except Exception as exc:
            _logger.debug(f"JSON parse failed, wrapping as raw text: {exc}")
            return {"raw": text}

    def _refresh_context_from_workspace(self, context: Dict[str, Any]) -> None:
        work_path = context.get("work_path") or context.get("project_path")
        if not work_path:
            return
        root = Path(str(work_path)).expanduser()
        meta_path = root / ".novel" / "meta.json"
        if not meta_path.exists():
            return
        try:
            meta = self._read_json(meta_path, {})
            characters = self._read_json(root / "characters.json", {})
            worldviews = self._read_json(root / "worldviews.json", {})
            timelines = self._read_json(root / "timelines.json", {})
            outline = self._read_json(root / "outline.json", {"items": []})
            chapters = self._read_chapters(root / "chapters")
        except Exception as exc:
            _logger.warning(f"GoalRunner workspace refresh failed (non-fatal): {exc}")
            return

        context.update({
            "novel_title": meta.get("title", context.get("novel_title", "")),
            "novel_genre": meta.get("genre", context.get("novel_genre", "")),
            "roles": json.dumps(characters, ensure_ascii=False),
            "worldview": json.dumps(worldviews, ensure_ascii=False),
            "timeline": json.dumps(timelines, ensure_ascii=False),
            "outline": json.dumps(outline, ensure_ascii=False),
            "chapters": chapters,
            "recent_chapters": chapters[-3:],
            "next_chapter_id": next_chapter_id_from_chapters(chapters),
        })

    def _state_error_after_step(self, step: GoalStep, context: Dict[str, Any]) -> Dict[str, Any]:
        if not (context.get("work_path") or context.get("project_path")):
            return {}
        required_state = self.STEP_STATE_REQUIREMENTS.get(step.intent)
        if not required_state:
            return {}
        state = self.planner.analyzer.build_state(context)
        if getattr(state, required_state, False):
            return {}
        return {
            "intent": step.intent,
            "required_state": required_state,
            "step_source": step.source,
            "reason": step.reason,
        }

    def _should_skip_satisfied_prerequisite(self, step: GoalStep, context: Dict[str, Any]) -> bool:
        if step.source != "prerequisite":
            return False
        required_state = self.STEP_STATE_REQUIREMENTS.get(step.intent)
        if not required_state:
            return False
        state = self.planner.analyzer.build_state(context)
        return bool(getattr(state, required_state, False))

    def _checkpoint_step_state_satisfied(self, step: GoalStep, context: Dict[str, Any]) -> bool:
        state_key = self.planner.TASK_TO_STATE.get(step.intent)
        if not state_key:
            return True
        state = self.planner.analyzer.build_state(context)
        return bool(getattr(state, state_key, False))

    @staticmethod
    def _dedupe_list(items: List[str]) -> List[str]:
        seen = set()
        result = []
        for item in items:
            text = str(item or "").strip()
            if not text or text in seen:
                continue
            seen.add(text)
            result.append(text)
        return result

    @staticmethod
    def _read_json(path: Path, default: Any) -> Any:
        if not path.exists():
            return default
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except Exception as exc:
            _logger.debug(f"read/parse JSON failed for {path}, using default: {exc}")
            return default

    @classmethod
    def _read_chapters(cls, chapters_dir: Path) -> List[Dict[str, Any]]:
        if not chapters_dir.exists():
            return []
        chapters = []
        for path in chapters_dir.glob("*.json"):
            data = cls._read_json(path, {})
            if isinstance(data, dict):
                chapters.append(data)
        chapters.sort(key=lambda item: item.get("order", 0))
        return chapters

    def _metadata(
        self,
        goal_plan: GoalPlan,
        completed: int,
        merged_sections: Dict[str, Any],
        last_result: Any = None,
        skipped_steps: Optional[List[str]] = None,
        resume_skipped_completed: Optional[List[str]] = None,
        goal_request: Optional[GoalRequest] = None,
        gate_decision: Optional[GateDecision] = None,
        verification: Optional[VerificationResult] = None,
        memory_metadata: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        metadata = dict(getattr(last_result, "metadata", {}) or {})
        metadata.update({
            "goal_plan": goal_plan.to_dict(),
            "goal_steps_completed": completed,
            "goal_steps_total": len(goal_plan.steps),
            "goal_skipped_steps": list(skipped_steps or []),
            "goal_resume": {
                "skipped_completed_steps": list(resume_skipped_completed or []),
            },
        })
        if goal_request:
            metadata["goal_request"] = goal_request.to_dict()
        if gate_decision:
            metadata["goal_gate"] = gate_decision.to_dict()
        if verification:
            metadata["goal_verification"] = verification.to_dict()
        if memory_metadata:
            metadata["goal_memory"] = dict(memory_metadata)
        if merged_sections:
            metadata["updated_sections"] = list(merged_sections.keys())
        return metadata

    @staticmethod
    def _verification_error(verification: VerificationResult) -> str:
        issues = verification.issues or []
        if not issues:
            return "目标验证失败"
        return "；".join(issue.message for issue in issues)

    @staticmethod
    async def _emit_progress(callback: Any, payload: Dict[str, Any]) -> None:
        maybe = callback(payload)
        if hasattr(maybe, "__await__"):
            await maybe

    @staticmethod
    def _step_task_payload(step: GoalStep, index: int, total: int) -> Dict[str, Any]:
        return {
            "id": f"goal:{index}:{step.intent}",
            "intent": step.intent,
            "description": step.description or step.intent,
            "index": index,
            "total": total,
            "source": step.source,
        }

    @staticmethod
    def _extract_chapter_no(text: str) -> int:
        return parse_explicit_chapter_number(text)

    @staticmethod
    def _make_result(success: bool, intent: str, output: Dict[str, Any], metadata: Dict[str, Any], error: str = ""):
        from ..orchestrator_result import OrchestratorResult

        return OrchestratorResult(
            success=success,
            intent=intent,
            output=output,
            error=error,
            metadata=metadata,
        )
