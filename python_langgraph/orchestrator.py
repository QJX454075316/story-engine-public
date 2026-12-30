"""
Agent Orchestrator - 总控调度器
协调多个 Agent 完成复杂任务
增强版：支持任务规划、工作流执行、一致性检查
"""

import asyncio
from .core.logger import get_logger as _get_logger

_logger = _get_logger("orchestrator")
from typing import Dict, Optional, Any
from datetime import datetime

from .world.story_state import StoryStateStore
from .world.plot_engine import PlotEngine, PlotAgent
from .character.character import CharacterManager
from .world.world_agent import WorldAgent
from .world.context_builder import ContextBuilder
from .writing.writer_agent import WriterAgent
from .memory.memory import get_memory_system
from .planner import plan  # 保留：run() 使用，且测试以 patch("python_langgraph.orchestrator.plan") 拦截意图分类
from .task.task_planner import TaskPlanner
from .task.workflow_builder import WorkflowBuilder
from .timeline_validator import TimelineValidator
from .consistency_agent import ConsistencyAgent
from .core.agent_state import Intent

# Novel Agent 2.0 — Character-Driven modules
from .character.character_behavior import BehaviorManager
from .character.unified_character_state import StateManager
from .character.relationship_matrix import RelationshipManager
from .character.event_extractor import EventExtractor
from .state_updater import StateUpdaterFactory
from .pipeline_mixin import PipelineMethodsMixin
from .orchestrator_components import ComponentAccessorsMixin, build_component_factories

# v7.8 P2：惰性组件注册表（模块级常量，构建无副作用——只生成工厂闭包）
_COMPONENT_FACTORIES = build_component_factories()
_COMPONENT_SLOTS = frozenset(slot for slot, _ in _COMPONENT_FACTORIES.values())
from .orchestrator_result import OrchestratorResult
from .orchestrator_llm import LlmCompletionMixin
from .orchestrator_tasks import TaskGenerationMixin
from .runtime.execution_mode import ExecutionMode


