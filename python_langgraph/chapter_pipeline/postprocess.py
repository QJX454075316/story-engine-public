"""Post-processing stage for chapter generation."""

from .models import (
    ChapterPipelineContext,
    ChapterPostProcessResult,
    CanonDebtExceeded,
    enforce_canon_failure_mode,
    handle_pipeline_failure,
)
from ..core.storage import chapter_content_with_title
from ..core.logger import get_logger as _get_logger
_logger = _get_logger("chapter_pipeline.postprocess")



class ChapterPostProcessPipeline:
    """Extract events, update state, persist artifacts, and emit runtime ticks."""

    def __init__(self, orchestrator):
        self.orch = orchestrator

    async def run(self, ctx: ChapterPipelineContext) -> ChapterPostProcessResult:
        prep = ctx.preparation
        plan = ctx.planning
        writing = ctx.writing
        if prep is None or plan is None or writing is None:
            raise ValueError("Preparation, planning, and writing results are required")

        steps = []
        chapter_output = writing.chapter_output
        chapter_output.content = chapter_content_with_title(
            getattr(chapter_output, "title", ""),
            getattr(chapter_output, "content", ""),
        )
        mode = ctx.generation_mode_config or {}
        events, update_result = [], None

        bundle = None
        if mode.get("postprocess_bundle"):
            bundle = await self._run_postprocess_bundle(ctx, chapter_output, steps)
            if self._bundle_has_data(bundle):
                steps.append({
                    "name": "postprocess_bundle",
                    "success": True,
                    "event_count": len(bundle.events),
                    "fact_count": len(bundle.facts),
                })
            else:
                steps.append({"name": "postprocess_bundle", "success": False})
                ctx.add_issue(
                    stage="chapter_postprocess",
                    code="postprocess_bundle_empty",
                    message="Postprocess bundle produced no events, facts, or critic result",
                    severity="warning",
                )

        bundle_failed = mode.get("postprocess_bundle") and not self._bundle_has_data(bundle)
        if mode.get("event_extraction", True) or bundle_failed:
            extract_events = getattr(self.orch, "_pipeline_extract_events_async", None)
            if callable(extract_events):
                events, update_result = await extract_events(
                    chapter_output,
                    prep.chapter_id,
                    plan.character_names,
                    plan.character_states,
                    plan.relationships,
                )
            else:
                events, update_result = self.orch._pipeline_extract_events(
                    chapter_output,
                    prep.chapter_id,
                    plan.character_names,
                    plan.character_states,
                    plan.relationships,
                )
            steps.append({"name": "event_extraction", "success": True, "event_count": len(events or [])})
        else:
            events, update_result = [], None
            steps.append({"name": "event_extraction", "success": True, "skipped": True})

        if mode.get("fact_extraction", True) or bundle_failed:
            fact_update = getattr(self.orch, "_pipeline_update_facts_async", None) or self.orch._pipeline_update_facts
            await self._run_step_async(ctx, steps, "fact_update", fact_update,
                                       chapter_output, prep.chapter_id, plan.character_names)
        else:
            steps.append({"name": "fact_update", "success": True, "skipped": True})

        if mode.get("critic_eval") == "llm" or bundle_failed:
            critic_eval = getattr(self.orch, "_pipeline_critic_eval_async", None) or self.orch._pipeline_critic_eval
            await self._run_step_async(ctx, steps, "critic_eval", critic_eval,
                                       chapter_output, prep.chapter_id, plan.scenes_dicts, plan.behavior_constraints,
                                       getattr(writing, "genre_plugin", None))
        else:
            steps.append({"name": "critic_eval", "success": True, "skipped": True, "mode": mode.get("critic_eval", "rule")})
        self._run_step(ctx, steps, "analytics", self.orch._pipeline_analytics_post,
                       ctx.raw_context, chapter_output, prep.chapter_id, plan.character_names)
        chapter_quality = self._run_chapter_quality(ctx, steps, chapter_output, prep.chapter_id)
        chapter_quality = await self._run_auto_revision(ctx, steps, chapter_output, prep.chapter_id, chapter_quality)
        chapter_quality_history = self._run_chapter_quality_history(ctx, steps, chapter_quality)
        self._run_step(ctx, steps, "arc_update", self.orch._pipeline_update_arcs,
                       prep.chapter_id, events, update_result)
        self._run_step(ctx, steps, "character_long_arc", self.orch._pipeline_character_long_arc_post,
                       prep.chapter_id, plan.character_names, plan.relationships, events)
        canon_artifact = None
        canon_health = None
        canon_postprocess = getattr(self.orch, "_pipeline_canon_postprocess", None)
        if callable(canon_postprocess):
            try:
                canon_artifact = canon_postprocess(
                    ctx.raw_context,
                    chapter_output,
                    prep.chapter_id,
                    plan.character_names,
                    plan.canon_plan,
                )
                execution = (canon_artifact or {}).get("plan_execution") or {}
                steps.append({
                    "name": "canon_os",
                    "success": True,
                    "execution_score": execution.get("score"),
                    "missing": (execution.get("missing_counts") or {}).get("total"),
                })
            except Exception as e:
                steps.append({"name": "canon_os", "success": False, "error": str(e)})
                handle_pipeline_failure(
                    ctx,
                    stage="chapter_postprocess",
                    code="canon_postprocess_failed",
                    exc=e,
                    component="canon_os",
                    strict_block=True,
                    details={"step": "canon_os"},
                    logger=_logger,
                )
        else:
            steps.append({"name": "canon_os", "success": True, "skipped": True})

        canon_health_fn = getattr(self.orch, "_pipeline_canon_health", None)
        if callable(canon_health_fn):
            try:
                canon_health = canon_health_fn(ctx.raw_context, prep.chapter_id, phase="post_write") or {}
                health = canon_health.get("health") or {}
                steps.append({
                    "name": "canon_health",
                    "success": True,
                    "issue_count": len(health.get("issues") or []),
                    "debt_score": (health.get("debt") or {}).get("debt_score", 0),
                })
                enforce_canon_failure_mode(
                    self.orch.model_config, canon_health, "post_write", _logger
                )
            except CanonDebtExceeded:
                raise
            except Exception as e:
                steps.append({"name": "canon_health", "success": False, "error": str(e)})
                handle_pipeline_failure(
                    ctx,
                    stage="chapter_postprocess",
                    code="canon_health_failed",
                    exc=e,
                    component="canon_health",
                    strict_block=True,
                    details={"phase": "post_write"},
                    logger=_logger,
                )
        else:
            steps.append({"name": "canon_health", "success": True, "skipped": True})

        persisted_chapter = self._persist_chapter(ctx, chapter_output, prep.chapter_id, steps)
        self._register_story_ledger(ctx, chapter_output, prep.chapter_id, steps)
        await self._adopt_pending_majors(ctx, chapter_output, prep.chapter_id, steps)
        character_updates = await self._register_minor_characters(ctx, chapter_output, prep.chapter_id, steps)
        self._run_step(ctx, steps, "undeclared_name_guard", self._check_undeclared_names, ctx, chapter_output, events)
        self._run_step(ctx, steps, "runtime_tick", self._runtime_tick, ctx, prep.chapter_id, events, chapter_output)
        persist_step = next((step for step in steps if step.get("name") == "chapter_persist"), {})
        persist_required = bool((ctx.raw_context or {}).get("work_path") or (ctx.raw_context or {}).get("project_path"))
        persist_error = str(persist_step.get("error") or "") if persist_required and not persisted_chapter else ""

        output = {
            "content": chapter_output.content,
            "summary": chapter_output.summary,
            "word_count": chapter_output.word_count,
            "tension_change": chapter_output.tension_change,
            "raw_response": chapter_output.content,
            "persisted_chapter": persisted_chapter,
            "canon_plan": plan.canon_plan,
            "canon_plan_execution": (canon_artifact or {}).get("plan_execution"),
            "canon_health": canon_health,
            "chapter_quality": chapter_quality or {},
            "chapter_quality_history": chapter_quality_history or {},
            "optional_runtime": dict((ctx.raw_context or {}).get("_optional_runtime") or {}),
            "character_updates": character_updates,
        }
        if persist_error:
            output["error"] = persist_error
        result = ChapterPostProcessResult(
            success=not bool(persist_error),
            events=events or [],
            update_result=update_result,
            output=output,
            steps=steps,
        )
        ctx.postprocess = result
        return result

    def _bundle_has_data(self, bundle) -> bool:
        if not bundle:
            return False
        return bool(bundle.events or bundle.facts or bundle.critic)

    def _genre_critic_dimensions(self, ctx: ChapterPipelineContext) -> dict:
        """Genre critic dimensions for the bundle critic (best-effort, no-op when absent)."""
        try:
            collect = getattr(self.orch, "_pipeline_critic_dimensions", None)
            if callable(collect):
                return collect(ctx.raw_context, getattr(getattr(ctx, "writing", None), "genre_plugin", None)) or {}
        except Exception:
            pass
        return {}

    async def _run_postprocess_bundle(self, ctx: ChapterPipelineContext, chapter_output, steps: list):
        prep = ctx.preparation
        plan = ctx.planning
        try:
            from ..writing.postprocess_bundle import PostprocessBundle
            cache_key = self._cache_key(ctx, chapter_output)
            cached = self._cached_bundle(cache_key, prep.chapter_id)
            if cached:
                from ..writing.postprocess_bundle import PostprocessBundleResult
                bundle = PostprocessBundleResult(
                    events=cached.get("events", []),
                    facts=cached.get("facts", []),
                    critic=cached.get("critic", {}),
                    raw=cached,
                )
            else:
                async_llm_fn = (
                    self.orch._stage_async_llm_fn("postprocess")
                    if hasattr(self.orch, "_stage_async_llm_fn")
                    else None
                )
                llm_fn = (
                    self.orch._stage_llm_fn("postprocess")
                    if hasattr(self.orch, "_stage_llm_fn")
                    else getattr(self.orch, "_llm_fn", None)
                )
                bundle_runner = PostprocessBundle(
                    llm_fn=llm_fn,
                    async_llm_fn=async_llm_fn,
                )
                bundle = await bundle_runner.arun(
                    chapter_text=chapter_output.content,
                    chapter_id=prep.chapter_id,
                    character_names=plan.character_names,
                    scenes=self.orch._to_jsonable(plan.scenes_dicts or []) if hasattr(self.orch, "_to_jsonable") else (plan.scenes_dicts or []),
                    behavior_constraints=plan.behavior_constraints,
                    critic_dimensions=self._genre_critic_dimensions(ctx),
                )
            artifact = bundle.to_artifact()
            if cache_key:
                artifact["cache_key"] = cache_key
            self.orch._save_engine_artifact(
                "postprocess_bundle",
                artifact,
                chapter_id=prep.chapter_id,
                summary=f"{len(bundle.events)} events, {len(bundle.facts)} facts",
            )
            if bundle.critic:
                try:
                    self.orch._get_world_db().save_critic_score(
                        self.orch.work_id, prep.chapter_id, bundle.critic
                    )
                    steps.append({"name": "bundle_critic_score", "success": True})
                except Exception as e:
                    steps.append({"name": "bundle_critic_score", "success": False, "error": str(e)})
                    ctx.add_issue(
                        stage="chapter_postprocess",
                        code="bundle_critic_score_failed",
                        message=str(e),
                        severity="warning",
                        details={"step": "bundle_critic_score"},
                    )
            return bundle
        except Exception as e:
            _logger.error(f"PostprocessBundle failed (non-fatal): {e}")
            ctx.add_issue(
                stage="chapter_postprocess",
                code="postprocess_bundle_failed",
                message=str(e),
                severity="warning",
            )
            return None

    def _cache_key(self, ctx: ChapterPipelineContext, chapter_output):
        if not hasattr(self.orch, "_artifact_cache_key"):
            return None
        prep = ctx.preparation
        plan = ctx.planning
        return self.orch._artifact_cache_key(
            "postprocess_bundle",
            chapter_id=prep.chapter_id,
            extra={
                "content": chapter_output.content,
                "characters": plan.character_names,
                "mode": ctx.generation_mode,
            },
        )

    def _cached_bundle(self, cache_key, chapter_id):
        if not cache_key or not hasattr(self.orch, "_get_cached_engine_artifact"):
            return None
        return self.orch._get_cached_engine_artifact(
            "postprocess_bundle", cache_key, chapter_id=chapter_id
        )

    def _run_step(self, ctx: ChapterPipelineContext, steps: list, name: str, fn, *args) -> None:
        try:
            fn(*args)
            steps.append({"name": name, "success": True})
        except Exception as e:
            steps.append({"name": name, "success": False, "error": str(e)})
            ctx.add_issue(
                stage="chapter_postprocess",
                code=f"{name}_failed",
                message=str(e),
                severity="warning",
                details={"step": name},
            )

    async def _run_step_async(self, ctx: ChapterPipelineContext, steps: list, name: str, fn, *args) -> None:
        try:
            result = fn(*args)
            if hasattr(result, "__await__"):
                await result
            steps.append({"name": name, "success": True})
        except Exception as e:
            steps.append({"name": name, "success": False, "error": str(e)})
            ctx.add_issue(
                stage="chapter_postprocess",
                code=f"{name}_failed",
                message=str(e),
                severity="warning",
                details={"step": name},
            )

    def _run_chapter_quality(self, ctx: ChapterPipelineContext, steps: list, chapter_output, chapter_id: int) -> dict:
        try:
            artifact = self._persist_chapter_quality(ctx, chapter_output, chapter_id)
            human = artifact.get("humanization") or {}
            steps.append({
                "name": "chapter_quality",
                "success": True,
                "score": artifact.get("score"),
                "grade": artifact.get("grade"),
                "review_required": bool(artifact.get("review_required")),
                "humanization_score": human.get("score"),
                "issue_count": len(human.get("issues") or []),
            })
            if artifact.get("review_required"):
                ctx.add_issue(
                    stage="chapter_postprocess",
                    code="chapter_quality_review_required",
                    message="Chapter quality check recommends review before long-form export",
                    severity="warning",
                    details={
                        "score": artifact.get("score"),
                        "grade": artifact.get("grade"),
                        "review_reasons": artifact.get("review_reasons") or [],
                    },
                )
            return artifact
        except Exception as e:
            steps.append({"name": "chapter_quality", "success": False, "error": str(e)})
            handle_pipeline_failure(
                ctx,
                stage="chapter_postprocess",
                code="chapter_quality_failed",
                exc=e,
                component="chapter_quality",
                strict_block=True,
                details={"step": "chapter_quality"},
                logger=_logger,
            )
            return {}

    async def _run_auto_revision(self, ctx: ChapterPipelineContext, steps: list,
                                 chapter_output, chapter_id: int, chapter_quality: dict) -> dict:
        """低分章自动修文一次并择优接受（质量闭环最后一环）。

        此前 review_required 只写 warning + review_queue，等人工敲 CLI /revise；
        现在管线内先自动修一轮：LLM 按 review_reasons 修复质量问题 → 重算
        chapter_quality → 新分 > 旧分才替换正文，否则保留原文（与
        cli/revision_loop 相同的"分数不提升就不接受"择优语义）。
        generation_mode_config.auto_revision=false 可关闭。
        """
        mode = ctx.generation_mode_config or {}
        if not mode.get("auto_revision", True):
            steps.append({"name": "auto_revision", "success": True, "skipped": True})
            return chapter_quality

        old_score = int((chapter_quality or {}).get("score") or 0)
        if not (chapter_quality or {}).get("review_required") or old_score >= 80:
            steps.append({"name": "auto_revision", "success": True, "skipped": True, "reason": "quality_ok"})
            return chapter_quality

        original = str(getattr(chapter_output, "content", "") or "")
        if len(original) < 200:
            steps.append({"name": "auto_revision", "success": True, "skipped": True, "reason": "content_too_short"})
            return chapter_quality

        reasons = [str(r) for r in (chapter_quality.get("review_reasons") or [])[:6]]
        revised_text = ""
        try:
            revised_text = await self._auto_revise_text(ctx, original, reasons)
        except Exception as e:
            # auto_revision 是 best-effort 增强：LLM 不可用/失败时安静跳过，
            # 保持原文与原分数，不进入 issue 流（无 LLM 环境管线仍完整可用）
            steps.append({
                "name": "auto_revision", "success": True, "skipped": True,
                "reason": f"llm_unavailable: {e}",
            })
            _logger.info(f"Auto revision skipped (LLM unavailable): {e}")
            return chapter_quality

        revised_text = (revised_text or "").strip()
        if not revised_text or revised_text == original:
            steps.append({"name": "auto_revision", "success": True, "skipped": True, "reason": "llm_no_change"})
            return chapter_quality

        import copy
        revised_output = copy.copy(chapter_output)
        revised_output.content = revised_text
        try:
            revised_quality = self._persist_chapter_quality(ctx, revised_output, chapter_id)
        except Exception as e:
            _logger.error(f"Auto revision re-scoring failed (non-fatal): {e}")
            steps.append({"name": "auto_revision", "success": False, "error": f"rescore: {e}"})
            return chapter_quality

        new_score = int(revised_quality.get("score") or 0)
        if new_score > old_score:
            chapter_output.content = revised_text
            try:
                chapter_output.word_count = len(revised_text)
            except Exception:
                pass
            steps.append({
                "name": "auto_revision", "success": True, "accepted": True,
                "old_score": old_score, "new_score": new_score,
            })
            _logger.info(f"Auto revision accepted: {old_score} -> {new_score}")
            return revised_quality

        steps.append({
            "name": "auto_revision", "success": True, "accepted": False,
            "old_score": old_score, "new_score": new_score,
        })
        _logger.info(f"Auto revision rejected (no improvement): {old_score} vs {new_score}")
        return chapter_quality

    async def _auto_revise_text(self, ctx: ChapterPipelineContext, original: str, reasons: list) -> str:
        """One quality-focused revision pass via the postprocess-stage LLM."""
        system = (
            "你是中文网文编辑，做一次质量修复式改写。铁律：只修复给出的质量问题，"
            "禁止改变任何事实、线索顺序、人物关系、伏笔编号和结尾钩子；"
            "禁止增删主线事件；保持原有剧情推进与段落结构。"
            "直接输出修复后的完整章节正文，不要任何解释或前言。"
        )
        reasons_text = "\n".join(f"- {r}" for r in reasons if r) or "- 总体质量偏低，请增强人物动作、对话与感官细节"
        user = (
            f"【质量问题清单】\n{reasons_text}\n\n"
            f"【章节正文】\n{original}\n\n"
            "请输出修复后的完整正文。"
        )
        async_llm_fn = (
            self.orch._stage_async_llm_fn("postprocess")
            if hasattr(self.orch, "_stage_async_llm_fn") else None
        )
        if async_llm_fn is not None:
            result = await async_llm_fn(system, user)
        else:
            sync_fn = (
                self.orch._stage_llm_fn("postprocess")
                if hasattr(self.orch, "_stage_llm_fn") else getattr(self.orch, "_simple_llm", None)
            )
            if sync_fn is None:
                return ""
            import asyncio
            result = await asyncio.to_thread(sync_fn, system, user)
        return self._strip_code_fence(result)

    @staticmethod
    def _strip_code_fence(text: str) -> str:
        """Remove a wrapping markdown code fence if the model added one."""
        cleaned = str(text or "").strip()
        if cleaned.startswith("```"):
            cleaned = cleaned.split("```", 2)
            cleaned = cleaned[1] if len(cleaned) >= 2 else cleaned[0]
            if cleaned.startswith("text\n") or cleaned.startswith("markdown\n"):
                cleaned = cleaned.split("\n", 1)[1]
        return cleaned.strip()

    def _run_chapter_quality_history(self, ctx: ChapterPipelineContext, steps: list, chapter_quality: dict) -> dict:
        work_path = (
            (ctx.raw_context or {}).get("work_path")
            or getattr(self.orch, "work_path", "")
            or getattr(self.orch, "project_path", "")
        )
        if not work_path or not chapter_quality:
            steps.append({"name": "chapter_quality_history", "success": True, "skipped": True})
            return {}
        try:
            from ..cli.quality_history import quality_history_path, record_chapter_quality

            history = record_chapter_quality(work_path, chapter_quality)
            summary = history.get("summary") or {}
            path = str(quality_history_path(work_path))
            steps.append({
                "name": "chapter_quality_history",
                "success": True,
                "path": path,
                "chapter_count": summary.get("chapter_count", 0),
                "review_required_count": summary.get("review_required_count", 0),
            })
            return {
                "path": path,
                "summary": summary,
                "review_queue": list(history.get("review_queue") or [])[:5],
            }
        except Exception as e:
            steps.append({"name": "chapter_quality_history", "success": False, "error": str(e)})
            ctx.add_issue(
                stage="chapter_postprocess",
                code="chapter_quality_history_failed",
                message=str(e),
                severity="warning",
                details={"step": "chapter_quality_history"},
            )
            return {}

    def _persist_chapter(self, ctx: ChapterPipelineContext, chapter_output, chapter_id: int,
                         steps: list) -> bool:
        work_path = (ctx.raw_context or {}).get("work_path") or (ctx.raw_context or {}).get("project_path") or ""
        if not work_path:
            steps.append({"name": "chapter_persist", "success": True, "skipped": True, "reason": "no work_path"})
            return False
        try:
            extra_data = {
                "chapter_title": getattr(chapter_output, "title", ""),
                "summary": chapter_output.summary,
                "word_count": chapter_output.word_count,
                "tension_change": chapter_output.tension_change,
                "chapter_id": chapter_id,
            }
            # F3 衔接契约 v2：定稿时抽取结尾开放线头，随章节记录持久化，
            # 供下一章 handoff 结构化承接（失败静默降级为纯 400 字模式）
            try:
                from ..writing.character_lint import parse_characters
                from ..writing.open_threads import extract_open_threads, has_threads
                names = [
                    c.get("name")
                    for c in parse_characters((ctx.raw_context or {}).get("roles"))
                ]
                # 写手在同一次 JSON 输出里申报的结尾线头优先（语义准确），
                # 缺失或结构不合法时退回规则抽取
                threads = getattr(chapter_output, "open_threads", None) or {}
                if not has_threads(threads):
                    threads = extract_open_threads(
                        getattr(chapter_output, "content", "") or "", names
                    )
                elif not threads.get("present_characters"):
                    threads["present_characters"] = [
                        n for n in names
                        if n and n in (getattr(chapter_output, "content", "") or "")[-800:]
                    ]
                if has_threads(threads):
                    extra_data["open_threads"] = threads
            except Exception:
                pass
            for key in ("_outline_item_index", "_timeline_event_ids"):
                if key in ctx.raw_context:
                    extra_data[key] = ctx.raw_context[key]
            from ..repositories.chapter_repository import ChapterRepository
            result = ChapterRepository(getattr(self.orch, "world_state_db", None)).save_generated_chapter(
                work_path=work_path,
                work_id=self.orch.work_id,
                content=chapter_output.content,
                extra_data=extra_data,
            )
            steps.append({
                "name": "chapter_persist",
                "success": result.success,
                "work_path": work_path,
                "file_path": result.file_path,
                "db_record_id": result.db_record_id,
                "chapter_order": result.chapter_order,
                "issues": result.issues,
                "error": (result.issues[0].get("message") if result.issues else "") if not result.success else "",
            })
            for issue in result.issues:
                ctx.add_issue(
                    stage="chapter_postprocess",
                    code=str(issue.get("code") or "chapter_persist_issue"),
                    message=str(issue.get("message") or ""),
                    severity=str(issue.get("severity") or "warning"),
                    details={"work_path": work_path, "file_path": result.file_path},
                )
            if not result.success:
                return False
            return True
        except Exception as e:
            steps.append({"name": "chapter_persist", "success": False, "error": str(e)})
            ctx.add_issue(
                stage="chapter_postprocess",
                code="chapter_persist_failed",
                message=str(e),
                severity="error",
                details={"work_path": work_path},
            )
            return False

    def _register_story_ledger(self, ctx, chapter_output, chapter_id, steps: list) -> None:
        """M2 叙事账本：登记写手申报的伏笔/数值状态；数值倒退为 blocker 级。"""
        raw = ctx.raw_context or {}
        work_path = raw.get("work_path") or raw.get("project_path") or ""
        if not work_path:
            steps.append({"name": "story_ledger", "success": True, "skipped": True})
            return
        try:
            from ..world.story_ledger import StoryLedger, extract_time_system
            ledger = StoryLedger.load(work_path)
            if not ledger.time_system:
                ledger.time_system = extract_time_system(
                    raw.get("worldview"), raw.get("timeline")
                )
            new_promises = list(getattr(chapter_output, "new_promises", None) or [])
            if not new_promises:
                # 兜底：写手没申报承诺时，用其申报的 open_threads.suspense
                # 派生 hook 候选（test13 实证 suspense 遵从度好、质量高；
                # 账本按文本去重，不会重复注册）。resolved/numeric 无兜底——
                # 正文盲抓数值没有语义，错误入账比不入账更糟。
                threads = getattr(chapter_output, "open_threads", None) or {}
                new_promises = [
                    {"text": t, "kind": "hook"}
                    for t in (threads.get("suspense") or [])
                    if len(str(t).strip()) >= 6
                ]
            issues = ledger.register_chapter(
                int(chapter_id or 0),
                new_promises=new_promises,
                resolved_promises=getattr(chapter_output, "resolved_promises", None),
                numeric_updates=getattr(chapter_output, "numeric_updates", None),
            )
            # 回收审计兜底：写手申报后仍 open 的早章伏笔，交 LLM 审计员
            # 判定本章是否已回收（test13 实证 12 章零申报 resolved_promises，
            # 注入与示例齐全也压不动；审计失败静默放弃，不阻塞落盘）
            audit_applied = []
            try:
                audit_applied = self._audit_promise_resolutions(
                    ledger, chapter_output, chapter_id
                )
            except Exception:
                pass
            ledger.save(work_path)
            try:
                from ..world.story_ledger import check_time_marker
                drift = check_time_marker(
                    getattr(chapter_output, "content", "") or "", ledger.time_system
                )
                if drift:
                    ctx.add_issue(
                        stage="chapter_postprocess",
                        code="time_system_drift",
                        message=drift,
                        severity="warning",
                    )
            except Exception:
                pass
            for issue in issues:
                ctx.add_issue(
                    stage="chapter_postprocess",
                    code=issue.get("code", "story_ledger"),
                    message=issue.get("message", ""),
                    severity="error",
                    details=issue,
                )
            steps.append({"name": "story_ledger", "success": True,
                          "blockers": len(issues),
                          "audit_resolved": audit_applied})
        except Exception as e:
            steps.append({"name": "story_ledger", "success": False, "error": str(e)})

    def _audit_promise_resolutions(self, ledger, chapter_output, chapter_id) -> list:
        """LLM 回收审计：只审早于本章埋设的 open 伏笔，证据句必须逐字
        在正文中（audit_resolve fail-closed 校验），失败/关闭时返回空。
        env LEDGER_RESOLVE_AUDIT=0 可关。"""
        import os
        if os.environ.get("LEDGER_RESOLVE_AUDIT", "1") == "0":
            return []
        chapter_id = int(chapter_id or 0)
        earlier = [
            p for p in ledger.open_promises()
            if int(p.get("chapter_introduced") or 0) < chapter_id
        ]
        content = getattr(chapter_output, "content", "") or ""
        if not earlier or not content.strip():
            return []
        llm_fn = (
            self.orch._stage_llm_fn("postprocess")
            if hasattr(self.orch, "_stage_llm_fn")
            else getattr(self.orch, "_llm_fn", None)
        )
        if not llm_fn:
            return []
        from ..world.story_ledger import build_resolution_audit_prompt
        from ..core.json_utils import extract_json
        system, user = build_resolution_audit_prompt(earlier, content)
        data = extract_json(str(llm_fn(system, user) or ""))
        if not isinstance(data, list):
            return []
        applied = ledger.audit_resolve(chapter_id, data, content)
        if applied:
            _logger.info("ledger_audit_resolved", extra={
                "chapter_id": chapter_id, "promise_ids": applied,
            })
        return applied

    async def _adopt_pending_majors(self, ctx, chapter_output, chapter_id, steps: list) -> dict:
        """闸 3：规划期生成的 major 只有真进了正文才落盘，其余直接丢弃。

        必须排在未申报守卫之前——被采用的角色要先进 characters.json，
        否则会被 undeclared_name_guard 误报成未申报名。
        """
        empty = {"adopted": [], "discarded": []}
        pending = list(getattr(ctx.planning, "pending_majors", []) or [])
        if not pending:
            steps.append({"name": "major_adoption", "success": True, "skipped": True})
            return empty
        work_path = (ctx.raw_context or {}).get("work_path") or (ctx.raw_context or {}).get("project_path") or ""
        if not work_path:
            steps.append({
                "name": "major_adoption", "success": True, "skipped": True,
                "reason": "no work_path",
            })
            return empty
        try:
            from ..character.major_creator import adopt_pending_majors

            report = adopt_pending_majors(
                work_path, self.orch.work_id,
                getattr(self.orch, "world_state_db", None),
                pending, chapter_id,
                getattr(chapter_output, "content", "") or "",
            )
            steps.append({
                "name": "major_adoption", "success": True,
                "adopted": len(report["adopted"]), "discarded": len(report["discarded"]),
            })
            if report["discarded"]:
                ctx.add_issue(
                    stage="chapter_postprocess", code="major_creation_unadopted",
                    message=(
                        "规划期新增角色未进正文，已丢弃未落盘："
                        f"{'、'.join(report['discarded'])}"
                    ),
                    severity="warning",
                )
            if report["adopted"]:
                emit = getattr(self.orch, "_emit_progress", None)
                if callable(emit):
                    await emit({
                        "type": "character_update", "action": "major_adopted",
                        "names": report["adopted"], "chapter_id": chapter_id,
                        "message": f"本章采用新增角色：{'、'.join(report['adopted'])}",
                    })
            return report
        except Exception as e:
            steps.append({"name": "major_adoption", "success": False, "error": str(e)})
            ctx.add_issue(
                stage="chapter_postprocess", code="major_adoption_failed",
                message=str(e), severity="warning",
            )
            return empty

    async def _register_minor_characters(self, ctx, chapter_output, chapter_id, steps: list) -> dict:
        """spec §3：把 writer 申报的次要角色登记进 characters.json + SQLite。"""
        declarations = list(getattr(chapter_output, "new_minor_characters", []) or [])
        chapter_text = getattr(chapter_output, "content", "") or ""
        empty = {"new_minor": [], "promotion_suggestions": [], "truncated": []}
        if not declarations and not chapter_text:
            steps.append({"name": "minor_registration", "success": True, "skipped": True})
            return empty
        work_path = (ctx.raw_context or {}).get("work_path") or (ctx.raw_context or {}).get("project_path") or ""
        if not work_path:
            steps.append({"name": "minor_registration", "success": True, "skipped": True, "reason": "no work_path"})
            return empty
        try:
            from ..character.minor_registrar import register_minor_characters
            db = getattr(self.orch, "world_state_db", None)
            reg = register_minor_characters(
                work_path, self.orch.work_id, db, declarations, chapter_id,
                chapter_text=chapter_text,
            )
            steps.append({
                "name": "minor_registration", "success": True,
                "registered": len(reg["registered"]), "truncated": len(reg["truncated"]),
            })
            if reg["truncated"]:
                ctx.add_issue(
                    stage="chapter_postprocess", code="minor_declaration_truncated",
                    message=f"本章次要角色申报超限，已截断：{'、'.join(reg['truncated'])}",
                    severity="warning",
                )
            names = [e["name"] for e in reg["registered"]]
            if names:
                labels = [
                    f"{e['name']}（{e['role_tag']}）" if e.get("role_tag") else e["name"]
                    for e in reg["registered"]
                ]
                emit = getattr(self.orch, "_emit_progress", None)
                if callable(emit):
                    await emit({
                        "type": "character_update", "action": "minor_registered",
                        "names": names, "chapter_id": chapter_id,
                        "message": f"本章申报次要角色：{'、'.join(labels)}",
                    })
            return {
                "new_minor": reg["registered"],
                "promotion_suggestions": reg["promotion_suggestions"],
                "truncated": reg["truncated"],
            }
        except Exception as e:
            steps.append({"name": "minor_registration", "success": False, "error": str(e)})
            ctx.add_issue(
                stage="chapter_postprocess", code="minor_registration_failed",
                message=str(e), severity="warning",
            )
            return empty

    def _check_undeclared_names(self, ctx: ChapterPipelineContext, chapter_output, events: list) -> None:
        """spec §3 兜底：检出结构化输出/事件中未申报的角色名，只告警不收编。

        放在 minor 登记之后执行，本章合规申报的新名字已入 roster，
        不会误报。"""
        work_path = (ctx.raw_context or {}).get("work_path") or (ctx.raw_context or {}).get("project_path") or ""
        if not work_path:
            return
        from ..character.undeclared_guard import detect_undeclared_names
        unknown = detect_undeclared_names(work_path, chapter_output, events)
        if unknown:
            ctx.add_issue(
                stage="chapter_postprocess", code="undeclared_character_names",
                message=f"检测到未申报角色名：{'、'.join(unknown)}——writer 未走 new_minor_characters 申报，请人工确认或要求申报",
                severity="warning", details={"names": unknown},
            )

    def _record_chapter_to_db(self, ctx: ChapterPipelineContext, chapter_output, chapter_id: int,
                              steps: list) -> None:
        """OPT-05: record chapter into WorldStateDB alongside the file write so the
        two storage paths stay consistent (file-but-no-DB no longer possible)."""
        world_state_db = getattr(self.orch, "world_state_db", None)
        if not world_state_db:
            steps.append({"name": "chapter_db_record", "success": True, "skipped": True})
            return
        try:
            world_state_db.upsert_chapter_record(
                work_id=self.orch.work_id,
                title=getattr(chapter_output, "title", f"第{chapter_id}章"),
                summary=getattr(chapter_output, "summary", ""),
                content_preview=(chapter_output.content or "")[:500],
                word_count=getattr(chapter_output, "word_count", 0),
                chapter_order=int(chapter_id) if chapter_id else 1,
            )
            steps.append({"name": "chapter_db_record", "success": True})
        except Exception as e:
            steps.append({"name": "chapter_db_record", "success": False, "error": str(e)})
            ctx.add_issue(
                stage="chapter_postprocess",
                code="chapter_db_record_failed",
                message=str(e),
                severity="error",
                details={"step": "chapter_db_record"},
            )

    def _persist_chapter_quality(self, ctx: ChapterPipelineContext, chapter_output, chapter_id: int) -> dict:
        from ..writing.humanization_check import HumanizationCheck

        content = getattr(chapter_output, "content", "") or ""
        human = HumanizationCheck().inspect(content)
        review_reasons = [issue.description for issue in human.issues]

        # F6: 跨章语义评分（并入 F2 重复揭示防线 / F4 角色 lint /
        # F5 时间锚 / 章内格式），只降分+结构化告警，不改写正文
        cross_report = {"score": 100, "dimensions": [], "issues": []}
        try:
            from ..writing.cross_chapter_check import check_cross_chapter

            raw = ctx.raw_context or {}
            work_path = raw.get("work_path") or raw.get("project_path") or ""
            canon = None
            plot_time = ""
            if work_path:
                from ..world.canon_os import CanonOS
                from ..world.timeline_truth import load_chapter_plot_entries

                canon = CanonOS.load(work_path)
                entries = load_chapter_plot_entries(work_path, chapter_id)
                plot_time = str(entries[0].get("time") or "") if entries else ""
            prev_chapter = None
            for item in raw.get("chapters") or []:
                try:
                    if isinstance(item, dict) and int(item.get("order") or 0) == int(chapter_id or 0) - 1:
                        prev_chapter = item
                        break
                except (TypeError, ValueError):
                    continue
            # test12 根因：大纲派定名单外的角色（含死者残响）实体登场——
            # 名单作为 lint 白名单下发，名单缺失时退化为不检查
            from .context import outline_allowed_names
            # 大纲派定名单优先——planning.character_names 是整个角色库，
            # 用它当白名单等于不设防（test12 ch1/ch4 实测漏报）
            allowed_names = outline_allowed_names(work_path, chapter_id)
            if allowed_names is None:
                outline_item = raw.get("chapter_outline")
                if isinstance(outline_item, dict):
                    allowed_names = list(outline_item.get("characters_involved") or []) or None
            if allowed_names:
                # 本章管线自产角色不算越位：闸3 采用的规划期 major 与写手
                # 申报的 minor 都是本章合法新面孔（test12 ch6 顾椟误报）
                extra = []
                planning = getattr(ctx, "planning", None)
                for m in (getattr(planning, "pending_majors", None) or []):
                    name = str((m.get("name") if isinstance(m, dict) else getattr(m, "name", "")) or "").strip()
                    if name:
                        extra.append(name)
                for m in (getattr(chapter_output, "new_minor_characters", None) or []):
                    if isinstance(m, dict):
                        name = str(m.get("name") or "").strip()
                        if name:
                            extra.append(name)
                allowed_names = list(dict.fromkeys([*allowed_names, *extra]))
            cross_report = check_cross_chapter(
                content,
                prev_chapter=prev_chapter,
                characters=raw.get("roles"),
                canon=canon,
                chapter_id=chapter_id,
                plot_time=plot_time,
                weights=(ctx.model_config or {}).get("cross_chapter_weights"),
                allowed_names=allowed_names,
            )
        except Exception:
            cross_report = {"score": 100, "dimensions": [], "issues": []}

        for issue in cross_report.get("issues") or []:
            review_reasons.append(issue.get("message", ""))
            ctx.add_issue(
                stage="chapter_postprocess",
                code=issue.get("code", "cross_chapter"),
                message=issue.get("message", ""),
                severity="warning",
                details=issue,
            )

        score = round((human.score + cross_report["score"]) / 2)

        def _dim(code: str) -> dict:
            for dim in cross_report.get("dimensions") or []:
                if dim.get("code") == code:
                    return {"issues": dim.get("issues") or [], "penalty": dim.get("penalty", 0)}
            return {"issues": [], "penalty": 0}

        artifact = {
            "chapter_id": chapter_id,
            "score": score,
            "grade": self._quality_grade(score),
            "char_count": len(content),
            "word_count": getattr(chapter_output, "word_count", 0),
            "review_required": (
                human.needs_refine or bool(cross_report.get("issues"))
            ),
            "review_reasons": review_reasons,
            "humanization": human.to_dict(),
            "cross_chapter": cross_report,
            # 兼容字段：F4/F2 的分项报告仍以旧键暴露
            "character_lint": _dim("character_lint"),
            "revelation_guard": _dim("repeated_revelation"),
        }
        self.orch._save_engine_artifact(
            "chapter_quality",
            artifact,
            chapter_id=chapter_id,
            summary=f"chapter quality {score}/100",
        )
        return artifact

    @staticmethod
    def _quality_grade(score: int) -> str:
        if score >= 90:
            return "A"
        if score >= 80:
            return "B"
        if score >= 70:
            return "C"
        if score >= 60:
            return "D"
        return "E"

    def _runtime_tick(self, ctx: ChapterPipelineContext, chapter_id: int, events: list, chapter_output) -> None:
        # EventExtractor 产出 CharacterEvent dataclass，而本方法的扇出消费者
        # （event_bus publish / WorldSimulator.simulate）契约是 List[dict]——
        # 入口统一归一化，防 "'CharacterEvent' object has no attribute 'get'"。
        events = [
            ev.to_dict() if hasattr(ev, "to_dict") and callable(ev.to_dict) else ev
            for ev in (events or [])
        ]
        try:
            from ..core.event_bus import get_event_bus
            bus = get_event_bus()
            bus.publish("chapter_written", {"chapter": chapter_id, "events": events or []})
            for ev in (events or []):
                bus.publish(ev.get("event_type", ""), ev)
            self._record_runtime_status(ctx, "event_bus", "ok")
        except Exception as e:
            self._optional_runtime_issue(ctx, "event_bus", e)

        try:
            from ..world.story_graph import StoryGraphEngine, StoryRuntime
            rt2 = StoryRuntime(StoryGraphEngine())
            rt2.tick(chapter_id, events or [])
            rt2.check_deadlines(chapter_id)
            self._record_runtime_status(ctx, "story_runtime", "ok")
        except Exception as e:
            self._optional_runtime_issue(ctx, "story_runtime", e)

        try:
            from ..world_os.world_simulator import WorldSimulator
            work_path = (
                (ctx.raw_context or {}).get("work_path")
                or getattr(self.orch, "work_path", "")
                or getattr(self.orch, "project_path", "")
            )
            simulator = WorldSimulator.load(work_path) if work_path else WorldSimulator()
            sim_result = simulator.simulate(chapter_id, events or [])
            details = {
                "chapter": sim_result.get("chapter"),
                "change_count": len(sim_result.get("changes") or []),
                "snapshot_chars": len(sim_result.get("snapshot") or ""),
            }
            if work_path:
                simulator.save(work_path)
                details["state_path"] = str(WorldSimulator.path_for(work_path))
            self._record_runtime_status(ctx, "world_simulator", "ok", details=details)
        except Exception as e:
            self._optional_runtime_issue(ctx, "world_simulator", e)

        try:
            from ..world.narrative_health import NarrativeHealth
            h = NarrativeHealth().assess()
            _logger.info(f"Health: {h['grade']}级 {h['composite']:.0f}分")
            self._record_runtime_status(ctx, "narrative_health", "ok")
        except Exception as e:
            self._optional_runtime_issue(ctx, "narrative_health", e)

        # V6.5: chapter DB record moved to _persist_chapter (OPT-05) so file + DB
        # writes stay consistent; no longer recorded here.

        try:
            from ..world.story_dashboard import StoryDashboard
            StoryDashboard().render(StoryDashboard().build(chapter_id))
            self._record_runtime_status(ctx, "story_dashboard", "ok")
        except Exception as e:
            self._optional_runtime_issue(ctx, "story_dashboard", e)

        try:
            from ..world.story_dashboard import StoryDashboard
            from ..world.foreshadow_engine import ForeshadowEngine, ForeshadowDebt
            work_path = getattr(self.orch, "work_path", "") or getattr(self.orch, "project_path", "")
            fs = ForeshadowEngine(work_path=work_path)
            d = StoryDashboard().build(chapter_id, foreshadow=ForeshadowDebt(fs).calculate())
            StoryDashboard().render(d)
            self._record_runtime_status(ctx, "foreshadow_dashboard", "ok")
        except Exception as e:
            self._optional_runtime_issue(ctx, "foreshadow_dashboard", e)

    def _record_runtime_status(
        self,
        ctx: ChapterPipelineContext,
        component: str,
        status: str,
        exc: Exception | None = None,
        details: dict | None = None,
    ) -> None:
        runtime = ctx.raw_context.setdefault("_optional_runtime", {})
        item = {"status": status}
        if details:
            item.update(details)
        if exc is not None:
            item.update({
                "message": str(exc),
                "error_type": type(exc).__name__,
            })
        runtime[component] = item

    def _optional_runtime_issue(self, ctx: ChapterPipelineContext, component: str, exc: Exception) -> None:
        if isinstance(exc, ImportError):
            _logger.info(f"Optional runtime component unavailable ({component}): {exc}")
            self._record_runtime_status(ctx, component, "unavailable", exc)
            return
        _logger.warning(f"Optional runtime component failed ({component}): {exc}")
        self._record_runtime_status(ctx, component, "failed", exc)
        ctx.add_issue(
            stage="chapter_postprocess",
            code=f"{component}_failed",
            message=str(exc),
            severity="warning",
            details={"component": component, "error_type": type(exc).__name__},
        )
