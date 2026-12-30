"""
Smart Loop — Goal-driven autonomous execution engine.

Replaces the single-pass "intent → execute → stop" model with:
  Analyze Goal → Decompose into Task Queue → Execute in Loop → Observe/Reflect → Assess → Continue/Stop

Optimizations:
- #2: Passes override_intent to skip redundant LLM intent re-detection
- #3: Deep context merging between tasks (chapters, sections, all content types)
- #4: Rich progress log in final result metadata
- #5: Observe/Reflect between iterations via RuntimeLoop integration
- #6: Smarter failure recovery with 3 retry strategies
- #7: Goal progress & conflict escalation checks between iterations
- #8: Parallel execution for dependency-independent tasks
- #9: Improved fallback keyword matching with priority rules
"""

import json
import uuid
import re
import asyncio
from typing import Awaitable, Callable, Dict, List, Optional, Any
from dataclasses import dataclass, field
from datetime import datetime
from ..core.chapter_number import chapter_order_from_data, parse_chapter_number
from ..core.logger import get_logger as _get_logger
from ..core.storage import read_file_safe, write_file
from ..outline_guard import merge_outline_payload

_logger = _get_logger("task.smart_loop")

from ..core.json_utils import extract_json
from ..genre_recognizer import GenreRecognizer, GENRE_KEYWORDS
from ..intent.intent_decision import decide_intent, final_user_instruction


