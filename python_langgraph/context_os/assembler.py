"""Assemble layered prompt packets for Context OS."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List

from .history_compactor import HistoryCompactor
from .long_term_memory import LongTermMemoryInjector
from .models import ContextLayer, ContextPacket
from .prompt_registry import PromptRegistry
from .retriever import ContextRetriever
from .tool_definitions import ToolDefinitionRegistry
from .tool_result_reducer import ToolResultReducer


class ContextAssembler:
    """Build a budgeted ContextPacket from stable and dynamic layers."""

    def __init__(
        self,
        prompt_registry: PromptRegistry | None = None,
        memory_injector: LongTermMemoryInjector | None = None,
        history_compactor: HistoryCompactor | None = None,
        retriever: ContextRetriever | None = None,
        reducer: ToolResultReducer | None = None,
        tool_registry: ToolDefinitionRegistry | None = None,
    ) -> None:
        self.prompt_registry = prompt_registry or PromptRegistry()
        self.memory_injector = memory_injector or LongTermMemoryInjector()
        self.history_compactor = history_compactor or HistoryCompactor()
        self.retriever = retriever or ContextRetriever()
        self.reducer = reducer or ToolResultReducer()
        self.tool_registry = tool_registry or ToolDefinitionRegistry()

    def build(
        self,
        stage: str,
        user_message: str,
        context: Dict[str, Any] | None = None,
        model_config: Dict[str, Any] | None = None,
    ) -> ContextPacket:
        context = context or {}
        model_config = model_config or {}
        prompt = self.prompt_registry.get(stage)
        budget = self._budget_for(prompt.stage, context, model_config)
        layers: List[ContextLayer] = [
            ContextLayer(
                name="system_prompt",
                content=prompt.system_prompt,
                priority=0,
                stable=True,
                discardable=False,
                source=f"prompt_registry:{prompt.stage}",
            )
        ]
        context_os_cfg = model_config.get("context_os") if isinstance(model_config, dict) else {}
        if not (isinstance(context_os_cfg, dict) and context_os_cfg.get("include_tools") is False):
            layers.append(self.tool_registry.get_layer(prompt.stage))
        work_path = self._work_path(context)
        if work_path:
            retrieval_context = dict(context)
            retrieval_context.setdefault("user_message", user_message)
            memory_layer = self.memory_injector.load(work_path).to_layer()
            if memory_layer:
                layers.append(memory_layer)
            history_layer = self.history_compactor.compact_and_save(work_path).to_layer()
            if history_layer:
                layers.append(history_layer)
            layers.extend(self.retriever.retrieve(prompt.stage, work_path, retrieval_context))

        previous = context.get("previous_result") or context.get("last_result") or context.get("recent_tool_result")
        if previous:
            layers.append(self.reducer.reduce(previous))

        layers.append(ContextLayer(
            name="working_set",
            content=self._working_set(user_message, context),
            priority=1,
            stable=False,
            discardable=False,
            source="current_turn",
        ))
        return ContextPacket(stage=prompt.stage, layers=layers, token_budget=budget).trim_to_budget()

    def _budget_for(self, stage: str, context: Dict[str, Any], model_config: Dict[str, Any]) -> int:
        context_os_cfg = model_config.get("context_os") if isinstance(model_config, dict) else {}
        context_os_cfg = context_os_cfg if isinstance(context_os_cfg, dict) else {}
        stage_budgets = context_os_cfg.get("stage_budgets") or context_os_cfg.get("budgets") or {}
        if isinstance(stage_budgets, dict) and stage in stage_budgets:
            return int(stage_budgets.get(stage) or 8000)
        return int(context.get("context_token_budget") or context_os_cfg.get("token_budget") or 8000)

    def _working_set(self, user_message: str, context: Dict[str, Any]) -> str:
        payload = {
            "user_message": user_message,
            "goal_request": context.get("goal_request") or {},
            "goal_plan": context.get("goal_plan") or {},
            "goal_constraints": context.get("goal_constraints") or [],
            "current_goal_step": context.get("current_goal_step") or {},
            "chapter_id": context.get("chapter_id") or context.get("next_chapter_id"),
        }
        return json.dumps(payload, ensure_ascii=False, indent=2)

    def _work_path(self, context: Dict[str, Any]) -> Path | None:
        raw = context.get("work_path") or context.get("project_path")
        if not raw:
            return None
        return Path(str(raw)).expanduser()
