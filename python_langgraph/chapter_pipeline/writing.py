"""Writing stage for chapter generation."""

import json

from .models import ChapterPipelineContext, ChapterWritingResult
from ..core.logger import get_logger as _get_logger
_logger = _get_logger("chapter_pipeline.writing")



class ChapterWritingPipeline:
    """Run simulation, style/genre selection, WriterAgent, and immediate checks."""

    def __init__(self, orchestrator):
        self.orch = orchestrator

    async def run(self, ctx: ChapterPipelineContext) -> ChapterWritingResult:
        prep = ctx.preparation
        plan = ctx.planning
        context_result = ctx.context_result
        if prep is None or plan is None or context_result is None:
            raise ValueError("Preparation, planning, and context results are required")

        mode = ctx.generation_mode_config or {}
        if mode.get("narrative_simulation", True):
            self.orch._pipeline_simulate(
                plan.scenes, plan.character_names, plan.character_states, context_result.user_request
            )
        selection = self.orch._pipeline_style_selection(ctx.raw_context)
        style_profile = selection.profile
        style_pack = selection.pack
        genre_guidelines = ctx.genre_guidelines or ctx.genre_context
        genre_plugin = ctx.genre_plugin
        if not genre_guidelines and genre_plugin is None:
            genre_guidelines, genre_plugin = self.orch._pipeline_genre_guidelines(ctx.raw_context)
        if style_pack is not None and style_pack.genre_guidelines_extra:
            extra = style_pack.genre_guidelines_extra
            genre_guidelines = f"{genre_guidelines}\n\n{extra}" if genre_guidelines else extra
        self.orch._pipeline_genre_hooks_pre(
            genre_plugin, prep.chapter_id, ctx.raw_context, plan.selected_characters
        )

        word_min, word_max = self.orch._pipeline_word_band(ctx.raw_context)
        critic_dimensions = (
            self.orch._pipeline_critic_dimensions(ctx.raw_context, genre_plugin)
            if hasattr(self.orch, "_pipeline_critic_dimensions") else {}
        )
        writer_config = getattr(self.orch.writer_agent, "model_config", None)
        old_writer_config = dict(writer_config) if isinstance(writer_config, dict) else None
        refinement = mode.get("writer_refinement", True)
        if isinstance(writer_config, dict):
            if hasattr(self.orch, "_model_config_for_stage"):
                writer_config.update(self.orch._model_config_for_stage("writer"))
            writer_config["chapter_refinement"] = refinement if isinstance(refinement, str) else bool(refinement)
        # v7.2 P2: stream draft tokens to the UI via the active progress callback.
        self._install_token_streamer(ctx, prep.chapter_id)
        try:
            chapter_output = await self.orch.writer_agent.write(
                context_result.optimized_context,
                word_min=word_min,
                word_max=word_max,
                scenes=plan.scenes_dicts,
                style_profile=style_profile,
                genre_guidelines=genre_guidelines,
                drama_guidelines=plan.drama_guidance,
                style_extra_rules=(style_pack.prompt_rules if style_pack else None),
                critic_dimensions=critic_dimensions,
            )
        finally:
            self._remove_token_streamer()
            if isinstance(writer_config, dict) and old_writer_config is not None:
                writer_config.clear()
                writer_config.update(old_writer_config)

        if chapter_output.content and chapter_output.content.strip().startswith("{"):
            try:
                data = json.loads(chapter_output.content.strip())
                if isinstance(data, dict) and data.get("content"):
                    chapter_output.content = data["content"]
                    if data.get("summary"):
                        chapter_output.summary = data["summary"] or chapter_output.summary
                    from ..writing.writer_agent import WriterAgent
                    declarations = WriterAgent._sanitize_minor_declarations(
                        data.get("new_minor_characters")
                    )
                    if declarations and not chapter_output.new_minor_characters:
                        chapter_output.new_minor_characters = declarations
                    involved = WriterAgent._sanitize_name_list(data.get("characters_involved"))
                    if involved and not chapter_output.characters_involved:
                        chapter_output.characters_involved = involved
            except Exception as e:
                ctx.add_issue(
                    stage="chapter_writing",
                    code="writer_json_parse_failed",
                    message=str(e),
                    severity="warning",
                    details={"content_prefix": chapter_output.content.strip()[:120]},
                )

        try:
            from ..writing.format_normalize import merge_telegraph_lines
            merged_text, merged_n = merge_telegraph_lines(chapter_output.content or "")
            if merged_n:
                chapter_output.content = merged_text
                chapter_output.word_count = len(merged_text)
                ctx.add_issue(
                    stage="chapter_writing",
                    code="telegraph_style_merged",
                    message=f"检测到分行诗体排版，规则级合并 {merged_n} 处换行",
                    severity="warning",
                )
        except Exception:
            pass

        if not chapter_output.summary and chapter_output.content:
            # 模型偶发不按 JSON 输出正文导致 summary 缺失（test11 第5/6章）；
            # 本地提取兜底，避免章节文件与前情上下文丢摘要。
            from ..writing.writer_agent import WriterAgent
            chapter_output.summary = WriterAgent.fallback_summary(chapter_output.content)
            if chapter_output.summary:
                ctx.add_issue(
                    stage="chapter_writing",
                    code="summary_backfilled_locally",
                    message="writer 未产出摘要，已从正文本地提取兜底",
                    severity="warning",
                )

        self.orch._pipeline_genre_hooks_post(
            genre_plugin, prep.chapter_id, ctx.raw_context, plan.selected_characters, chapter_output
        )
        self.orch._pipeline_narrative_check_post(
            chapter_output, prep.chapter_id, plan.chapter_goal
        )
        _logger.info(f"Chapter: {len(chapter_output.content or '')}chars")

        result = ChapterWritingResult(
            chapter_output=chapter_output,
            genre_plugin=genre_plugin,
            genre_guidelines=genre_guidelines,
            style_profile=style_profile,
        )
        ctx.writing = result

        return result

    def _install_token_streamer(self, ctx, chapter_id) -> None:
        """Attach a token callback that streams draft deltas to the UI (P2)."""
        progress_cb = getattr(self.orch, "_active_progress_callback", None)
        writer = getattr(self.orch, "writer_agent", None)
        if progress_cb is None or writer is None:
            return
        if not (self.orch.model_config or {}).get("stream_chapter", True):
            return
        raw = ctx.raw_context if isinstance(ctx.raw_context, dict) else {}
        turn_id = raw.get("turn_id") or raw.get("turnId")

        async def _emit_token(delta: str) -> None:
            import asyncio
            try:
                res = progress_cb({
                    "type": "token_delta",
                    "delta": delta,
                    "chapter_id": chapter_id,
                    "turn_id": turn_id,
                })
                if asyncio.iscoroutine(res):
                    await res
            except Exception:
                pass

        writer._token_callback = _emit_token

    def _remove_token_streamer(self) -> None:
        writer = getattr(self.orch, "writer_agent", None)
        if writer is not None and getattr(writer, "_token_callback", None) is not None:
            writer._token_callback = None
