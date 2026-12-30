"""ProgressAssessMixin — extracted from smart_loop.py."""

from ..core.chapter_number import chapter_order_from_data
from ..core.chapter_number import parse_chapter_number
from ..core.json_utils import extract_json
from ..core.storage import read_file_safe
from ..core.storage import write_file
from ..outline_model import OutlineDoc, flatten_outline_items
from .smart_loop_types import GoalAnalysis
from .smart_loop_types import LoopTask
from .task_resources import task_profile
from datetime import datetime
from typing import Any
from typing import Dict
from typing import List
from typing import Optional
import asyncio
import json
import re
import uuid
from ..core.logger import get_logger as _get_logger
_logger = _get_logger("task.smart_loop")


class ProgressAssessMixin:
    SIDE_EFFECTING_INTENTS = frozenset({
        "write_chapter", "rewrite_text", "update_canon", "generate_worldview",
        "generate_roles", "modify_roles", "generate_outline", "generate_timeline",
        "split_outline", "delete_chapter",
    })

    def _log_progress(self, task: LoopTask, result: Dict) -> None:
        """#4: Record progress for visibility."""
        entry = {
            "timestamp": datetime.now().isoformat(),
            "iteration": self._state.iteration if self._state else 0,
            "intent": task.intent,
            "description": task.description,
            "success": result.get("success", False),
            "summary": str(result.get("output", {}).get("raw_response", ""))[:120] if result.get("success") else "",
            "error": result.get("error", "") if not result.get("success") else "",
        }
        self._progress_log.append(entry)

        if result.get("success"):
            task.status = "completed"
            task.result = result
            if self._state:
                self._state.completed_tasks.append(task)
                if task in self._state.task_queue:
                    self._state.task_queue.remove(task)
                # Reset replan failure counter when any replan task succeeds
                if task.id in self._state._replan_task_ids:
                    self._state.consecutive_replan_failures = 0
                    self._state._replan_task_ids = []
                if task.replan_of:
                    root_id = task.replan_of
                    self._state.failed_tasks = [
                        failed for failed in self._state.failed_tasks
                        if failed.id != root_id and failed.replan_of != root_id
                    ]
                    for record in self._state.failure_records:
                        if record.get("root_task_id") == root_id:
                            record["recovered"] = True
            _logger.info(f"✓ [{task.intent}] {task.description}")
        else:
            # #6: Smarter failure recovery
            handled = self._handle_task_failure(task, result)
            if not handled:
                task.status = "failed"
                task.error = result.get("error", "Unknown")
                failure = dict(result.get("failure") or {})
                failure.setdefault("type", "execution_failure")
                failure.setdefault("failed_step", task.intent)
                failure.setdefault("reason", task.error)
                failure.setdefault("violated_constraint", "")
                failure.setdefault("target_asset", self._target_asset_for_intent(task.intent))
                task.failure = failure
                if self._state:
                    root_id = task.replan_of or task.id
                    if task.replan_of:
                        self._state.failed_tasks = [
                            failed for failed in self._state.failed_tasks
                            if failed.id != root_id and failed.replan_of != root_id
                        ]
                    self._state.failed_tasks.append(task)
                    self._state.failure_records.append({
                        **failure,
                        "task_id": task.id,
                        "root_task_id": root_id,
                        "replan_round": self._state.failure_replan_count,
                        "recovered": False,
                    })
                    if task in self._state.task_queue:
                        self._state.task_queue.remove(task)
            _logger.error(f"✗ [{task.intent}] {task.description}: {task.error}")

    # #6: Smarter failure recovery with 3 strategies
    def _handle_task_failure(self, task: LoopTask, result: Dict) -> bool:
        """
        Retry strategies:
        1. First retry: same task, different wording (may trigger different LLM path)
        2. Second retry: simplified task (ask for basic output, minimal formatting)
        3. Beyond: mark as failed, let replan handle it
        """
        if (result.get("failure") or {}).get("type") == "contract_violation":
            return False
        if task.intent in self.SIDE_EFFECTING_INTENTS:
            return False
        if task.retry_count >= task.max_retries:
            return False

        task.retry_count += 1
        strategy = task.retry_count

        if strategy == 1:
            task.description = f"请用简洁的方式完成以下任务（返回纯JSON格式）：{task.description}"
            task.status = "pending"
            _logger.info(f"Retry #{strategy}: reworded task description")
        elif strategy == 2:
            simplified = {
                "generate_worldview": "请生成一个基本的世界观设定，包含世界名称、背景时代和基本规则（返回JSON）",
                "generate_roles": "请生成主角的基本信息，包含姓名、身份和性格（返回JSON）",
                "generate_outline": "请生成一个简单的故事大纲，包含开端、发展、高潮、结局（返回JSON）",
                "write_chapter": "请写一段故事正文，不需要复杂格式，直接讲述情节",
                "check_consistency": "请检查内容是否有明显矛盾，列出发现的问题",
            }
            fallback = f"请完成以下任务（尽可能简洁）：{task.description[:50]}"
            task.description = simplified.get(task.intent, fallback)
            task.status = "pending"
            _logger.info(f"Retry #{strategy}: simplified task")
        else:
            return False

        return True

    @staticmethod
    def _target_asset_for_intent(intent: str) -> str:
        return {
            "write_chapter": "chapter",
            "rewrite_text": "chapter",
            "delete_chapter": "chapter",
            "update_canon": "canon_os",
            "generate_worldview": "public_worldview",
            "generate_roles": "characters",
            "modify_roles": "characters",
            "generate_outline": "outline",
            "split_outline": "outline",
            "generate_timeline": "timeline",
        }.get(intent, "")

    def _get_ready_tasks(self) -> List[LoopTask]:
        """Get tasks whose dependencies are satisfied."""
        if not self._state:
            return []

        completed_ids = {t.id for t in self._state.completed_tasks}
        completed_intents = {t.intent for t in self._state.completed_tasks}
        completed_descriptions = [ct.description for ct in self._state.completed_tasks]
        chapters_written = sum(1 for t in self._state.completed_tasks if t.intent == "write_chapter")
        ready = []

        for task in self._state.task_queue:
            if task.status != "pending":
                continue
            deps_satisfied = True
            for dep in task.dependencies:
                dep_matched = any(
                    dep == ct.id or dep in ct.description or dep == ct.intent
                    for ct in self._state.completed_tasks
                )
                # Fuzzy aggregate match: LLM often generates descriptions like
                # "撰写第一卷第1章至第12章正文内容" as deps, which won't match
                # individual "写第N章" descriptions. Parse chapter range from dep.
                if not dep_matched and "write_chapter" in completed_intents:
                    range_match = re.findall(r'第(\d+)章', dep)
                    if len(range_match) >= 2:
                        needed = int(range_match[-1])
                        if chapters_written >= needed:
                            dep_matched = True
                    elif range_match and chapters_written > 0:
                        dep_matched = True
                if not dep_matched:
                    deps_satisfied = False
                    _logger.info(f"Task '{task.description[:60]}' blocked: dep='{dep}' not satisfied. "
                          f"Completed intents: {completed_intents}")
                    break
            if deps_satisfied:
                ready.append(task)
            elif task.dependencies:
                _logger.info(f"Task '{task.description[:60]}' ({task.intent}) waiting for deps: {task.dependencies}")

        ready.sort(key=lambda t: t.priority)
        return ready

    # #8 / v7.4 P4: Group independent tasks for parallel execution using
    # resource read/write declarations instead of hard-coded intent groups.
    def _group_parallel_batches(self, ready: List[LoopTask]) -> List[List[LoopTask]]:
        """Group tasks into batches; only resource-independent tasks share a batch.

        A task joins the current batch only when its resource profile does not
        conflict with any task already in the batch (disjoint writes, no
        read/write overlap, both sides parallel-safe) AND it has no dependency
        on a batch member. Unknown intents are conservatively serialized.
        """
        if len(ready) <= 1:
            return [ready] if ready else []

        batches: List[List[LoopTask]] = []
        current_batch = [ready[0]]

        for task in ready[1:]:
            task_prof = task_profile(task)

            conflict_reason = ""
            for bt in current_batch:
                if task_prof.conflicts_with(task_profile(bt)):
                    conflict_reason = task_prof.conflict_reason(task_profile(bt))
                    break

            has_dep_on_batch = any(
                dep in bt.description or dep == bt.intent or dep == bt.id
                for bt in current_batch
                for dep in task.dependencies
            )

            if not conflict_reason and not has_dep_on_batch:
                _logger.info(
                    f"Batch parallel: '{task.intent}' joins batch with "
                    f"'{current_batch[0].intent}' (independent resources)"
                )
                current_batch.append(task)
            else:
                why = "dependency" if has_dep_on_batch else conflict_reason
                _logger.info(
                    f"Batch serial: '{task.intent}' starts a new batch after "
                    f"'{current_batch[-1].intent}' (reason={why})"
                )
                batches.append(current_batch)
                current_batch = [task]

        batches.append(current_batch)
        return batches

    # ================================================================
    # #5: Observe & Reflect between iterations
    # ================================================================

    async def _observe_and_reflect(self, context: Dict) -> None:
        """Observe state changes and reflect between iterations."""
        if not self.orch:
            return
        try:
            loop = getattr(self.orch, 'runtime_loop', None)
            if loop and self._state:
                obs = await loop.observe(f"循环第{self._state.iteration}轮后的状态")
                if self._state.completed_tasks:
                    last_task = self._state.completed_tasks[-1]
                    summary = ""
                    if last_task.result:
                        summary = last_task.result.get("output", {}).get("raw_response", "")[:200]
                    try:
                        await loop.reflect(type('Result', (), {
                            'success': True,
                            'output_text': summary,
                            'output_summary': last_task.description,
                        })())
                    except Exception:
                        pass
                try:
                    mm = getattr(self.orch, 'memory_manager', None)
                    if mm:
                        mm.consolidate()
                except Exception:
                    pass
        except Exception as e:
            _logger.warning(f"Observe/reflect skipped: {e}")

    # ================================================================
    # #7: Phase 2 module checks
    # ================================================================

    async def _check_phase2_modules(self, context: Dict) -> None:
        """Check goal progress and conflict escalation between iterations."""
        if not self.orch:
            return

        try:
            gm = getattr(self.orch, 'goal_manager', None)
            if gm and self.orch.work_id:
                goals = gm.get_all_work_goals(self.orch.work_id)
                stalled = [g for g in goals if getattr(g, 'status', '') == 'active'
                          and getattr(g, 'progress', 0) < 0.3]
                if stalled:
                    _logger.info(f"{len(stalled)} stalled goals detected")
        except Exception as e:
            _logger.warning(f"Goal check skipped: {e}")

        try:
            cm = getattr(self.orch, 'conflict_manager', None)
            if cm and self.orch.work_id:
                escalated = cm.check_escalation_triggers(
                    self.orch.work_id,
                    getattr(self.orch, 'story_state', None),
                )
                if escalated:
                    _logger.info(f"{len(escalated)} conflicts escalated")
        except Exception as e:
            _logger.warning(f"Conflict check skipped: {e}")

    # ================================================================
    # #3: Context propagation
    # ================================================================

    def _update_context_from_result(self, context: Dict, task: LoopTask, result: Dict) -> None:
        """
        Deep context merging: propagate task results so subsequent tasks see prior output.
        Handles chapters, sections, and all content types.
        """
        output = result.get("output", {}) if result.get("success") else {}
        sections = output.get("sections", {})

        key = self.INTENT_TO_CONTEXT_KEY.get(task.intent)
        if key:
            raw = output.get("raw_response", "")
            if not raw and key in sections:
                raw = sections[key]
            if raw:
                context[key] = raw
                _logger.info(f"context['{key}'] updated ({len(str(raw))} chars)")

        # Handle chapters: accumulate into recent_chapters
        if task.intent == "delete_chapter" and result.get("success"):
            chapters = output.get("chapters")
            if isinstance(chapters, list):
                context["chapters"] = chapters
                context["chapter_count"] = len(chapters)

        if task.intent == "write_chapter" and result.get("success"):
            output = result.get("output", {})
            content = output.get("content") or output.get("raw_response", "")
            summary = output.get("summary", "")
            if content:
                metadata = output.get("metadata") if isinstance(output.get("metadata"), dict) else {}
                chapter_no = (
                    parse_chapter_number(output.get("chapter_id"))
                    or parse_chapter_number(metadata.get("chapter_id"))
                    or parse_chapter_number(task.description)
                    or len(context.get("chapters") or []) + 1
                )
                title = output.get("title") or context.get("chapter_title") or f"第{chapter_no}章"
                chapter_snapshot = {
                    "title": title,
                    "content": content[:2000],
                    "summary": summary,
                    "order": chapter_no,
                    "chapter_id": chapter_no,
                }
                chapters = context.setdefault("chapters", [])
                if isinstance(chapters, list):
                    replaced = False
                    for idx, chapter in enumerate(chapters):
                        if chapter_order_from_data(chapter, idx + 1) == chapter_no:
                            chapters[idx] = {**chapter, **chapter_snapshot}
                            replaced = True
                            break
                    if not replaced:
                        chapters.append(chapter_snapshot)
                    chapters.sort(key=lambda item: chapter_order_from_data(item, 0))

                ch_list = context.setdefault("recent_chapters", [])
                ch_list.append(chapter_snapshot)
                context["chapter_count"] = len(chapters) if isinstance(chapters, list) else len(ch_list)
                context["chapter_excerpt"] = content[:1500]
                _logger.info(f"context['recent_chapters'] now has {len(ch_list)} chapters")

        # Handle sections: merge all generated sections into context
        for section_key, section_content in sections.items():
            if section_content:
                context[section_key] = section_content
        persisted_sections = self._persist_structured_sections(context, sections)
        outline_payload = persisted_sections.get("outline")
        if outline_payload:
            context["outline"] = json.dumps(outline_payload, ensure_ascii=False)

        if task.intent == "generate_roles":
            context["characters_data"] = output.get("raw_response", "")

    def _persist_structured_sections(self, context: Dict, sections: Dict[str, Any]) -> Dict[str, Any]:
        work_path = context.get("work_path") or context.get("project_path")
        if not work_path or not isinstance(sections, dict):
            return {}
        from pathlib import Path
        root = Path(str(work_path)).expanduser()
        persisted: Dict[str, Any] = {}
        for section_name, value in sections.items():
            file_name = self.SECTION_FILE_NAMES.get(str(section_name))
            if not file_name:
                continue
            parsed = self._section_payload(str(section_name), value)
            if parsed is None:
                continue
            try:
                file_path = root / file_name
                if str(section_name) == "outline":
                    # 合并进旧大纲并落 v2 嵌套（保留其它章节，按章号覆盖）
                    doc = OutlineDoc.load(file_path)
                    doc.merge_chapters(OutlineDoc.from_raw(parsed).iter_chapters())
                    doc.save(file_path)
                    parsed = doc.to_dict()
                    # spec §2：大纲落盘 → 收编结构化字段中的未注册角色（非致命，同步路径不 emit 事件）
                    try:
                        from ..character.outline_enroll import enroll_outline_characters
                        work_id = context.get("work_id") or getattr(self.orch, "work_id", None)
                        enrolled = enroll_outline_characters(
                            str(root), work_id, getattr(self.orch, "world_state_db", None), doc
                        )
                        if enrolled["enrolled"]:
                            _logger.info(f"SmartLoop outline_enroll: 收编大纲角色 {enrolled['enrolled']}")
                    except Exception as exc:
                        _logger.warning(f"SmartLoop outline_enroll 失败（非致命）: {exc}")
                else:
                    write_file(file_path, parsed)
                persisted[str(section_name)] = parsed
                _logger.info(f"SmartLoop persisted {section_name} to {file_path}")
            except Exception as exc:
                _logger.warning(f"SmartLoop persist section failed ({section_name}): {exc}")
        return persisted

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
        except Exception:
            return {"raw": text}

    # ================================================================
    # Phase 4: Progress Assessment
    # ================================================================

    async def _assess_progress(self, results: List[Dict], context: Dict) -> Dict:
        """Assess whether the goal has been achieved."""
        if not self._state:
            return {"goal_achieved": True}

        goal = self._state.goal
        completed = len(self._state.completed_tasks)
        failed = len(self._state.failed_tasks)
        pending = len(self._state.task_queue)
        chapters_written = sum(1 for t in self._state.completed_tasks if t.intent == "write_chapter")

        # Direct chapter-counting logic for any goal type that involves chapter writing
        if goal.estimated_chapters > 0:
            written_orders = self._written_chapter_orders(context)
            target_numbers = self._target_chapter_numbers_for_goal(goal, context, include_existing=True)
            if written_orders:
                target_set = set(target_numbers)
                actual_written = len([order for order in written_orders if order in target_set])
                missing_numbers = [number for number in target_numbers if number not in written_orders]
            else:
                actual_written = chapters_written
                missing_numbers = target_numbers[chapters_written:]
            if not missing_numbers and pending == 0:
                return {"goal_achieved": True, "reason": f"已完成{actual_written}章，达到目标"}
            if not missing_numbers and pending > 0:
                # All chapters written but some non-write tasks still pending
                # Let them execute — don't LLM reassess (which would hallucinate extra chapters)
                return {"goal_achieved": False, "reason": f"已写完{actual_written}章，等待{pending}个后续任务完成"}
            if pending == 0 and missing_numbers:
                remaining = len(missing_numbers)
                next_steps = [
                    f"写第{chapter_no}章（共需{goal.estimated_chapters}章）"
                    for chapter_no in missing_numbers[:5]
                ]
                return {
                    "goal_achieved": False,
                    "reason": f"还需写{remaining}章（已完成{actual_written}/{goal.estimated_chapters}）",
                    "next_steps": next_steps,
                }

        if pending == 0 and failed == 0:
            # If outline has more items than chapters written, re-plan remaining chapters
            if (goal.goal_type in ("write_chapters", "revise_content")
                    and not (goal.target_chapter_start and goal.target_chapter_end)
                    and chapters_written > 0):
                outline_count = 0
                outline_val = context.get("outline", "")
                if outline_val and isinstance(outline_val, str):
                    try:
                        outline_data = json.loads(outline_val)
                        outline_count = len(flatten_outline_items(outline_data))
                    except (json.JSONDecodeError, TypeError):
                        pass
                written_orders = self._written_chapter_orders(context)
                missing_numbers = (
                    self._target_chapter_numbers(context, outline_count)
                    if written_orders else list(range(chapters_written + 1, outline_count + 1))
                )
                if missing_numbers:
                    remaining = len(missing_numbers)
                    actual_written = (
                        len([order for order in written_orders if 1 <= order <= outline_count])
                        if written_orders else chapters_written
                    )
                    return {
                        "goal_achieved": False,
                        "reason": f"大纲有{outline_count}章，只完成了{actual_written}章，还需写{remaining}章",
                        "next_steps": [
                            f"写第{chapter_no}章（共{outline_count}章）"
                            for chapter_no in missing_numbers[:5]
                        ],
                    }
            return {"goal_achieved": True, "reason": "所有任务已完成"}

        if pending == 0 and failed > 0:
            return {
                "goal_achieved": False,
                "reason": f"{failed}个任务失败",
                "failed_intents": [t.intent for t in self._state.failed_tasks],
            }

        if completed >= 3 and self._llm_fn and goal.goal_type != "write_chapters":
            if self._state.consecutive_replan_failures >= 2:
                _logger.error(f"Stopping: {self._state.consecutive_replan_failures} consecutive replan cycles all failed")
                return {"goal_achieved": False, "reason": "replan循环中所有任务持续失败，停止以避免无限循环"}
            try:
                data = self._extract_json(await self._call_llm_async(
                    "你是小说创作进度评估专家。判断当前进度是否已达到用户目标。",
                    self._format_assessment_prompt(goal),
                ))
                if data:
                    return data
            except Exception as e:
                _logger.error(f"LLM assess failed: {e}")

        return {"goal_achieved": False, "reason": f"还有{pending}个任务待执行"}

    def _format_assessment_prompt(self, goal: GoalAnalysis) -> str:
        completed_lines = "\n".join(
            f"- [{t.intent}] {t.description}: ✓"
            for t in self._state.completed_tasks[-5:]
        ) if self._state else ""
        failed_lines = "\n".join(
            f"- [{t.intent}] {t.description}: {t.error}"
            for t in self._state.failed_tasks
        ) if self._state else ""

        return f"""用户目标：{goal.primary_goal}
成功标准：{goal.success_criteria}
已完成：{completed_lines or '无'}
失败：{failed_lines or '无'}
待执行：{len(self._state.task_queue) if self._state else 0}个
判断目标是否已达成，未达成则列出下一步。返回JSON：{{"goal_achieved":true/false,"reason":"...","next_steps":[...]}}"""

    # ================================================================
    # Phase 5: Replanning
    # ================================================================

    def _is_self_repair_step(self, step: str) -> bool:
        """Filter out hallucinated self-repair steps that attempt to fix tools/code."""
        repair_keywords = ["修复", "参数格式", "报错", "工具", "调试", "重试",
                           "fix", "debug", "error", "retry"]
        return any(kw in step.lower() for kw in repair_keywords)

    async def _llm_reflect(
        self,
        failure_record: Dict[str, Any],
        contract: Dict[str, Any],
    ) -> Dict[str, Any]:
        """Explain one failure without changing its execution contract."""
        if not (self._llm_fn or self._async_llm_fn):
            return {}
        system = (
            "你是小说创作任务失败分析器。根据失败事实提出一次最小调整。"
            "不得改变目标资产、扩大操作范围或绕过执行契约。只返回 JSON。"
        )
        user = (
            f"失败记录：{json.dumps(failure_record, ensure_ascii=False, default=str)}\n"
            f"执行契约：{json.dumps(contract, ensure_ascii=False, default=str)}\n"
            '返回：{"root_cause":"...","next_action_hint":"...","keep_or_drop_step":"keep|drop"}'
        )
        try:
            data = extract_json(await self._call_llm_async(system, user))
        except Exception as exc:
            _logger.warning(f"LLM failure reflection unavailable, using deterministic replan: {exc}")
            return {}
        if not isinstance(data, dict):
            return {}
        return {
            "root_cause": str(data.get("root_cause") or "").strip(),
            "next_action_hint": str(data.get("next_action_hint") or "").strip(),
            "keep_or_drop_step": str(data.get("keep_or_drop_step") or "keep").strip().lower(),
        }

    async def _replan(self, assessment: Dict, results: List[Dict], context: Dict) -> List[LoopTask]:
        """Plan additional tasks when goal isn't achieved."""
        del results
        contract = self._execution_contract_from_context(context)
        if self._state and self._state.failed_tasks:
            tasks = []
            for failed in list(self._state.failed_tasks):
                if (failed.failure or {}).get("type") == "contract_violation":
                    continue
                failure_record = {
                    **dict(failed.failure or {}),
                    "task_id": failed.id,
                    "intent": failed.intent,
                    "description": failed.description,
                    "reason": (failed.failure or {}).get("reason") or failed.error,
                }
                reflection = await self._llm_reflect(failure_record, contract)
                if reflection:
                    for record in self._state.failure_records:
                        if record.get("task_id") == failed.id or record.get("root_task_id") == failed.id:
                            record["reflection"] = dict(reflection)
                    if reflection.get("keep_or_drop_step") == "drop":
                        continue
                description = failed.description
                if reflection.get("next_action_hint"):
                    description = (
                        f"{failed.description}\n"
                        f"失败根因：{reflection.get('root_cause') or failed.error}\n"
                        f"调整方式：{reflection['next_action_hint']}"
                    )
                task = LoopTask(
                    id=f"task_{uuid.uuid4().hex[:8]}",
                    intent=failed.intent,
                    description=description,
                    priority=(self._state.iteration or 1) * 10 + len(tasks),
                    max_retries=0,
                    replan_of=failed.replan_of or failed.id,
                )
                if self._task_contract_violation(task, contract):
                    continue
                tasks.append(task)
            return tasks

        next_steps = assessment.get("next_steps", [])
        if not next_steps:
            return []

        tasks = []
        for i, step in enumerate(next_steps):
            if self._is_self_repair_step(step):
                _logger.warning(f"Skipping self-repair step: {step[:80]}")
                continue
            task = LoopTask(
                id=f"task_{uuid.uuid4().hex[:8]}",
                intent=self._infer_intent(step, is_replan=True),
                description=step,
                priority=(self._state.iteration if self._state else 9) * 10 + i,
            )
            if self._task_contract_violation(task, contract):
                _logger.warning(f"Skipping contract-violating replan task: {task.intent}")
                continue
            tasks.append(task)
        return tasks

    def _infer_intent(self, description: str, is_replan: bool = False) -> str:
        keywords = [
            ("重写","rewrite_text"), ("改写","rewrite_text"), ("润色","rewrite_text"),
            ("世界观","generate_worldview"), ("角色","generate_roles"),
            ("时间线","generate_timeline"), ("大纲","generate_outline"),
            ("拆分","split_outline"), ("写","write_chapter"), ("章","write_chapter"),
            ("一致","check_consistency"), ("检查","check_consistency"),
            ("修改","rewrite_text"),
            ("继续","write_chapter"), ("生成","write_chapter"),
        ]
        blocked_during_replan = {
            "generate_outline", "generate_roles", "generate_worldview", "generate_timeline",
        }
        for kw, intent in keywords:
            if kw in description:
                if is_replan and intent in blocked_during_replan:
                    continue
                return intent
        return "write_chapter"

    # ================================================================
    # Result building (#4: rich progress metadata)
    # ================================================================

    def _build_result(self, all_results: List[Dict]) -> Dict:
        """Build final result with rich progress metadata.

        Finds the primary task (last successful content-gen task) and preserves
        its full structured output for the frontend to parse.
        """
        if not self._state:
            return {"success": False, "error": "No state"}

        primary_output, primary_intent = self._result_primary_output(all_results)

        failed_errors = [
            f"{t.intent}: {t.error}" for t in (self._state.failed_tasks if self._state else [])
            if getattr(t, "error", "")
        ]
        error_message = "；".join(failed_errors)

        sections, chapters_data = self._result_sections_and_chapters(all_results)
        outline_data, timeline_data, plot_data = self._result_structure_data()

        needs_clarification = self._state.stop_reason == "needs_clarification"
        clarification = self._failure_clarification() if needs_clarification else {}
        return {
            "success": False if needs_clarification else (
                self._state.goal_achieved or len(self._state.failed_tasks) == 0
            ),
            "error": error_message,
            "goal": self._state.goal.to_dict(),
            "iterations": self._state.iteration,
            "tasks_completed": len(self._state.completed_tasks),
            "tasks_failed": len(self._state.failed_tasks),
            "goal_achieved": self._state.goal_achieved,
            "stop_reason": self._state.stop_reason,
            "output": {
                "intent": primary_intent,
                "raw_response": primary_output.get("raw_response", ""),
                "content": primary_output.get("content", ""),
                "summary": primary_output.get("summary", ""),
                "suggested_mode": primary_output.get("suggested_mode", "none"),
                "suggested_content": primary_output.get("suggested_content"),
                "target_section": primary_output.get("target_section"),
                "word_count": primary_output.get("word_count", 0),
                "character_updates": primary_output.get("character_updates"),
                "sections": sections,
                "chapters_data": chapters_data,
                "outline_data": outline_data,
                "timeline_data": timeline_data,
                "plot_data": plot_data,
                "replace_volume": (self._state.goal.target_volume if self._state else "") or "",
                "error": error_message,
                **({"clarification": clarification} if clarification else {}),
            },
            "metadata": {
                "run_id": self._state.run_id,
                "goal_type": self._state.goal.goal_type,
                "primary_goal": self._state.goal.primary_goal,
                "progress_log": self._progress_log,
                "phase_history": self._phase_history,
                "completed_tasks": [t.to_dict() for t in self._state.completed_tasks],
                "failed_tasks": [t.to_dict() for t in self._state.failed_tasks],
                "pending_tasks": [t.to_dict() for t in self._state.task_queue],
                "needs_clarification": needs_clarification,
                "failure_replan_count": getattr(self._state, "failure_replan_count", 0),
                "max_failure_replans": getattr(self._state, "max_failure_replans", 2),
                "failure_records": [
                    dict(record) for record in getattr(self._state, "failure_records", [])
                ],
            },
        }

    @staticmethod
    def _result_primary_output(all_results: List[Dict]) -> "tuple[Dict, str]":
        """Find the primary task — last successful task with raw_response, else any successful output."""
        primary_output: Dict = {}
        primary_intent = ""
        for r in reversed(all_results):
            if r.get("success"):
                output = r.get("output", {})
                if output.get("raw_response"):
                    primary_output = output
                    primary_intent = r.get("task_intent", "")
                    break

        # Fallback: take any successful task's output
        if not primary_output:
            for r in reversed(all_results):
                if r.get("success") and r.get("output"):
                    primary_output = r.get("output", {})
                    primary_intent = r.get("task_intent", "")
                    break
        return primary_output, primary_intent

    @staticmethod
    def _result_sections_and_chapters(all_results: List[Dict]) -> "tuple[Dict, List[Dict]]":
        """Accumulate sections from ALL successful tasks and chapter content from write_chapter tasks."""
        sections: Dict = {}
        chapters_data: List[Dict] = []
        for r in all_results:
            if r.get("success"):
                output = r.get("output", {})
                if "sections" in output:
                    sections.update(output["sections"])
                # Collect chapter content from write_chapter tasks
                if r.get("task_intent") == "write_chapter" and (output.get("content") or output.get("raw_response")):
                    content = output.get("content") or output.get("raw_response", "")
                    # Defensive: skip non-narrative JSON-like content (roles/outlines data)
                    stripped = content.strip()
                    if stripped.startswith("[") or stripped.startswith("{"):
                        _logger.warning(f"Skipping JSON-like content in chapters_data (length={len(stripped)})")
                        continue
                    chapters_data.append({
                        "title": f"第{len(chapters_data) + 1}章",
                        "content": content,
                        "summary": output.get("summary", ""),
                    })
        return sections, chapters_data

    def _result_structure_data(self) -> "tuple[Any, Any, Any]":
        """Only include structure data if a corresponding task actually ran this loop."""
        ctx = getattr(self, '_context', {}) or {}
        completed_intents = {t.intent for t in self._state.completed_tasks} if self._state else set()
        outline_data = None
        timeline_data = None
        plot_data = None
        if "generate_outline" in completed_intents:
            try:
                raw = ctx.get("outline", "")
                if raw and isinstance(raw, str) and raw.strip():
                    outline_data = json.loads(raw) if raw.strip().startswith("{") else raw
            except Exception: pass
        if "generate_timeline" in completed_intents:
            try:
                raw = ctx.get("timeline", "")
                if raw and isinstance(raw, str) and raw.strip():
                    timeline_data = json.loads(raw) if raw.strip().startswith("{") else raw
            except Exception: pass
        if "generate_plot" in completed_intents:
            try:
                raw = ctx.get("plot", "")
                if raw and isinstance(raw, str) and raw.strip():
                    plot_data = json.loads(raw) if raw.strip().startswith("{") else raw
            except Exception: pass
        return outline_data, timeline_data, plot_data

    def _failure_clarification(self) -> Dict[str, Any]:
        records = [
            dict(record) for record in (
                getattr(self._state, "failure_records", []) if self._state else []
            )
            if not record.get("recovered")
        ]
        return {
            "prompt": "执行未能在重规划预算内完成，请选择下一步。",
            "default_action": "ask_user",
            "reasons": [record.get("reason", "") for record in records if record.get("reason")],
            "failure_records": records,
            "options": [
                {"id": "retry_with_same_contract", "label": "保持约束后重试"},
                {"id": "adjust_goal", "label": "调整目标或约束"},
                {"id": "cancel_goal", "label": "停止当前目标"},
            ],
        }

    async def _record_phase(self, phase: str) -> None:
        if self._state:
            self._state.phase = phase
        self._phase_history.append({
            "phase": phase, "timestamp": datetime.now().isoformat(),
            "iteration": self._state.iteration if self._state else 0,
        })
        _logger.info(f"Phase: {phase}")
        phase_messages = {
            "analyzing": "正在分析用户目标...",
            "planning": "正在拆解任务...",
            "executing": "正在执行任务...",
            "assessing": "正在评估进度...",
            "done": "执行完成",
        }
        await self._emit_progress({
            "type": "phase",
            "phase": phase,
            "message": phase_messages.get(phase, phase),
            "iteration": self._state.iteration if self._state else 0,
        })

    async def _emit_progress(self, event: dict) -> None:
        """Send a progress event through the callback if configured."""
        event["timestamp"] = datetime.now().isoformat()
        if self._progress_callback:
            try:
                if asyncio.iscoroutinefunction(self._progress_callback):
                    await self._progress_callback(event)
                elif callable(self._progress_callback):
                    result = self._progress_callback(event)
                    if asyncio.iscoroutine(result):
                        await result
            except Exception as e:
                _logger.error(f"Progress callback error: {e}")

    async def _emit_task_result(self, task: LoopTask, result: Dict) -> None:
        """Emit task completion/error and overall progress events."""
        if result.get("success"):
            await self._emit_progress({
                "type": "task_complete",
                "task": {"id": task.id, "intent": task.intent, "description": task.description},
                "summary": str(result.get("output", {}).get("raw_response", ""))[:120],
            })
        else:
            await self._emit_progress({
                "type": "task_error",
                "task": {"id": task.id, "intent": task.intent, "description": task.description},
                "error": result.get("error", "Unknown"),
            })
        # Emit overall progress
        if self._state:
            completed = len(self._state.completed_tasks)
            failed = len(self._state.failed_tasks)
            total = completed + failed + len(self._state.task_queue)
            await self._emit_progress({
                "type": "progress",
                "completed": completed,
                "total": total,
                "failed": failed,
                "phase": self._state.phase,
            })

    def _extract_json(self, text: str) -> Optional[Any]:
        return extract_json(text)
