"""Preparation stage for chapter writing."""

import re

from .models import ChapterPipelineContext, ChapterPreparationResult
from ..core.chapter_number import parse_chapter_number
from ..generation_modes import resolve_generation_mode
from ..core.logger import get_logger as _get_logger

_logger = _get_logger("chapter_pipeline.preparation")


class ChapterPreparationPipeline:
    """Collect chapter identity, state, working memory, and recall context."""

    def __init__(self, orchestrator):
        self.orch = orchestrator

    async def run(self, ctx: ChapterPipelineContext) -> ChapterPreparationResult:
        plot_decision, character_decisions = self.orch._pipeline_extract_previous_results(
            ctx.previous_results
        )
        chapter_id_raw, chapter_outline, timeline_hint = self.orch._pipeline_extract_chapter_info(
            ctx.raw_context, ctx.user_message
        )
        chapter_id = self._parse_chapter_id(chapter_id_raw)
        if isinstance(ctx.raw_context, dict) and not ctx.raw_context.get("chapter_id"):
            ctx.raw_context["chapter_id"] = chapter_id
        try:
            handoff = self.orch._previous_chapter_handoff(ctx.raw_context, chapter_id)
            if handoff and chapter_outline:
                chapter_outline = f"{chapter_outline}\n\n{handoff}"
        except Exception as e:
            _logger.warning(f"Previous-chapter handoff injection failed (non-fatal): {e}")
        story_state = self.orch.story_state
        mode_context = dict(ctx.raw_context or {})
        mode_context["chapter_id"] = chapter_id
        mode_result = resolve_generation_mode(mode_context, ctx.model_config)
        ctx.generation_mode = mode_result["mode"]
        ctx.generation_mode_config = mode_result["config"]
        ctx.generation_mode_reason = mode_result["reasons"]
        ctx.generation_mode_score = mode_result["score"]
        ctx.generation_mode_source = mode_result["source"]
        ctx.budget = mode_result.get("budget") or {}
        _logger.info(
            f"Generation mode: {ctx.generation_mode} ({'; '.join(ctx.generation_mode_reason[:3])})"
        )
        if ctx.budget.get("budget_enabled"):
            _logger.info(
                f"Budget: {ctx.budget.get('used_tokens', 0)}/"
                f"{ctx.budget.get('total_budget', 0)} used, "
                f"remaining={ctx.budget.get('remaining_tokens')}, "
                f"pressure={ctx.budget.get('pressure')}"
            )

        working_memory = self.orch._pipeline_working_memory()
        working_memory = self.orch._pipeline_memory_router_context(
            ctx.user_message, chapter_id, working_memory
        )
        memory_context = self.orch.retrieve_memory_context(ctx.user_message)

        try:
            from ..world.story_graph import StoryGraphEngine, StoryRuntime
            rt = StoryRuntime(StoryGraphEngine())
            pre_check = rt.auto_advance(chapter_id)
            if pre_check:
                _logger.info(f"StoryRuntime pre-check: {len(pre_check)} triggers")
        except Exception as e:
            _logger.warning(f"StoryRuntime pre-check failed (non-fatal): {e}")
            ctx.add_issue(
                stage="chapter_preparation",
                code="story_runtime_precheck_failed",
                message=str(e),
                severity="warning",
                details={"component": "StoryRuntime"},
            )

        result = ChapterPreparationResult(
            chapter_id=chapter_id,
            chapter_outline=chapter_outline,
            timeline_hint=timeline_hint,
            story_state=story_state,
            working_memory=working_memory,
            memory_context=memory_context,
            generation_mode=ctx.generation_mode,
            generation_mode_score=ctx.generation_mode_score,
            generation_mode_reason=ctx.generation_mode_reason,
            generation_mode_source=ctx.generation_mode_source,
            budget=ctx.budget,
            previous_results=ctx.previous_results,
            plot_decision=plot_decision,
            character_decisions=character_decisions,
        )
        ctx.preparation = result
        return result

    def _parse_chapter_id(self, chapter_id_raw) -> int:
        return max(parse_chapter_number(chapter_id_raw), 1)