class AgentOrchestrator(
    PipelineMethodsMixin,
    ComponentAccessorsMixin,
    LlmCompletionMixin,
    TaskGenerationMixin,
):
    """
    Agent 总控调度器（增强版）

    职责：
    1. 用户意图解析
    2. 任务规划与工作流生成
    3. Agent 路由调度
    4. 执行顺序控制
    5. 状态推进
    6. 一致性检查
    """

    def __init__(
        self,
        work_id: str,
        model_config: Optional[Dict[str, Any]] = None,
    ):
        self.work_id = work_id
        self.model_config = self._normalize_model_config(model_config or {})

        # 初始化各组件
        self.story_state_store = StoryStateStore(work_id)
        self.plot_engine = PlotEngine()
        self.plot_agent = PlotAgent(self.model_config, self.plot_engine)
        self.context_builder = ContextBuilder()
        self.writer_agent = WriterAgent(self.model_config)
        self.memory_system = get_memory_system()

        # 新增组件
        self.task_planner = TaskPlanner(self.model_config)
        self.workflow_builder = WorkflowBuilder()
        self.timeline_validator = TimelineValidator()
        self.consistency_agent = ConsistencyAgent(
            self.model_config,
            async_llm_fn=self._stage_async_llm_fn("consistency"),
        )

        # v7.8 P2：惰性组件注册表——原 20+ 个 `Optional[Any] = None` 槽位声明
        # 收敛为模块级 _COMPONENT_FACTORIES 映射（见 __getattr__）。
        self._llm_response_cache: Dict[str, str] = {}

        # Novel Agent 2.0 — Character-Driven components
        # （被 orchestrator_tasks / pipeline mixin 直接 `is None` 判读，保留显式声明）
        self._behavior_manager: Optional[BehaviorManager] = None
        self._state_manager: Optional[StateManager] = None
        self._relationship_manager: Optional[RelationshipManager] = None
        self._event_extractor: Optional[EventExtractor] = None
        self._state_updater_factory: Optional[StateUpdaterFactory] = None

    def __getattr__(self, name: str) -> Any:
        """v7.8 P2：惰性组件解析。仅当常规属性查找失败时才会进入。

        - 公共组件名 → 查注册表：槽位已被预注入（测试 fake /
          load_worldview / load_characters）则直接返回；槽位显式置 None
          视为未构建（与旧 `if self._xxx is None` 判定一致）；否则构建并
          缓存到原私有槽位。
        - 未构建的私有槽位名 → 返回 None（对应旧 __init__ 的显式置 None 声明）。
        - 注册表是模块级常量：测试常用"不调 super().__init__ 的 fake 子类"，
          因此解析不能依赖 __init__ 已执行。
        """
        info = _COMPONENT_FACTORIES.get(name)
        if info is not None:
            slot, factory = info
            cached = self.__dict__.get(slot)
            if cached is not None:
                return cached
            value = factory(self)
            self.__dict__[slot] = value
            return value
        if name in _COMPONENT_SLOTS:
            return None
        raise AttributeError(
            f"{type(self).__name__} object has no attribute '{name}'"
        )

    # ================================================================
    # 写作上下文组装委托桩（v7.8 P6：实现已迁至 chapter_pipeline/context_service.py）
    # 调用方：chapter_pipeline/writing_service.py 经 orch 委托桩访问。
    # ================================================================

    @property
    def _context_service(self):
        if getattr(self, "_context_service_inst", None) is None:
            from .chapter_pipeline.context_service import ContextService
            self._context_service_inst = ContextService(self)
        return self._context_service_inst

    def _build_chapter_writing_context(self, *args, **kwargs):
        return self._context_service.build_chapter_writing_context(*args, **kwargs)

    def enable_autonomous_mode(self, work_id: str, config: Optional[dict] = None) -> bool:
        """Start background autonomous writing."""
        self.story_state.autonomous_mode = True
        self.story_state_store.save()
        self.autonomous_scheduler.add_default_tasks(work_id)
        self.autonomous_scheduler.start()
        _logger.info(f"Autonomous mode enabled for work={work_id}")
        return True

    def disable_autonomous_mode(self) -> bool:
        """Stop background autonomous writing."""
        self.autonomous_scheduler.stop()
        self.story_state.autonomous_mode = False
        self.story_state_store.save()
        _logger.info("Autonomous mode disabled")
        return True

    def get_autonomous_status(self) -> dict:
        """Get autonomous mode status."""
        return {
            "autonomous_mode": self.story_state.autonomous_mode,
            "scheduler": self.autonomous_scheduler.get_status(),
        }

    def load_worldview(self, worldview_data: Dict[str, Any]) -> None:
        """加载世界观"""
        self._world_agent = WorldAgent(worldview_data)

    def load_characters(self, characters_data: Dict[str, Any]) -> None:
        """加载角色"""
        self._character_manager = CharacterManager(self.work_id)
        self._character_manager.from_dict(characters_data)

    def load_plots(self, plots_data: Dict[str, Any]) -> None:
        """加载剧情"""
        self.plot_engine = PlotEngine.from_dict(plots_data)

    # ================================================================
    # Unified run() — single entry point for all operations
    # ================================================================

    # Intents that generate content (use V2 Runtime Loop as engine)
    CONTENT_GENERATION_INTENTS = {
        Intent.WRITE_CHAPTER, Intent.GENERATE_ROLES, Intent.GENERATE_WORLDVIEW,
        Intent.GENERATE_TIMELINE, Intent.GENERATE_OUTLINE, Intent.GENERATE_PLOT,
        Intent.REWRITE_TEXT,
    }

    # Intents that query/analyze (no generation needed)
    QUERY_INTENTS = {
        Intent.SUMMARIZE_CHAPTER, Intent.CHECK_CONSISTENCY, Intent.ANALYZE_CHAPTER,
    }

    # Intents that manage data (create/delete/modify)
    MANAGEMENT_INTENTS = {
        Intent.CREATE_WORK, Intent.MODIFY_ROLES,
        Intent.SPLIT_OUTLINE,
        "update_canon",
    }

    def _emit_progress_soon(self, event: Dict[str, Any]) -> None:
        """Best-effort emit from sync code: schedule onto the running loop.

        The sync LLM path can run either on the event loop thread or inside a
        thread executor. If a running loop is reachable we schedule the async
        emit; otherwise we quietly skip (the warning log already records it).
        """
        if not getattr(self, "_active_progress_callback", None):
            return
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return
        if loop.is_running():
            loop.create_task(self._emit_progress(event))

    async def _emit_progress(self, event: Dict[str, Any]) -> None:
        """Forward a progress event through the active callback if configured.

        Mirrors SmartLoop._emit_progress so orchestrator-level notifications
        (e.g. cross-provider fallback) can reach the UI. Best-effort: any
        callback error is logged and swallowed so it never breaks an LLM call.
        """
        cb = getattr(self, "_active_progress_callback", None)
        if not cb:
            return
        event.setdefault("timestamp", datetime.now().isoformat())
        try:
            if asyncio.iscoroutinefunction(cb):
                await cb(event)
            elif callable(cb):
                result = cb(event)
                if asyncio.iscoroutine(result):
                    await result
        except Exception as exc:  # pragma: no cover - defensive
            _logger.error("progress callback error", extra={"error": str(exc)})

    async def run(
        self,
        user_message: str,
        context: Optional[Dict[str, Any]] = None,
        progress_callback: Optional[Any] = None,
    ) -> OrchestratorResult:
        """
        Unified entry point for all operations.

        Routes based on intent type:
        - Content generation → V2 Runtime Loop drives the process, V1 pipeline executes
        - Query/Analysis → Direct LLM call
        - Management → V1 task pipeline (deterministic)

        Args:
            user_message: The user's input message
            context: Optional context dict
            progress_callback: Optional async callable(dict) for real-time progress events
        """
        context = context or {}
        # v7.2 P2: expose the active progress callback so the writing stage can
        # stream draft token_delta events back to the UI.
        self._active_progress_callback = progress_callback

        if self._should_use_goal_runner(context):
            from .agent_os.goal_runner import GoalRunner
            result = await GoalRunner(self).run(user_message, context, progress_callback)
            return self._with_execution_metadata(result, ExecutionMode.GOAL_RUNNER)

        # 1. Intent detection (shared)
        intent_result = await plan(user_message, self.model_config, context)
        intent = intent_result.get("intent", "chat")
        intents = intent_result.get("intents", [intent])
        if intent_result.get("decision"):
            context["intent_decision"] = intent_result["decision"]
        if intent_result.get("decision_packet"):
            context["decision_packet"] = intent_result["decision_packet"]
        if self._intent_result_requires_clarification(intent_result):
            result = self._make_clarification_result(intent_result, intent)
            return self._with_execution_metadata(result, ExecutionMode.SINGLE_INTENT)
        context = self._attach_source_brief(context, user_message, [intent, *intents])

        _logger.info(f"Unified run - intent: {intent}, intents: {intents}")

        # 2. Route based on intent type
        if intent in self.CONTENT_GENERATION_INTENTS:
            return await self._run_with_runtime_loop(intent_result, user_message, context, progress_callback)
        elif intent in self.QUERY_INTENTS:
            result = await self._run_query(intent_result, user_message, context)
            return self._with_execution_metadata(result, ExecutionMode.QUERY)
        elif intent in self.MANAGEMENT_INTENTS:
            result = await self._run_management(intent_result, user_message, context)
            return self._with_execution_metadata(result, ExecutionMode.MANAGEMENT)
        else:
            # Unknown/chit-chat → fall back to V1 pipeline
            result = await self.process_user_input(
                user_message, context, precomputed_intent=intent_result
            )
            return self._with_execution_metadata(result, ExecutionMode.SINGLE_INTENT)

    @staticmethod
    def _with_execution_metadata(
        result: OrchestratorResult,
        mode: ExecutionMode,
        fallback_used: bool = False,
        **extra: Any,
    ) -> OrchestratorResult:
        result.metadata.setdefault("execution_mode", mode.value)
        result.metadata.setdefault("fallback_used", fallback_used)
        for key, value in extra.items():
            if value is not None:
                result.metadata[key] = value
        return result

    def _fallback_safe_for_intent(self, intent: str) -> bool:
        return str(intent or "") in {"check_consistency", "summarize_chapter", "analyze_chapter", "chat"}

    def _should_use_goal_runner(self, context: Dict[str, Any]) -> bool:
        if not context or context.get("_skip_goal_runner"):
            return False
        cfg = self.model_config or {}
        goal_cfg = cfg.get("goal_runner") if isinstance(cfg, dict) else {}
        if cfg.get("goal_runner_enabled") is False:
            return False
        if isinstance(goal_cfg, dict) and goal_cfg.get("enabled") is False:
            return False
        if context.get("runtime_entrypoint") == "python_cli":
            return True
        return bool(
            context.get("enable_goal_runner")
            or cfg.get("goal_runner_enabled")
            or (isinstance(goal_cfg, dict) and goal_cfg.get("enabled"))
        )

    async def _run_with_runtime_loop(
        self,
        intent_result: dict,
        user_message: str,
        context: Dict[str, Any],
        progress_callback: Optional[Any] = None,
    ) -> OrchestratorResult:
        """
        Smart Loop: goal-driven autonomous execution.

        Flow: Analyze Goal → Decompose into Tasks → Execute in Loop → Assess → Continue/Stop

        This replaces the old single-pass Observe→Think→Plan→Act→Reflect with
        a multi-pass loop that keeps going until the user's goal is fully achieved.
        """
        intent = intent_result.get("intent", "chat")

        try:
            # Use SmartLoop for goal-driven execution
            loop_result = await self.smart_loop.execute(
                user_message, context, progress_callback=progress_callback
            )

            return OrchestratorResult(
                success=loop_result.get("success", False),
                intent=intent,
                output=loop_result.get("output", {}),
                metadata={
                    **(loop_result.get("metadata", {}) or {}),
                    "execution_mode": ExecutionMode.SMART_LOOP.value,
                    "fallback_used": False,
                },
                error=loop_result.get("error") or loop_result.get("output", {}).get("error"),
            )

        except Exception as e:
            _logger.error(f"Smart loop error: {e}")
            if not self._fallback_safe_for_intent(intent):
                return OrchestratorResult(
                    success=False,
                    intent=intent,
                    error=str(e),
                    metadata={
                        "execution_mode": ExecutionMode.SMART_LOOP.value,
                        "fallback_used": False,
                        "fallback_blocked_reason": "side_effecting_intent",
                    },
                )
            _logger.info("Falling back to V1 pipeline")
            result = await self.process_user_input(
                user_message, context, precomputed_intent=intent_result
            )
            return self._with_execution_metadata(
                result,
                ExecutionMode.SMART_LOOP,
                fallback_used=True,
                fallback_from=ExecutionMode.SMART_LOOP.value,
                fallback_to=ExecutionMode.SINGLE_INTENT.value,
            )

    async def _run_query(
        self,
        intent_result: dict,
        user_message: str,
        context: Dict[str, Any],
    ) -> OrchestratorResult:
        """Handle query/analysis intents directly via LLM."""
        from .core.tools import build_prompt

        intent = intent_result.get("intent", "chat")
        try:
            prompts = build_prompt(
                intent=intent,
                user_message=user_message,
                work_id=self.work_id,
                novel_title=context.get("novel_title", ""),
                novel_genre=context.get("novel_genre", ""),
                work_context=self._generation_service._build_work_context(context),
                recent_chapters=context.get("recent_chapters", []),
            )
            response, metadata = await self._complete_prompt_with_context_os_async(
                "query",
                self._context_stage_for_intent(intent),
                user_message,
                context,
                prompts,
            )
            return OrchestratorResult(
                success=True, intent=intent,
                output={"raw_response": response},
                metadata=metadata,
            )
        except Exception as e:
            return OrchestratorResult(success=False, intent=intent, error=str(e))

    async def _run_management(
        self,
        intent_result: dict,
        user_message: str,
        context: Dict[str, Any],
    ) -> OrchestratorResult:
        """Handle management intents via V1 pipeline."""
        return await self.process_user_input(
            user_message, context, precomputed_intent=intent_result
        )

    @staticmethod
    def _intent_result_requires_clarification(intent_result: Dict[str, Any]) -> bool:
        packet = intent_result.get("decision_packet") if isinstance(intent_result, dict) else {}
        return bool(isinstance(packet, dict) and packet.get("requires_clarification"))

    @staticmethod
    def _make_clarification_result(intent_result: Dict[str, Any], intent: str) -> OrchestratorResult:
        packet = dict(intent_result.get("decision_packet") or {})
        clarification = dict(packet.get("clarification") or {})
        return OrchestratorResult(
            success=False,
            intent=str(packet.get("primary_intent") or intent or "chat"),
            output={"clarification": clarification},
            error="目标需要进一步确认后才能执行",
            metadata={
                "needs_clarification": True,
                "decision_packet": packet,
                "goal_clarification": clarification,
            },
        )

    # ================================================================
    # Section 持久化委托桩（v7.8 P3：实现已迁至 core/section_store.py）
    # 调用方：task/dag_engine.py、tests（直接调 orchestrator 同名方法）。
    # ================================================================

    @property
    def _section_store(self):
        if getattr(self, "_section_store_inst", None) is None:
            from .core.section_store import SectionStore
            self._section_store_inst = SectionStore(self)
        return self._section_store_inst

    def _save_section_to_file(self, work_path, section_name, content,
                              extra_data=None, task_name=None, user_text=None):
        return self._section_store.save_section_to_file(
            work_path, section_name, content,
            extra_data=extra_data, task_name=task_name, user_text=user_text,
        )

    # ================================================================
    # V1 DAG 引擎委托桩（v7.8 P1：实现已迁至 task/dag_engine.py）
    # 保留同名方法以维持 SmartLoop 回退路径与外部调用方兼容。
    # 移除这些桩前需先迁移所有 self.process_user_input / _execute_task
    # / _get_final_result 调用点（当前仅 SmartLoop 回退使用）。
    # ================================================================

    @property
    def _dag_engine(self):
        if getattr(self, "_dag_engine_inst", None) is None:
            from .task.dag_engine import DagExecutionEngine
            self._dag_engine_inst = DagExecutionEngine(self)
        return self._dag_engine_inst

    async def process_user_input(
        self,
        user_input: str,
        context: Optional[Dict[str, Any]] = None,
        override_intent: Optional[str] = None,
        precomputed_intent: Optional[Dict[str, Any]] = None,
    ) -> OrchestratorResult:
        """委托 V1 DAG 执行引擎（兼容桩，见 task/dag_engine.py）。"""
        return await self._dag_engine.process_user_input(
            user_input, context, override_intent, precomputed_intent
        )

    async def _execute_task(self, task, previous_results, context):
        return await self._dag_engine._execute_task(task, previous_results, context)

    def _get_final_result(self, intent, results, task_plan) -> OrchestratorResult:
        return self._dag_engine._get_final_result(intent, results, task_plan)