from .smart_loop_types import (
    GoalAnalysis,
    LoopTask,
    LoopState,
    LoopResult,
    _context_has_content,
)
from .smart_loop_goal import GoalDecomposeMixin
from .smart_loop_outline import OutlineInjectionMixin
from .smart_loop_progress import ProgressAssessMixin
class SmartLoop(
    GoalDecomposeMixin,
    OutlineInjectionMixin,
    ProgressAssessMixin,
):
    """
    Goal-driven autonomous execution loop.

    Flow:
    1. ANALYZE: Deep LLM analysis of what the user really wants
    2. DECOMPOSE: Break the goal into a prioritized task queue
    3. EXECUTE: Run tasks (parallel for independent, serial for dependent)
    4. OBSERVE/REFLECT: Between iterations, observe state changes, update memory
    5. ASSESS: After each batch, check if the goal is achieved
    6. REPLAN: If not achieved, plan next tasks and continue
    7. REPORT: Rich metadata with progress log in final result
    """

    MAX_ITERATIONS = 40

    # v7.4 P4: Parallelism is now decided by resource read/write declarations in
    # task/task_resources.py (INTENT_RESOURCES), not by a hard-coded intent list.
    # See ProgressAssessMixin._group_parallel_batches.

    # Intent-to-context-key mapping for context propagation
    INTENT_TO_CONTEXT_KEY = {
        "generate_worldview": "worldview",
        "update_canon": "canon_os",
        "generate_roles": "roles",
        "modify_roles": "roles",
        "generate_timeline": "timeline",
        "generate_outline": "outline",
        "split_outline": "outline",
        "generate_plot": "plot",
    }

    SECTION_FILE_NAMES = {
        "outline": "outline.json",
        "roles": "characters.json",
        "worldview": "worldviews.json",
        "timeline": "timelines.json",
    }

    def __init__(self, orchestrator=None):
        self.orch = orchestrator
        self._state: Optional[LoopState] = None
        self._llm_fn = orchestrator._llm_fn if orchestrator else None
        self._async_llm_fn: Optional[Callable[[str, str], Awaitable[str]]] = None
        if orchestrator and hasattr(orchestrator, "_stage_async_llm_fn"):
            try:
                self._async_llm_fn = orchestrator._stage_async_llm_fn("smart_loop")
            except Exception as e:
                _logger.debug(f"SmartLoop async LLM unavailable: {e}")
        self._progress_log: List[Dict] = []
        self._phase_history: List[Dict] = []
        self._progress_callback: Optional[Any] = None
        self._cancel_requested = False
        self._chapters_cleared = False

    async def _call_llm_async(self, system: str, user: str) -> str:
        """Use native async LLM when available; keep sync callers compatible."""
        if self._async_llm_fn:
            return await self._async_llm_fn(system, user)
        if self._llm_fn:
            return await asyncio.to_thread(self._llm_fn, system, user)
        raise RuntimeError("SmartLoop LLM is not configured")

    # ================================================================
    # Main entry point
    # ================================================================

    async def execute(
        self,
        user_message: str,
        context: Optional[Dict[str, Any]] = None,
        progress_callback: Optional[Any] = None,
    ) -> Dict[str, Any]:
        """
        Execute the smart loop. Returns final result dict with rich metadata.

        Args:
            user_message: The user's input message
            context: Optional context dict (novel_title, worldview, roles, etc.)
            progress_callback: Optional async callable(dict) for real-time progress events
        """
        context = context or {}
        run_id = self._init_run(context, progress_callback)
        _logger.info(f"Starting {run_id}, input: {user_message[:200]}")

        # Phase 1: Analyze goal
        await self._record_phase("analyzing")
        goal = await self._analyze_goal(user_message, context)
        _logger.info(f"Goal: {goal.primary_goal} [{goal.goal_type}]")
        await self._emit_progress({
            "type": "goal_analysis",
            "goal": goal.to_dict(),
        })

        # Phase 2: Decompose into task queue
        await self._record_phase("planning")
        task_queue = await self._decompose_tasks(goal, user_message, context)
        _logger.info(f"{len(task_queue)} tasks planned")

        try:
            max_failure_replans = max(0, int(context.get("max_replan", 2)))
        except (TypeError, ValueError):
            max_failure_replans = 2

        self._state = LoopState(
            run_id=run_id, goal=goal, task_queue=task_queue,
            started_at=datetime.now().isoformat(),
            max_failure_replans=max_failure_replans,
        )

        # Phase 3: Execution loop
        all_results: List[Dict] = []
        while self._state.iteration < self.MAX_ITERATIONS:
            self._state.iteration += 1
            await self._record_phase("executing")
            if not await self._run_iteration(all_results, context):
                break

        return await self._finalize_run(all_results)

    def _init_run(self, context: Dict[str, Any], progress_callback: Optional[Any]) -> str:
        """Reset per-run instance state; returns the new run_id."""
        self._context = context  # store for _build_result
        self._progress_log = []
        self._phase_history = []
        self._progress_callback = progress_callback
        self._cancel_requested = False
        self._chapters_cleared = False
        return f"loop_{datetime.now().strftime('%Y%m%d%H%M%S')}_{uuid.uuid4().hex[:6]}"

    async def _run_iteration(self, all_results: List[Dict], context: Dict[str, Any]) -> bool:
        """One execution-loop iteration. Returns False to stop the loop."""
        # Check for cancellation
        if self._cancel_requested:
            self._state.stop_reason = "cancelled"
            await self._emit_progress({"type": "cancelled", "reason": "user_cancelled"})
            return False

        if self._state.goal_achieved:
            self._state.stop_reason = "goal_achieved"
            return False

        # Get ready tasks, group independent ones for parallel execution
        ready = self._get_ready_tasks()
        if not ready:
            return await self._assess_and_replan(all_results, context)

        # #8: Execute independent tasks in parallel, dependent ones serial
        batches = self._group_parallel_batches(ready)
        for batch in batches:
            batch_results = await self._execute_batch(batch, context)
            all_results.extend(batch_results)

            # #7: After each batch, check goals/conflicts
            await self._check_phase2_modules(context)

        # #5: Observe/Reflect at end of each iteration
        await self._observe_and_reflect(context)
        return True

    async def _assess_and_replan(self, all_results: List[Dict], context: Dict[str, Any]) -> bool:
        """No ready tasks: assess progress, then replan or stop. Returns False to stop the loop."""
        await self._record_phase("assessing")
        assessment = await self._assess_progress(all_results, context)

        if assessment.get("goal_achieved", False):
            self._state.goal_achieved = True
            self._state.stop_reason = "goal_achieved"
            return False

        has_failures = bool(self._state.failed_tasks)
        has_contract_failure = any(
            (task.failure or {}).get("type") == "contract_violation"
            for task in self._state.failed_tasks
        )
        if has_failures and (
            has_contract_failure
            or self._state.failure_replan_count >= self._state.max_failure_replans
        ):
            self._state.stop_reason = "needs_clarification"
            return False

        new_tasks = await self._replan(assessment, all_results, context)
        if new_tasks:
            _logger.info(f"+{len(new_tasks)} replanned tasks")
            for t in new_tasks:
                self._state.task_queue.append(t)
            self._state._replan_task_ids = [t.id for t in new_tasks]
            self._state.consecutive_replan_failures += 1
            if has_failures:
                self._state.failure_replan_count += 1
            await self._observe_and_reflect(context)
            return True
        if not has_failures:
            self._record_assessment_failure(assessment)
        self._state.stop_reason = "needs_clarification"
        return False

    async def _finalize_run(self, all_results: List[Dict]) -> Dict[str, Any]:
        """Settle stop_reason, record done, build and emit the final result."""
        if self._state.iteration >= self.MAX_ITERATIONS and not self._state.goal_achieved:
            if self._state.failed_tasks or self._state.failure_records:
                self._state.stop_reason = "needs_clarification"
            elif not self._state.stop_reason:
                self._state.stop_reason = "max_iterations"

        await self._record_phase("done")
        final_result = self._build_result(all_results)
        await self._emit_progress({
            "type": "result",
            "success": final_result.get("success", False),
            "goal_achieved": self._state.goal_achieved if self._state else False,
            "output": final_result.get("output", {}),
            "metadata": final_result.get("metadata", {}),
        })
        return final_result

    # ================================================================
    # Phase 1: Goal Analysis
    # ================================================================

    async def _execute_batch(self, batch: List[LoopTask], context: Dict) -> List[Dict]:
        """Execute a batch of tasks (single serial or multiple parallel)."""
        results = []

        # Emit task_start for all tasks in the batch
        for task in batch:
            await self._emit_progress({
                "type": "task_start",
                "task": {"id": task.id, "intent": task.intent, "description": task.description},
                "iteration": self._state.iteration if self._state else 0,
            })

        if len(batch) == 1:
            task = batch[0]
            result = await self._execute_single_task(task, context)
            results.append(result)
            self._log_progress(task, result)
            await self._emit_task_result(task, result)
        else:
            # #8: Run independent tasks in parallel
            coros = [self._execute_single_task(t, context) for t in batch]
            parallel_results = await asyncio.gather(*coros, return_exceptions=True)

            for task, result in zip(batch, parallel_results):
                if isinstance(result, Exception):
                    result = {"success": False, "task_intent": task.intent,
                              "task_description": task.description, "error": str(result)}
                results.append(result)
                self._log_progress(task, result)
                await self._emit_task_result(task, result)

        # Update context for each result
        for task, result in zip(batch, results):
            self._update_context_from_result(context, task, result)

        return results

    async def _execute_single_task(self, task: LoopTask, context: Dict) -> Dict:
        """
        #2: Execute a task, passing override_intent to skip redundant intent re-detection.
        """
        contract = self._execution_contract_from_context(context)
        violation = self._task_contract_violation(task, contract)
        if violation:
            return {
                "success": False,
                "task_intent": task.intent,
                "task_description": task.description,
                "output": {},
                "error": violation,
                "failure": {
                    "type": "contract_violation",
                    "failed_step": task.intent,
                    "reason": violation,
                    "violated_constraint": violation,
                    "target_asset": (contract.get("target_assets") or [""])[0],
                },
            }
        try:
            _logger.info(f"_execute_single_task: intent={task.intent}, context keys={list(context.keys())}, roles_len={len(str(context.get('roles', '')))}")
            if task.intent == "delete_chapter":
                return self._execute_delete_chapter(task, context)

            # For write_chapter tasks, inject chapter-specific outline data + scene plan
            task_context = dict(context)
            if contract:
                task_context["execution_contract"] = dict(contract)
                task_context["goal_constraints"] = self._dedupe_contract_values(
                    list(task_context.get("goal_constraints") or [])
                    + list(contract.get("constraints") or [])
                )
            if task.intent == "write_chapter":
                await self._inject_chapter_outline_async(task, task_context)
                self._inject_scene_plan(task, task_context)
                if task_context.get("_outline_item_index") == -1:
                    return {
                        "success": False,
                        "task_intent": task.intent,
                        "task_description": task.description,
                        "output": {},
                        "error": f"提纲中没有对应章节，当前提纲共{len(task_context.get('outline',''))}项",
                    }
                # Clear old chapter files on first write of a volume regeneration.
                # 单章请求（estimated_chapters<=1）绝不清卷；清理走回收目录，不硬删。
                if (self._state and self._state.goal.target_volume
                        and self._state.goal.estimated_chapters > 1
                        and not self._chapters_cleared):
                    self._chapters_cleared = True
                    work_path = task_context.get("work_path", "")
                    if work_path:
                        moved = self._clear_chapter_files(work_path)
                        if moved:
                            _logger.info(f"Moved {moved} old chapter files to .novel/trash for regeneration of {self._state.goal.target_volume}")
            constraint_prompt = self._contract_constraint_prompt(contract)
            task_input = task.description
            if constraint_prompt:
                task_input = f"{task.description}\n\n【执行约束】\n{constraint_prompt}"
                task_context["goal_constraint_prompt"] = constraint_prompt
            result = await self.orch.process_user_input(
                user_input=task_input,
                context=task_context,
                override_intent=task.intent,  # #2: skip planner re-detection
            )
            return {
                "success": result.success,
                "task_intent": task.intent,
                "task_description": task.description,
                "output": result.output,
                "error": result.error,
                "metadata": result.metadata,
            }
        except Exception as e:
            _logger.error(f"Task error: {e}")
            return {
                "success": False,
                "task_intent": task.intent,
                "task_description": task.description,
                "output": {},
                "error": str(e),
            }

    @staticmethod
    def _execution_contract_from_context(context: Dict[str, Any]) -> Dict[str, Any]:
        packet = context.get("decision_packet") if isinstance(context, dict) else None
        if not isinstance(packet, dict):
            return {}
        contract = packet.get("execution_contract")
        fallback = {
            "target_assets": list(packet.get("target_assets") or []),
            "constraints": list(packet.get("constraints") or []),
            "forbidden_actions": list(packet.get("forbidden_actions") or []),
            "risk_level": str(packet.get("risk_level") or "low"),
        }
        if not isinstance(contract, dict):
            return fallback
        return {
            "target_assets": list(contract.get("target_assets") or fallback["target_assets"]),
            "constraints": list(contract.get("constraints") or fallback["constraints"]),
            "forbidden_actions": list(
                contract.get("forbidden_actions") or fallback["forbidden_actions"]
            ),
            "risk_level": str(contract.get("risk_level") or fallback["risk_level"]),
        }

    @classmethod
    def _task_contract_violation(cls, task: LoopTask, contract: Dict[str, Any]) -> str:
        if not contract:
            return ""
        constraints = set(contract.get("constraints") or [])
        forbidden = set(contract.get("forbidden_actions") or [])
        if "limit_changes_to_requested_assets" in constraints:
            allowed_assets = set(contract.get("target_assets") or [])
            task_asset = cls._target_asset_for_intent(task.intent)
            if allowed_assets and task_asset and task_asset not in allowed_assets:
                return f"任务 {task.intent} 超出 execution contract 允许的资产范围"
        if task.intent in cls.SIDE_EFFECTING_INTENTS and (
            "readonly_analysis" in constraints or "no_modify_assets" in forbidden
        ):
            return f"任务 {task.intent} 违反只读/禁止修改约束"
        overwrite_intents = {
            "rewrite_text", "update_canon", "modify_roles", "generate_worldview",
            "generate_roles", "generate_outline", "generate_timeline", "split_outline",
        }
        if task.intent in overwrite_intents and "overwrite_existing_assets" in forbidden:
            return f"任务 {task.intent} 违反禁止覆盖现有资产约束"
        if task.intent == "generate_worldview" and "modify_public_worldview" in forbidden:
            return "任务 generate_worldview 违反禁止修改公开世界观约束"
        if task.intent == "generate_roles" and "regenerate_characters" in forbidden:
            return "任务 generate_roles 违反禁止重新生成角色约束"
        if task.intent in overwrite_intents and "regenerate_existing_assets" in forbidden:
            return f"任务 {task.intent} 违反禁止整体重新生成约束"
        return ""

    @staticmethod
    def _dedupe_contract_values(values: List[str]) -> List[str]:
        return list(dict.fromkeys(str(value) for value in values if str(value or "").strip()))

    def _record_assessment_failure(self, assessment: Dict[str, Any]) -> None:
        if not self._state:
            return
        pending = self._state.task_queue[0] if self._state.task_queue else None
        reason = str(assessment.get("reason") or "进度评估未通过且无法生成安全的下一步")
        record = {
            "type": "assessment_failure",
            "failed_step": pending.intent if pending else "assess_progress",
            "reason": reason,
            "violated_constraint": "",
            "target_asset": self._target_asset_for_intent(pending.intent) if pending else "",
            "task_id": pending.id if pending else "",
            "root_task_id": pending.id if pending else "assessment",
            "replan_round": self._state.failure_replan_count,
            "recovered": False,
        }
        if not any(
            existing.get("type") == record["type"] and existing.get("reason") == reason
            for existing in self._state.failure_records
        ):
            self._state.failure_records.append(record)

    @staticmethod
    def _contract_constraint_prompt(contract: Dict[str, Any]) -> str:
        labels = {
            "no_early_truth_reveal": "不得提前揭露隐藏真相",
            "public_worldview_readonly": "公开世界观只读，不得修改",
            "limit_changes_to_requested_assets": "修改范围仅限用户明确指定的资产",
            "readonly_analysis": "只允许分析和查询，不得写入或修改资产",
        }
        lines = [
            labels.get(str(item), str(item))
            for item in (contract.get("constraints") or [])
            if str(item or "").strip()
        ]
        return "\n".join(f"- {line}" for line in dict.fromkeys(lines))

    def get_state(self) -> Optional[Dict]:
        return self._state.to_dict() if self._state else None
