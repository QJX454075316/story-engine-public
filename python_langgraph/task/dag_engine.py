"""V1 DAG 执行引擎（v7.8 P1：从 AgentOrchestrator 迁出）。

职责：意图驱动 V1 管线的执行编排——TaskPlanner 生成任务计划 →
WorkflowBuilder 构建 DAG → 按执行层并行执行 → 汇总最终结果。

设计约定：
- 引擎持有 orchestrator 引用（self.orch），组件与跨领域方法
  （task_planner / capability_registry / auto_learner / _save_section_to_file /
  _task_generation / 澄清判定等）一律通过 self.orch 访问，保持行为与
  迁移前完全一致。
- AgentOrchestrator.process_user_input 等同名方法保留为委托桩，
  SmartLoop 回退路径与外部调用方不受影响。
"""

import asyncio
import inspect
from typing import Any, Dict, Optional

from ..orchestrator_result import OrchestratorResult
from ..core.agent_state import Intent
from ..core.logger import get_logger as _get_logger

_logger = _get_logger("orchestrator.dag_engine")


class DagExecutionEngine:
    """V1 管线（TaskPlanner + WorkflowBuilder DAG）执行引擎。"""

    def __init__(self, orch: Any):
        self.orch = orch

    async def process_user_input(
        self,
        user_input: str,
        context: Optional[Dict[str, Any]] = None,
        override_intent: Optional[str] = None,
        precomputed_intent: Optional[Dict[str, Any]] = None,
    ) -> OrchestratorResult:
        """
        处理用户输入，调度各 Agent（使用 TaskPlanner + WorkflowBuilder）

        流程：
        1. 意图识别（若 override_intent 提供则跳过）
        2. TaskPlanner 生成任务计划
        3. WorkflowBuilder 构建执行 DAG
        4. 按执行层顺序执行任务
        5. 返回结果

        Args:
            user_input: 用户输入
            context: 额外上下文
            override_intent: 若提供则跳过 plan() 意图检测，直接使用此意图，
                并强制走规则式任务规划
            precomputed_intent: run() 已经算好的 plan() 结果。复用它可以省掉第二次
                LLM 意图分类——两次分类还可能给出不同意图，导致路由和实际执行的
                任务对不上。与 override_intent 不同，它不改变任务规划分支。

        Returns:
            OrchestratorResult 执行结果
        """
        # 注意：plan 经由 orchestrator 模块命名空间解析（而非直接从
        # .planner 导入），保持迁移前 "patch python_langgraph.orchestrator.plan
        # 可拦截意图分类" 的可测试性语义。
        from ..orchestrator import plan

        context = context or {}
        # 记录用户原始请求，供保存阶段区分整本/卷级大纲重生成
        context.setdefault("user_input", user_input)

        try:
            # 1. 解析意图（若 override_intent 提供则跳过 LLM 意图检测）
            if override_intent:
                intent = override_intent
                intents = [intent]
                _logger.warning(f"Using override_intent: {intent}, skipping plan()")
            else:
                intent_result = precomputed_intent or await plan(user_input, self.orch.model_config, context)
                intent = intent_result.get("intent", "chat")
                intents = intent_result.get("intents", [intent])
                if intent_result.get("decision"):
                    context["intent_decision"] = intent_result["decision"]
                if intent_result.get("decision_packet"):
                    context["decision_packet"] = intent_result["decision_packet"]
                if self.orch._intent_result_requires_clarification(intent_result):
                    return self.orch._make_clarification_result(intent_result, intent)

            context = self.orch._attach_source_brief(context, user_input, [intent, *intents])
            _logger.info(f"Intents: {intents}")

            # 2. TaskPlanner 生成任务计划
            # When override_intent is provided, use rule-based planning to prevent
            # the LLM from injecting unexpected tasks (e.g., generate_roles alongside
            # write_chapter), which would pollute chaptersData with non-narrative content.
            if override_intent:
                _logger.info(f"override_intent: using rule-based planning for {intent}")
                task_plan = self.orch.task_planner.plan(intent, user_input, context)
            elif len(intents) > 1:
                _logger.info(f"Multi-intent: using plan_multi for {intents}")
                task_plan = self.orch.task_planner.plan_multi(intents, user_input, context)
            else:
                # Use LLM planning for all intents for smarter task decomposition
                _logger.info(f"Using LLM planning for {intent}")
                task_plan = self.orch.task_planner.plan_with_llm(user_input, context)
            _logger.info(f"Task plan: {len(task_plan.tasks)} tasks")

            # 3. WorkflowBuilder 构建执行 DAG
            workflow = self.orch.workflow_builder.build(task_plan)
            execution_layers = self.orch.workflow_builder.get_execution_layers(workflow)
            _logger.info(f"Workflow: {len(execution_layers)} layers")

            # 4. 按执行层顺序执行任务
            results = {}
            updated_sections = {}  # 记录更新的区域
            work_path = context.get("work_path", "")  # 作品文件夹路径

            for layer in execution_layers:
                layer_tasks = [(node_id, workflow.nodes[node_id].task)
                               for node_id in layer.node_ids if workflow.nodes[node_id].task]

                if len(layer_tasks) > 1:
                    _logger.info(f"Parallel layer: {len(layer_tasks)} tasks")
                    coros = [self._execute_task(task, results, context)
                             for _, task in layer_tasks]
                    layer_results = await asyncio.gather(*coros, return_exceptions=True)
                    for (_, task), task_result in zip(layer_tasks, layer_results):
                        if isinstance(task_result, Exception):
                            task_result = {"success": False, "error": str(task_result)}
                        results[task.id] = task_result
                        self._process_task_result(task, task_result, task_plan, context,
                                                  updated_sections, work_path)
                else:
                    for _, task in layer_tasks:
                        _logger.info(f"Executing task: {task.name}")
                        task_result = await self._execute_task(task, results, context)
                        results[task.id] = task_result
                        self._process_task_result(task, task_result, task_plan, context,
                                                  updated_sections, work_path)

            # 5. 检查计划是否完成
            progress = self.orch.task_planner.get_plan_progress(task_plan)
            _logger.info(f"Progress: {progress['progress'] * 100:.0f}%")

            # 6. 返回最终结果（包含更新的区域）
            final_result = self._get_final_result(intent, results, task_plan)
            final_result.output["sections"] = updated_sections  # 添加更新的区域
            final_result.metadata["updated_sections"] = list(updated_sections.keys())

            return final_result

        except Exception as e:
            _logger.error(f"Error: {e}")
            import traceback
            traceback.print_exc()
            return OrchestratorResult(
                success=False,
                error=str(e),
            )

    def _process_task_result(self, task, task_result, task_plan, context,
                             updated_sections, work_path):
        """Process a single task result: update plan status, save to context/file."""
        if task_result.get("success"):
            self.orch.task_planner.mark_task_completed(task_plan, task.id, task_result)
            raw_response = task_result.get("output", {}).get("raw_response", "")
            if raw_response:
                section_name = self.orch._section_store.get_section_for_task(task.name)
                if section_name:
                    context[section_name] = raw_response
                    updated_sections[section_name] = raw_response
                    _logger.info(f"Saved {task.name} result to context[{section_name}]")
                    if work_path:
                        if section_name == "chapters":
                            output = task_result.get("output", {})
                            if output.get("persisted_chapter"):
                                _logger.info("Chapter already persisted by postprocess")
                            else:
                                extra_data = output
                                for key in ("chapter_title", "_outline_item_index", "_timeline_event_ids"):
                                    if key in context:
                                        extra_data.setdefault(key, context[key])
                                self.orch._save_section_to_file(work_path, section_name, raw_response, extra_data, task_name=task.name, user_text=context.get("user_input"))
                        else:
                            self.orch._save_section_to_file(work_path, section_name, raw_response, task_name=task.name, user_text=context.get("user_input"))
                        _logger.info(f"Saved {section_name} to file: {work_path}")
        else:
            self.orch.task_planner.mark_task_failed(task_plan, task.id, task_result.get("error", "Unknown error"))

    async def _execute_task(
        self,
        task,
        previous_results: Dict[str, Any],
        context: Dict[str, Any],
    ) -> Dict[str, Any]:
        """
        执行单个任务

        Args:
            task: 任务对象
            previous_results: 之前任务的结果
            context: 上下文

        Returns:
            任务执行结果
        """
        task_name = task.name

        from ..capability_registry import normalize_task_name

        normalized_task_name = normalize_task_name(task_name)

        try:
            # v6: 使用 CapabilityRegistry 替代硬编码 if/elif 链
            capability = self.orch.capability_registry.resolve(normalized_task_name)
            if capability:
                user_input = task.params.get("user_input", "")
                # 根据 handler 的实际参数签名进行适配调用
                result = await self._invoke_capability_handler(
                    capability.handler, user_input, context, previous_results)
            else:
                # 回退 — 未知任务使用通用生成
                result = await self.orch._generation_service._task_generation(task_name, task.params.get("user_input", ""), context)

            # Auto-trace
            self.orch.auto_learner.record_task(task_name, result.get("success", False))
            return result

        except Exception as e:
            _logger.error(f"Task execution error ({normalized_task_name}): {e}")
            self.orch.auto_learner.record_task(task_name, False)
            return {"success": False, "error": str(e)}

    async def _invoke_capability_handler(self, handler, user_input, context, previous_results):
        """根据 handler 的实际参数签名进行适配调用。"""
        try:
            sig = inspect.signature(handler)
            param_names = list(sig.parameters.keys())
        except (ValueError, TypeError):
            # 对于无法获取签名的 callable，直接传所有参数
            return await handler(user_input, context, previous_results)

        kwargs = {}
        if 'user_input' in param_names:
            kwargs['user_input'] = user_input
        if 'context' in param_names:
            kwargs['context'] = context
        if 'previous_results' in param_names:
            kwargs['previous_results'] = previous_results
        return await handler(**kwargs)

    def _get_final_result(
        self,
        intent: str,
        results: Dict[str, Any],
        task_plan,
    ) -> OrchestratorResult:
        """从所有任务结果中提取最终结果"""
        # 找到主要输出任务的结果
        output_tasks = ["write_chapter", "generate_roles", "modify_roles", "generate_worldview", "update_canon",
                        "generate_timeline", "generate_outline", "split_outline",
                        "generate_plot", "rewrite_text", "summarize_chapter", "check_consistency",
                        "analyze_chapter", "expand_content", "generate_dialogue", "generate_title"]

        # 对于 create_work，返回结构化的多区域数据
        if intent == Intent.CREATE_WORK:
            # 任务名称到区域的映射
            task_to_section = {
                "generate_worldview": "worldview",
                "generate_roles": "roles",
                "generate_timeline": "timeline",
                "generate_outline": "outline",
                "split_outline": "outline",
            }

            sections = {}
            _logger.info(f"CREATE_WORK results: {list(results.keys())}")
            for task in task_plan.tasks:
                _logger.info(f"Task: {task.name}, id: {task.id}, in results: {task.id in results}")
                if task.id in results and task.name in task_to_section:
                    task_result = results[task.id]
                    _logger.info(f"Task result keys: {task_result.keys()}")
                    output = task_result.get("output", {})
                    _logger.info(f"Output keys: {output.keys()}")
                    raw = output.get("raw_response", "")
                    _logger.info(f"Raw response length: {len(raw)}")
                    if raw:
                        section_name = task_to_section[task.name]
                        sections[section_name] = raw

            _logger.info(f"Sections: {list(sections.keys())}")

            # 返回第一个找到的区域作为主结果
            first_section = next((s for s in ["worldview", "roles", "outline", "timeline"] if s in sections), None)

            return OrchestratorResult(
                success=True,
                intent=intent,
                output={
                    "raw_response": sections.get(first_section, ""),
                    "sections": sections,  # 所有区域数据
                },
                error="",
                metadata={
                    "tasks_completed": sum(1 for r in results.values() if r.get("success")),
                    "tasks_total": len(task_plan.tasks),
                    "all_results": results,
                },
            )

        main_result = None
        # Prefer the task whose name matches the intent (e.g., write_chapter for write_chapter intent)
        for task in task_plan.tasks:
            if task.name == intent and task.id in results:
                main_result = results[task.id]
                break
        # Fallback: take any output task result
        if not main_result:
            for task in task_plan.tasks:
                if task.name in output_tasks and task.id in results:
                    main_result = results[task.id]
                    break

        if main_result:
            metadata = {
                "tasks_completed": sum(1 for r in results.values() if r.get("success")),
                "tasks_total": len(task_plan.tasks),
            }
            task_metadata = main_result.get("metadata")
            if isinstance(task_metadata, dict):
                metadata.update(task_metadata)
            return OrchestratorResult(
                success=main_result.get("success", True),
                intent=intent,
                output=main_result.get("output", {}),
                error=main_result.get("error", ""),
                metadata=metadata,
            )

        return OrchestratorResult(
            success=True,
            intent=intent,
            output={"raw_response": "任务执行完成"},
        )
