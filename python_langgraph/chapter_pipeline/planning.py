"""Planning stage for chapter writing."""

import asyncio

from .models import (
    ChapterPipelineContext,
    ChapterPlanningResult,
    CanonDebtExceeded,
    enforce_canon_failure_mode,
    handle_pipeline_failure,
)
from ..core.logger import get_logger as _get_logger
_logger = _get_logger("chapter_pipeline.planning")



class ChapterPlanningPipeline:
    """Plan characters, narrative structure, scenes, and dialogue."""

    def __init__(self, orchestrator):
        self.orch = orchestrator

    async def run(self, ctx: ChapterPipelineContext) -> ChapterPlanningResult:
        prep = ctx.preparation
        if prep is None:
            raise ValueError("ChapterPreparationResult is required")

        chapter_id = prep.chapter_id
        raw = ctx.raw_context

        # OPT-02: resolve the genre plugin context at the very start of planning and
        # bind it onto the shared pipeline context. Downstream (context assembly) then
        # injects it as a P0 section so token compression can never silently drop the
        # genre constraints — fixing "要求科幻却生成武侠" style drift.
        self._bind_genre_context(ctx, raw)

        # F3: 大纲-正文对账——本章大纲节拍若已在既往章节发生（canon 有账），
        # 就地注明不得重演；场景规划与写手随后都消费注明后的大纲。
        self._reconcile_outline(ctx, prep, raw)

        character_names, states, relationships, behavior_constraints, selected_characters = (
            self.orch._pipeline_prep_characters(raw, chapter_id)
        )

        character_mind = ""
        try:
            from ..character.character_mind import CharacterMind
            for c in (selected_characters or [])[:3]:
                mind = CharacterMind(character_id=getattr(c, "id", ""), name=getattr(c, "name", ""))
                character_mind += mind.snapshot() + "\n"
        except Exception as e:
            self._optional_issue(ctx, "character_mind", e)

        # V6.5: wire orphaned CharacterGraph
        character_graph_context = ""
        try:
            from ..world.character_graph import CharacterGraph
            cg = CharacterGraph()
            if selected_characters:
                for c in selected_characters[:5]:
                    for r in (getattr(c, 'relationships', None) or []):
                        cg.add_edge(getattr(c, 'name', ''), getattr(r, 'target_name', ''),
                                    getattr(r, 'relation_type', 'neutral'))
                character_graph_context = cg.to_prompt() if hasattr(cg, 'to_prompt') else ""
        except Exception as e:
            self._optional_issue(ctx, "character_graph", e)

        # DirectorAgent has side effects other engines may read, so it stays
        # sequential ahead of the parallel batch.
        try:
            from ..agent.director_agent import DirectorAgent
            DirectorAgent().direct(chapter_id, raw)
        except Exception as e:
            self._optional_issue(ctx, "director_agent", e)

        # P2 audit: only arc/story/world touch SQLite or files. The other five
        # engines are pure in-memory computations and stay on the event-loop thread
        # instead of consuming worker threads.
        health_result = self._capture_engine(self._assess_health)
        chapter_goal = self._capture_engine(
            self.orch._pipeline_chapter_goal, chapter_id
        )
        quest_context = self._capture_engine(self._build_quest_context)
        volume_context = self._capture_engine(
            self.orch._pipeline_volume_context, chapter_id
        )
        volume_blueprint_context = self._capture_engine(
            self.orch._pipeline_volume_blueprint, chapter_id
        )
        arc_result, story_graph, world_snapshot = await asyncio.gather(
            asyncio.to_thread(self._run_engine_in_worker, self.orch._pipeline_get_arc_progress),
            asyncio.to_thread(self._run_engine_in_worker, self.orch._pipeline_story_graph),
            asyncio.to_thread(self._run_engine_in_worker, self.orch._pipeline_world_sim_context, chapter_id),
            return_exceptions=True,
        )

        # Hard failures (previously un-guarded) must still fail the stage.
        for _label, _value in (
            ("arc_progress", arc_result),
            ("chapter_goal", chapter_goal),
            ("story_graph", story_graph),
            ("world_sim", world_snapshot),
            ("volume_context", volume_context),
            ("volume_blueprint", volume_blueprint_context),
        ):
            if isinstance(_value, BaseException):
                raise _value
        # Soft failures (previously guarded) degrade gracefully.
        if isinstance(health_result, BaseException):
            self._optional_issue(ctx, "narrative_health", health_result)
            health_result = ""
        if isinstance(quest_context, BaseException):
            self._optional_issue(ctx, "quest_manager", quest_context)
            quest_context = ""

        arc_progress, arc_summary = arc_result
        health_warning = health_result or ""

        canon_context = ""
        canon_writer_context = ""
        canon_planner_context = ""
        canon_plan = {}
        canon_bundle = {}
        canon_health = {}
        canon_bundle_fn = getattr(self.orch, "_pipeline_canon_bundle", None)
        canon_fn = getattr(self.orch, "_pipeline_canon_context", None)
        if callable(canon_bundle_fn):
            try:
                canon_bundle = canon_bundle_fn(
                    chapter_id,
                    raw,
                    prep.chapter_outline,
                    character_names,
                ) or {}
                canon_writer_context = str(canon_bundle.get("writer_context") or canon_bundle.get("content") or "")
                canon_planner_context = str(canon_bundle.get("planner_context") or "")
                canon_plan = canon_bundle.get("canon_plan") or {}
                canon_context = canon_writer_context
            except Exception as e:
                _logger.error(f"CanonOS failed (non-fatal): {e}")
                handle_pipeline_failure(
                    ctx,
                    stage="chapter_planning",
                    code="canon_context_failed",
                    exc=e,
                    component="canon_bundle",
                    strict_block=True,
                    details={"source": "canon_bundle"},
                    logger=_logger,
                )
        elif callable(canon_fn):
            try:
                canon_context = canon_fn(
                    chapter_id,
                    raw,
                    prep.chapter_outline,
                    character_names,
                )
                canon_writer_context = canon_context
            except Exception as e:
                _logger.error(f"CanonOS failed (non-fatal): {e}")
                handle_pipeline_failure(
                    ctx,
                    stage="chapter_planning",
                    code="canon_context_failed",
                    exc=e,
                    component="canon_context",
                    strict_block=True,
                    details={"source": "canon_context"},
                    logger=_logger,
                )

        canon_health_fn = getattr(self.orch, "_pipeline_canon_health", None)
        if callable(canon_health_fn):
            try:
                canon_health = canon_health_fn(raw, chapter_id, phase="pre_write") or {}
                self._enforce_canon_failure_mode(canon_health, phase="pre_write")
            except CanonDebtExceeded:
                raise
            except Exception as e:
                _logger.error(f"CanonOS health failed (non-fatal): {e}")
                handle_pipeline_failure(
                    ctx,
                    stage="chapter_planning",
                    code="canon_health_failed",
                    exc=e,
                    component="canon_health",
                    strict_block=True,
                    details={"phase": "pre_write"},
                    logger=_logger,
                )

        # story_graph / world_snapshot / volume_context / volume_blueprint_context
        # are computed in the OPT-01 parallel batch above.
        mode = ctx.generation_mode_config or {}
        word_min, word_max = self.orch._pipeline_word_band(ctx.raw_context)
        min_scenes, max_scenes = self._scene_count_range(word_min, word_max)

        planning_bundle_artifact = {}
        scenes = []
        directed_scenes = ""
        dialogue_plan = ""
        drama_guidance = ""

        if mode.get("planning_bundle"):
            try:
                from ..writing.planning_bundle import PlanningBundle, PlanningBundleResult
                cache_key = self._cache_key(ctx, chapter_id, prep, character_names)
                cached = self._cached_bundle(cache_key, chapter_id)
                if cached:
                    bundle = PlanningBundleResult.from_artifact(cached)
                else:
                    async_llm_fn = (
                        self.orch._stage_async_llm_fn("planner")
                        if hasattr(self.orch, "_stage_async_llm_fn")
                        else None
                    )
                    if async_llm_fn:
                        bundle = await PlanningBundle(async_llm_fn=async_llm_fn).aplan(
                            chapter_id=chapter_id,
                            chapter_outline=prep.chapter_outline,
                            timeline_hint=prep.timeline_hint,
                            character_names=character_names,
                            character_states=states,
                            relationships=relationships,
                            target_char_min=word_min,
                            target_char_max=word_max,
                        )
                    else:
                        llm_fn = (
                            self.orch._stage_llm_fn("planner")
                            if hasattr(self.orch, "_stage_llm_fn")
                            else getattr(self.orch, "_llm_fn", None)
                        )
                        bundle = PlanningBundle(llm_fn=llm_fn).plan(
                            chapter_id=chapter_id,
                            chapter_outline=prep.chapter_outline,
                            timeline_hint=prep.timeline_hint,
                            character_names=character_names,
                            character_states=states,
                            relationships=relationships,
                            target_char_min=word_min,
                            target_char_max=word_max,
                        )
                if bundle.scenes:
                    scenes = bundle.scenes
                    directed_scenes = bundle.directed_prompt
                    dialogue_plan = bundle.dialogue_prompt
                    drama_guidance = bundle.drama_guidance
                    planning_bundle_artifact = bundle.to_artifact()
                    if cache_key:
                        planning_bundle_artifact["cache_key"] = cache_key
                    self.orch._save_engine_artifact(
                        "planning_bundle",
                        planning_bundle_artifact,
                        chapter_id=chapter_id,
                        summary=f"{len(scenes)} bundled scenes",
                    )
                    _logger.info(f"PlanningBundle: {len(scenes)} scenes")
            except Exception as e:
                _logger.error(f"PlanningBundle failed (non-fatal): {e}")
                ctx.add_issue(
                    stage="chapter_planning",
                    code="planning_bundle_failed",
                    message=str(e),
                    severity="warning",
                )

        if not scenes and mode.get("scene_planning", True):
            try:
                scenes = await self._call_async_engine(
                    "_pipeline_plan_scenes_async",
                    "_pipeline_plan_scenes",
                    chapter_id, prep.chapter_outline, prep.timeline_hint, states, relationships,
                    min_scenes=min_scenes, max_scenes=max_scenes,
                )
            except TypeError:
                scenes = await self._call_async_engine(
                    "_pipeline_plan_scenes_async",
                    "_pipeline_plan_scenes",
                    chapter_id, prep.chapter_outline, prep.timeline_hint, states, relationships,
                )

        if not directed_scenes and mode.get("scene_director", True):
            directed_scenes = await self._call_async_engine(
                "_pipeline_direct_scenes_async",
                "_pipeline_direct_scenes",
                scenes, prep.chapter_outline, prep.timeline_hint
            )

        self.orch._pipeline_compress_context(chapter_id, raw)
        # M1 角色资格门：决策只为演员表内的活人生成；死者/残响转素材注入
        # （test12 根因 A：DecisionModel 给死者排动机，beat 指令与硬卡打架）
        from ..character.casting import (
            echo_material_block, filter_decision_names, sanitize_scene_beats,
        )
        from .context import outline_allowed_names
        _cast_allowed = outline_allowed_names(
            raw.get("work_path") or raw.get("project_path"), chapter_id
        )
        decision_names = filter_decision_names(
            character_names, raw.get("roles"), _cast_allowed
        )
        character_decisions_text = await self._call_async_engine(
            "_pipeline_decide_characters_async",
            "_pipeline_decide_characters",
            decision_names, states, prep.chapter_outline
        )
        echo_block = echo_material_block(raw.get("roles"), _cast_allowed)
        if echo_block:
            behavior_constraints = (
                f"{behavior_constraints}\n\n{echo_block}"
                if behavior_constraints else echo_block
            )
            if directed_scenes:
                directed_scenes += "\n（注意：残响素材角色不得作为行动主语，见【残响素材】约束。）"
        if not drama_guidance:
            drama_guidance = self.orch._pipeline_drama_guidance(scenes)

        # spec §2：规划期缺角检测 → major 自动创建（失败非致命）
        role_outcome = await self._ensure_required_roles(ctx, raw, chapter_id, scenes, character_names)
        if role_outcome["names"]:
            character_names = list(character_names) + role_outcome["names"]

        roles_text = raw.get("roles", "")
        role_section = self.orch._format_roles_for_writer(roles_text) if roles_text else ""
        if role_section:
            behavior_constraints = (
                f"{behavior_constraints}\n\n{role_section}"
                if behavior_constraints else role_section
            )

        scenes_dicts = [s.__dict__ if hasattr(s, "__dict__") else s for s in scenes] if scenes else None
        scenes_dicts, _beat_fixes = sanitize_scene_beats(scenes_dicts, raw.get("roles"))
        if _beat_fixes:
            _logger.info(f"CastingGate: {len(_beat_fixes)} beats constrained for deceased actors")
        if not dialogue_plan and mode.get("dialogue_plan", True):
            dialogue_plan = self.orch._pipeline_dialogue_plan(
                scenes_dicts, decision_names, relationships, chapter_id
            )
        if dialogue_plan:
            behavior_constraints = (
                f"{behavior_constraints}\n\n{dialogue_plan}"
                if behavior_constraints else dialogue_plan
            )
        # F1: canon 不再混入 behavior_constraints（会被写手系统提示 [:2500] 截断），
        # 改由 context 装配层以独立【既定事实】P0 段注入（canon_writer_context）。

        result = ChapterPlanningResult(
            character_states=states,
            relationships=relationships,
            behavior_constraints=behavior_constraints,
            selected_characters=selected_characters,
            character_names=character_names,
            character_mind=character_mind,
            arc_progress=arc_progress,
            arc_summary=arc_summary,
            health_warning=health_warning,
            chapter_goal=chapter_goal,
            story_graph=story_graph,
            world_snapshot=world_snapshot,
            volume_context=volume_context,
            volume_blueprint_context=volume_blueprint_context,
            quest_context=quest_context,
            canon_context=canon_context,
            canon_writer_context=canon_writer_context,
            canon_planner_context=canon_planner_context,
            canon_plan=canon_plan,
            canon_bundle=canon_bundle,
            canon_health=canon_health,
            scenes=scenes,
            scenes_dicts=scenes_dicts,
            directed_scenes=directed_scenes,
            character_decisions=character_decisions_text,
            dialogue_plan=dialogue_plan,
            drama_guidance=drama_guidance,
            planning_bundle=planning_bundle_artifact,
            role_section=role_section,
            pending_majors=role_outcome["created"],
        )
        ctx.planning = result
        self._save_planning_artifacts(result, chapter_id)
        return result

    def _cache_key(self, ctx, chapter_id, prep, character_names):
        if not hasattr(self.orch, "_artifact_cache_key"):
            return None
        return self.orch._artifact_cache_key(
            "planning_bundle",
            chapter_id=chapter_id,
            extra={
                "outline": prep.chapter_outline,
                "timeline": prep.timeline_hint,
                "mode": ctx.generation_mode,
                "characters": character_names,
            },
        )

    @staticmethod
    def _scene_count_range(word_min: int, word_max: int) -> tuple[int, int]:
        target = word_min or word_max or 0
        if target >= 5000:
            return 5, 7
        if target >= 3000:
            return 4, 6
        if target >= 2500:
            return 4, 5
        if target >= 1500:
            return 3, 4
        return 2, 3

    def _assess_health(self) -> str:
        """Run the lightweight in-memory narrative health pre-check."""
        from ..world.narrative_health import NarrativeHealth
        health = NarrativeHealth().assess()
        if health["grade"] in ("C", "D"):
            health_warning = f"{health['grade']}级"
            _logger.warning(f"Health pre-check: {health_warning}")
            return health_warning
        return ""

    def _build_quest_context(self) -> str:
        """Build lightweight in-memory quest context."""
        from ..world.quest_manager import QuestManager
        return QuestManager().build_context()

    @staticmethod
    def _capture_engine(fn, *args):
        try:
            return fn(*args)
        except BaseException as exc:
            return exc

    async def _call_async_engine(
        self,
        async_name: str,
        sync_name: str,
        *args,
        **kwargs,
    ):
        async_fn = getattr(self.orch, async_name, None)
        if callable(async_fn):
            return await async_fn(*args, **kwargs)
        return getattr(self.orch, sync_name)(*args, **kwargs)

    def _run_engine_in_worker(self, fn, *args):
        try:
            return fn(*args)
        finally:
            db = getattr(self.orch, "__dict__", {}).get("world_state_db")
            if db is None:
                db = getattr(self.orch, "_world_state_db", None)
            close_thread_connection = getattr(db, "close_thread_connection", None)
            if callable(close_thread_connection):
                close_thread_connection()

    def _bind_genre_context(self, ctx: ChapterPipelineContext, raw: dict) -> None:
        """OPT-02: detect genre and build its constraint block, storing both on ctx.

        Reuses the orchestrator's genre plugin resolution so the plugin guidelines /
        world rules become a single non-droppable context block. Any failure degrades
        to an empty genre_context (never blocks generation)."""
        genre = str(raw.get("novel_genre") or raw.get("genre") or "").strip()
        ctx.genre = genre
        ctx.genre_context = ""
        ctx.genre_guidelines = ""
        ctx.genre_plugin = None
        if not genre or genre == "其他":
            return
        try:
            genre_guidelines, plugin = self.orch._pipeline_genre_guidelines(raw)
            ctx.genre_context = genre_guidelines or ""
            ctx.genre_guidelines = genre_guidelines or ""
            ctx.genre_plugin = plugin
            if ctx.genre_context:
                _logger.info(f"Genre bound (OPT-02): {genre} ({len(ctx.genre_context)} chars)")
        except Exception as e:
            self._optional_issue(ctx, "genre_plugin", e)

    def _enforce_canon_failure_mode(self, canon_health: dict, phase: str) -> None:
        enforce_canon_failure_mode(self.orch.model_config, canon_health, phase, _logger)

    def _reconcile_outline(self, ctx: ChapterPipelineContext, prep, raw: dict) -> None:
        """F3: 场景规划前把大纲节拍与 canon 已发生事实对账（失败非致命）。"""
        try:
            work_path = (raw or {}).get("work_path") or (raw or {}).get("project_path") or ""
            if not work_path or not getattr(prep, "chapter_outline", ""):
                return
            from ..world.canon_os import CanonOS
            canon = CanonOS.load(work_path)
            if not canon.nodes:
                return
            from .outline_reconcile import reconcile_outline_with_canon
            nodes = [
                node.to_dict() if hasattr(node, "to_dict") else node
                for node in canon.nodes.values()
            ]
            result = reconcile_outline_with_canon(
                prep.chapter_outline, nodes, prep.chapter_id
            )
            if result["consumed"]:
                prep.chapter_outline = result["outline"]
                ctx.add_issue(
                    stage="chapter_planning",
                    code="outline_beats_consumed",
                    message=(
                        f"{len(result['consumed'])} 个大纲节拍已在既往章节发生，"
                        "已注明不得重演"
                    ),
                    severity="info",
                    details={"consumed": result["consumed"]},
                )
                _logger.info(
                    f"Outline reconcile: {len(result['consumed'])} beats already consumed"
                )
        except Exception as e:
            self._optional_issue(ctx, "outline_reconcile", e)

    async def _ensure_required_roles(self, ctx, raw, chapter_id, scenes, character_names) -> dict:
        """返回 {"created": 待采用的新角色档案, "names": 需并入本章名单的角色名}。

        created 只存在于内存——闸 3 把落盘推迟到 postprocess 判定采用之后。
        """
        empty = {"created": [], "names": []}
        try:
            import json as _json
            from ..character.major_creator import collect_missing_roles, create_major_characters
            from ..character.tier import known_names

            work_path = raw.get("work_path") or raw.get("project_path") or ""
            if not work_path:
                return empty
            roles_raw = raw.get("roles", "")
            try:
                characters = _json.loads(str(roles_raw)) if roles_raw else {}
            except Exception:
                characters = {}
            known = known_names(characters) | set(character_names or [])
            missing = collect_missing_roles(scenes, known)
            if not missing:
                return empty
            async_llm_fn = (
                self.orch._stage_async_llm_fn("planner")
                if hasattr(self.orch, "_stage_async_llm_fn") else None
            )
            outcome = await create_major_characters(
                work_path, self.orch.work_id,
                getattr(self.orch, "world_state_db", None),
                missing, chapter_id, async_llm_fn,
                genre=str(raw.get("genre", "")),
            )
            created = outcome["created"]
            if outcome["truncated"]:
                ctx.add_issue(
                    stage="chapter_planning", code="major_creation_truncated",
                    message=f"本章规划期新增角色超限，已截断：{'、'.join(outcome['truncated'])}",
                    severity="warning",
                )
            # 复用命中的老角色也要进本章名单，否则 writer 不知道该找谁顶岗
            reused_names = [r["name"] for r in outcome["reused"] if r.get("name")]
            if reused_names:
                _logger.info(f"planning: 本章复用已有角色 {'、'.join(reused_names)}")
            if not created:
                return {"created": [], "names": reused_names}
            # 让本章 writer 上下文立即包含新角色（role_section 在本方法之后构建）
            if isinstance(characters, dict):
                for char in created:
                    characters[f"char_auto_{char['name']}"] = char
                raw["roles"] = _json.dumps(characters, ensure_ascii=False)
            labels = "、".join(
                f"{c['name']}（{c.get('identity', '')}）" if c.get("identity") else c["name"]
                for c in created
            )
            emit = getattr(self.orch, "_emit_progress", None)
            if callable(emit):
                await emit({
                    "type": "character_update", "action": "major_created",
                    "names": [c["name"] for c in created], "chapter_id": chapter_id,
                    "message": f"本章新增角色：{labels}",
                })
            _logger.info(f"planning: 本章自动创建主要角色 {labels}（待正文采用后落盘）")
            return {
                "created": created,
                "names": reused_names + [c["name"] for c in created],
            }
        except Exception as e:
            self._optional_issue(ctx, "major_creator", e)
            return empty

    def _optional_issue(self, ctx: ChapterPipelineContext, component: str, exc: Exception) -> None:
        _logger.warning(f"Optional planning component failed ({component}): {exc}")
        ctx.add_issue(
            stage="chapter_planning",
            code=f"{component}_failed",
            message=str(exc),
            severity="warning",
            details={"component": component, "error_type": type(exc).__name__},
        )

    def _cached_bundle(self, cache_key, chapter_id):
        if not cache_key or not hasattr(self.orch, "_get_cached_engine_artifact"):
            return None
        return self.orch._get_cached_engine_artifact(
            "planning_bundle", cache_key, chapter_id=chapter_id
        )

    def _save_planning_artifacts(self, result: ChapterPlanningResult, chapter_id: int) -> None:
        artifacts = [
            (
                "chapter_goal",
                {"content": result.chapter_goal},
                "chapter goal context",
                result.chapter_goal,
            ),
            (
                "story_graph",
                {"content": result.story_graph},
                "story graph context",
                result.story_graph,
            ),
            (
                "character_mind",
                {"content": result.character_mind, "characters": result.character_names},
                "character mind snapshots",
                result.character_mind,
            ),
            (
                "world_snapshot",
                {"content": result.world_snapshot},
                "world simulator snapshot",
                result.world_snapshot,
            ),
            (
                "canon_context",
                {
                    "content": result.canon_context,
                    "writer_context": result.canon_writer_context,
                    "planner_context": result.canon_planner_context,
                    "canon_plan": result.canon_plan,
                },
                "canon os context",
                result.canon_context or result.canon_plan,
            ),
            (
                "scene_plan",
                {"scene_count": len(result.scenes or []), "scenes": result.scenes_dicts or []},
                "planned chapter scenes",
                result.scenes_dicts,
            ),
        ]
        for artifact_type, data, summary, value in artifacts:
            if value:
                self.orch._save_engine_artifact(
                    artifact_type,
                    data,
                    chapter_id=chapter_id,
                    summary=summary,
                )
