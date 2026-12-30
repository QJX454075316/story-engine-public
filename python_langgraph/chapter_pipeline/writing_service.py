"""Writing-domain chapter pipeline methods（v7.8 P5a：从 PipelineWritingMixin 迁出）。

约定：
- 持有 orchestrator 引用；跨方法/组件访问一律经 self.orch.*（含调用本服务
  其他方法也走 orch 委托桩），保持 "patch orch 同名方法即可拦截" 的语义。
- _select_recent_chapters / _previous_chapter_handoff 保持 staticmethod /
  classmethod——tests 直接在 PipelineWritingMixin 类上以未绑定方式调用，
  委托桩必须维持相同形态。
- 消费方：chapter_pipeline/{preparation,planning,context,writing}.py 经
  self.orch._pipeline_* 委托桩访问（见 pipeline_writing_mixin.py）。
"""

import asyncio
import json
import re
from dataclasses import asdict, is_dataclass
from typing import Dict, List, Optional, Any
from ..character.character_profile import CharacterProfile
from ..core.chapter_number import parse_chapter_number
from ..core.logger import get_logger as _get_logger
from ..outline_guard import ensure_chapter_plan
from ..world.context_builder import CharacterDecision
from ..world.plot_engine import PlotDecision

_logger = _get_logger("orchestrator.pipeline")


class WritingPipelineService:
    """Writing-domain pipeline methods（原 PipelineWritingMixin 实现）。"""

    def __init__(self, orch: Any):
        self.orch = orch

    def _pipeline_plan_scenes(self, chapter_id, chapter_outline: str, timeline_hint: str,
                              states: dict, relationships: dict,
                              character_arc_context: str = "",  # V3.0
                              min_scenes: int = 2,
                              max_scenes: int = 5) -> Optional[list]:
        """Plan scenes for this chapter via ScenePlanner (LLM-powered, fallback to rules)."""
        chapter_scenes = None
        try:
            from ..writing.scene_planner import ScenePlanner
            scene_planner = ScenePlanner(db=self.orch._get_world_db(), llm_fn=self.orch._simple_llm)
            chapter_arcs = None
            if self.orch.hierarchical_planner:
                active = self.orch.hierarchical_planner.get_active_arcs(self.orch.work_id)
                chapter_arcs = [a for a in active if a["level"] == "chapter"]
            chapter_arc = chapter_arcs[0] if chapter_arcs else None
            chapter_scenes = scene_planner.plan_scenes_with_llm(
                work_id=self.orch.work_id,
                chapter_arc=chapter_arc,
                character_states=list(states.values()) if states else None,
                relationships=[
                    r.to_dict() if hasattr(r, "to_dict") else r
                    for r in relationships.values()
                ] if relationships else None,
                chapter_outline=chapter_outline,
                chapter_order=int(chapter_id) if chapter_id else 0,
                timeline_context=timeline_hint,
                character_arc_context=character_arc_context,  # V3.0
                min_scenes=min_scenes,
                max_scenes=max_scenes,
            )
            if chapter_scenes:
                _logger.info(f"Planned {len(chapter_scenes)} scenes for chapter {chapter_id}")
                self._pipeline_persist_scenes(chapter_scenes, chapter_id)
        except Exception as e:
            _logger.error(f"Scene planning failed (non-fatal): {e}")
        return chapter_scenes

    async def _pipeline_plan_scenes_async(
        self,
        chapter_id,
        chapter_outline: str,
        timeline_hint: str,
        states: dict,
        relationships: dict,
        character_arc_context: str = "",
        min_scenes: int = 2,
        max_scenes: int = 5,
    ) -> Optional[list]:
        """Run scene-planning LLM natively async, then persist via a DB worker."""
        try:
            from ..writing.scene_planner import ScenePlanner
            async_llm_fn = (
                self.orch._stage_async_llm_fn("planner")
                if hasattr(self.orch, "_stage_async_llm_fn")
                else None
            )
            scene_planner = ScenePlanner(
                db=self.orch._get_world_db(),
                llm_fn=getattr(self.orch, "_simple_llm", None),
                async_llm_fn=async_llm_fn,
            )
            chapter_arcs = None
            if self.orch.hierarchical_planner:
                active = self.orch.hierarchical_planner.get_active_arcs(self.orch.work_id)
                chapter_arcs = [a for a in active if a["level"] == "chapter"]
            chapter_arc = chapter_arcs[0] if chapter_arcs else None
            chapter_scenes = await scene_planner.aplan_scenes_with_llm(
                work_id=self.orch.work_id,
                chapter_arc=chapter_arc,
                character_states=list(states.values()) if states else None,
                relationships=[
                    r.to_dict() if hasattr(r, "to_dict") else r
                    for r in relationships.values()
                ] if relationships else None,
                chapter_outline=chapter_outline,
                chapter_order=int(chapter_id) if chapter_id else 0,
                timeline_context=timeline_hint,
                character_arc_context=character_arc_context,
                min_scenes=min_scenes,
                max_scenes=max_scenes,
            )
            if chapter_scenes:
                _logger.info(f"Async planned {len(chapter_scenes)} scenes for chapter {chapter_id}")
                await asyncio.to_thread(
                    self._pipeline_persist_scenes_in_worker,
                    chapter_scenes,
                    chapter_id,
                )
            return chapter_scenes
        except Exception as e:
            _logger.error(f"Async scene planning failed (non-fatal): {e}")
            return None

    def _pipeline_persist_scenes(self, chapter_scenes, chapter_id) -> None:
        for scene in chapter_scenes:
            try:
                self.orch._get_world_db().create_scene(
                    work_id=self.orch.work_id, chapter_id=str(chapter_id),
                    title=scene.title, objective=scene.objective,
                    conflict=scene.conflict, reveal=scene.reveal,
                    emotional_change=scene.emotional_change,
                    relationship_change=scene.relationship_change,
                    characters=scene.characters, location=scene.location,
                    word_count_target=scene.word_count_target,
                    scene_order=scene.scene_order,
                    reader_goal=scene.reader_goal, emotion_goal=scene.emotion_goal,
                    drama_type=scene.drama_type,
                    beats=[
                        beat.__dict__ if hasattr(beat, "__dict__") else beat
                        for beat in scene.beats
                    ] if scene.beats else None,
                    tension_start=scene.tension_start, tension_end=scene.tension_end,
                )
            except Exception:
                pass

    def _pipeline_persist_scenes_in_worker(self, chapter_scenes, chapter_id) -> None:
        try:
            self._pipeline_persist_scenes(chapter_scenes, chapter_id)
        finally:
            db = self.orch._get_world_db()
            close_thread_connection = getattr(db, "close_thread_connection", None)
            if callable(close_thread_connection):
                close_thread_connection()

    def _pipeline_direct_scenes(self, chapter_scenes, chapter_outline: str, timeline_hint: str) -> str:
        """Convert scene plans to directed beats via SceneDirector."""
        directed_scenes_prompt = ""
        if not chapter_scenes:
            return directed_scenes_prompt
        try:
            scenes_dicts_for_director = [
                {
                    "index": i, "title": s.title, "objective": s.objective,
                    "conflict": s.conflict, "characters": s.characters,
                    "target_words": s.word_count_target or 1500,
                    "tension_target": s.tension_start or 50,
                    "target_emotion": s.emotion_goal or "紧张",
                }
                for i, s in enumerate(chapter_scenes)
            ]
            directed = self.orch.scene_director.direct_with_llm(
                scenes_dicts_for_director,
                context=f"{chapter_outline}\n{timeline_hint}",
            )
            directed_scenes_prompt = self.orch.scene_director.to_chapter_prompt(directed)
            _logger.info(f"SceneDirector: {sum(len(ds.beats) for ds in directed)} beats across {len(directed)} scenes")
        except Exception as e:
            _logger.error(f"SceneDirector failed (non-fatal): {e}")
        return directed_scenes_prompt

    async def _pipeline_direct_scenes_async(
        self,
        chapter_scenes,
        chapter_outline: str,
        timeline_hint: str,
    ) -> str:
        if not chapter_scenes:
            return ""
        try:
            scenes_dicts_for_director = [
                {
                    "index": i, "title": scene.title, "objective": scene.objective,
                    "conflict": scene.conflict, "characters": scene.characters,
                    "target_words": scene.word_count_target or 1500,
                    "tension_target": scene.tension_start or 50,
                    "target_emotion": scene.emotion_goal or "紧张",
                }
                for i, scene in enumerate(chapter_scenes)
            ]
            direct_async = getattr(self.orch.scene_director, "direct_with_llm_async", None)
            if callable(direct_async):
                directed = await direct_async(
                    scenes_dicts_for_director,
                    context=f"{chapter_outline}\n{timeline_hint}",
                )
            else:
                directed = await asyncio.to_thread(
                    self.orch.scene_director.direct_with_llm,
                    scenes_dicts_for_director,
                    f"{chapter_outline}\n{timeline_hint}",
                )
            prompt = self.orch.scene_director.to_chapter_prompt(directed)
            _logger.info(
                f"SceneDirector: {sum(len(scene.beats) for scene in directed)} "
                f"async beats across {len(directed)} scenes"
            )
            return prompt
        except Exception as e:
            _logger.error(f"Async SceneDirector failed (non-fatal): {e}")
            return ""

    def _pipeline_compress_context(self, chapter_id, context: Dict[str, Any]) -> None:
        """Build story bible, compress episodes at 10-chapter boundaries."""
        try:
            cc = self.orch.context_compressor
            cc.build_story_bible(self.orch.work_id)
            ch_num = int(chapter_id) if chapter_id else 0
            if ch_num > 0 and ch_num % 10 == 0:
                recent = context.get("recent_chapters", [])
                if recent:
                    recent_texts = [c.get("content", "") if isinstance(c, dict) else str(c) for c in recent]
                    recent_ids = list(range(max(1, ch_num - len(recent)), ch_num))
                    cc.compress_episode(recent_texts, recent_ids)
                    _logger.info(f"ContextCompressor: compressed episode at chapter {ch_num}")
        except Exception as e:
            _logger.error(f"ContextCompressor failed (non-fatal): {e}")

    @staticmethod
    def _select_recent_chapters(context: dict) -> list:
        """Chapters preceding the TARGET chapter, not the tail of the book.

        `recent_chapters` from the caller is `work.chapters[-3:]` — correct when
        appending, wrong when regenerating a middle chapter (rewriting ch2 would
        hand the writer ch8-10 and an ending handoff from ch10)."""
        chapters = context.get("chapters") or []
        target = context.get("chapter_id") or context.get("chapter_index") or 0
        try:
            target = int(target)
        except (TypeError, ValueError):
            target = 0
        if target > 0 and isinstance(chapters, list) and chapters:
            prior = []
            for ch in chapters:
                if not isinstance(ch, dict):
                    continue
                try:
                    order = int(ch.get("order") or 0)
                except (TypeError, ValueError):
                    continue
                if 0 < order < target:
                    prior.append((order, ch))
            prior.sort(key=lambda item: item[0])
            return [ch for _, ch in prior[-3:]]
        return context.get("recent_chapters", [])

    @classmethod
    def _previous_chapter_handoff(cls, context: dict, target=None) -> str:
        """Ending-of-previous-chapter block for prompt injection.

        Appended to chapter_outline in preparation so EVERY downstream stage
        (scene planning, scene director, writer) starts from the previous
        chapter's actual end state — injecting only at context assembly was
        not enough: scene beats planned without it re-staged finished events,
        and the writer follows beats over the recap."""
        ctx = dict(context or {})
        if target:
            ctx["chapter_id"] = target
        prior = cls._select_recent_chapters(ctx)
        last = prior[-1] if prior and isinstance(prior[-1], dict) else None
        content = str((last or {}).get("content") or "").strip()
        if not content:
            return ""
        tail = content[-400:]
        block = (
            "【上一章结尾实录 — 衔接契约】\n"
            f"……{tail}\n"
            "（本章场景规划与开篇必须从以上结尾状态无缝继续：人物位置、在场人员、"
            "未解除的危机与上文保持一致；禁止重演或改写已经发生的事件。）"
        )
        # F3 衔接契约 v2：定稿时抽取的结构化开放线头；旧章节（F3 前生成）
        # 无此字段时现场从结尾抽取——qwen3.8-max 重放 ch27 实证：纯 400 字
        # 弱契约不足以让写手承接上一章死局，升格措辞必须对旧数据同样生效
        try:
            from ..writing.open_threads import (
                extract_open_threads,
                has_threads,
                render_open_threads,
            )
            threads = (last or {}).get("open_threads")
            if not has_threads(threads):
                from ..writing.character_lint import parse_characters
                names = [c.get("name") for c in parse_characters(ctx.get("roles"))]
                threads = extract_open_threads(content, names)
            if has_threads(threads):
                block = f"{block}\n{render_open_threads(threads)}"
        except Exception:
            pass
        # M2 叙事账本：未回收承诺 + 数值状态快照 + 时间体系（跨章状态载体）
        try:
            from ..world.story_ledger import StoryLedger
            work_path = ctx.get("work_path") or ctx.get("project_path") or ""
            if work_path:
                ledger = StoryLedger.load(work_path)
                total = 0
                try:
                    from ..outline_model import OutlineDoc
                    from pathlib import Path as _P
                    total = OutlineDoc.load(_P(work_path) / "outline.json").total_chapters()
                except Exception:
                    total = 0
                ledger_block = ledger.render_context(
                    int(ctx.get("chapter_id") or 0), total
                )
                if ledger_block:
                    block = f"{block}\n\n{ledger_block}"
        except Exception:
            pass
        return block

    def _pipeline_assemble_writing_context(self, context: dict, state, plot_decision, character_decisions,
                                           memory_context, chapter_outline: str, timeline_hint: str,
                                           behavior_constraints: str, scenes_dicts, arc_progress, arc_summary: str,
                                           directed_scenes_prompt: str, character_decisions_text: str,
                                           suspense_reminder: str, role_section: str,
                                           # V6 Simplified: 8 key blocks
                                           story_graph_context: str = "", working_memory_context: str = "",
                                           chapter_goal_context: str = "", character_mind_context: str = "",
                                           world_sim_context: str = "",
                                           volume_bp_context: str = "", volume_context: str = "",
                                           director_ctx: str = "",
                                           quest_context: str = "",
                                           genre_context: str = "",
                                           canon_context: str = "",
                                           character_cards: str = "") -> tuple:
        """V6: Assemble WritingContext with max 8 blocks."""
        _user_request = context.get("user_request", "")
        extra_parts = []
        if suspense_reminder:
            extra_parts.append(suspense_reminder)
        if directed_scenes_prompt:
            extra_parts.append(directed_scenes_prompt)
        if character_decisions_text:
            extra_parts.append(character_decisions_text)
        if extra_parts:
            _user_request = "\n\n".join(extra_parts) + ("\n\n" + _user_request if _user_request else "")

        # v5 Context OS: detect chapter type to drive per-category token budget.
        # Uses tension from story state + outline text as the stage objective.
        # Falls back to "default" (single-pool allocation) on any error.
        chapter_type = "default"
        try:
            _tension = getattr(state, "tension", 50) or 50
            _stage_obj = {"objective": chapter_outline or ""}
            chapter_type = self.orch.token_allocator.detect_type(
                tension=_tension, pressure=0, stage_obj=_stage_obj
            )
        except Exception:
            pass

        writing_context = self.orch._build_chapter_writing_context(
            work_id=self.orch.work_id,
            novel_title=context.get("novel_title", "未命名"),
            novel_genre=context.get("novel_genre", "其他"),
            story_state=state,
            plot_decision=plot_decision or PlotDecision(plot_id="default", title="剧情发展", description="继续推进故事"),
            character_decisions=character_decisions,
            world_agent=self.orch._world_agent,
            memory_context=memory_context,
            recent_chapters=self.orch._select_recent_chapters(context),
            current_chapter_title=context.get("chapter_title", ""),
            current_chapter_excerpt=context.get("chapter_excerpt", ""),
            user_request=_user_request,
            chapter_outline=chapter_outline,
            chapter_key_events=context.get("chapter_key_events", ""),
            chapter_characters=context.get("chapter_characters", ""),
            behavior_constraints=behavior_constraints,
            timeline_context=timeline_hint,
            scenes=scenes_dicts,
            arc_progress=arc_progress,
            arc_summary=arc_summary,
            budget=8000,
            # V6 Simplified: 8 key blocks
            story_graph_context=story_graph_context,
            working_memory_context=working_memory_context,
            chapter_goal_context=chapter_goal_context,
            character_mind_context=character_mind_context,
            world_sim_context=world_sim_context,
            volume_bp_context=volume_bp_context,
            volume_context=volume_context,
            chapter_type=chapter_type,
            genre_context=genre_context,
            canon_context=canon_context,
            character_cards=character_cards,
        )

        if role_section:
            if not writing_context.character_states:
                writing_context.character_states = role_section
            else:
                writing_context.character_states = writing_context.character_states + "\n\n" + role_section

        return writing_context, _user_request

    def _pipeline_simulate(self, chapter_scenes, character_names: list, states: dict, _user_request: str) -> tuple:
        """Pre-simulate key scenes via NarrativeSimulator."""
        simulation_prompt = ""
        _user_request_ext = _user_request
        if not chapter_scenes:
            return simulation_prompt, _user_request_ext
        try:
            sim_participants = []
            for name in (character_names[:5] if character_names else []):
                p = {"name": name, "values": [], "fears": [], "desires": [], "weaknesses": [], "known_facts": []}
                state = states.get(name) if states else None
                if state:
                    p["values"] = getattr(state, 'values', []) or []
                    p["fears"] = getattr(state, 'fears', []) or []
                    p["desires"] = getattr(state, 'desires', []) or []
                    p["weaknesses"] = getattr(state, 'weaknesses', []) or []
                sim_participants.append(p)
            sim_scenes = [{"index": i, "title": s.title, "objective": s.objective,
                           "conflict": s.conflict} for i, s in enumerate(chapter_scenes)]
            sim_results = self.orch.narrative_simulator.simulate_chapter(
                sim_scenes, sim_participants, context={"location": "", "time": ""},
            )
            simulation_prompt = self.orch.narrative_simulator.to_chapter_prompt(sim_results)
            if simulation_prompt:
                _logger.info(f"NarrativeSimulator: {len(sim_results)} scenes simulated")
                _user_request_ext = simulation_prompt + ("\n\n" + _user_request if _user_request else "")
        except Exception as e:
            _logger.error(f"NarrativeSimulator failed (non-fatal): {e}")
        return simulation_prompt, _user_request_ext

    def _pipeline_style_selection(self, context: Dict[str, Any]) -> Any:
        """Resolve StyleSelection via context > model_config > genre plugin > fallback."""
        from ..writing.style_packs import StyleSelection, get_style_pack_registry

        registry = None
        try:
            registry = get_style_pack_registry()
        except Exception as e:
            _logger.error(f"Style pack registry unavailable (non-fatal): {e}")

        for source, name in (
            ("context", (context or {}).get("style_profile")),
            ("config", (self.orch.model_config or {}).get("style_profile")),
        ):
            if not name or registry is None:
                continue
            try:
                selection = registry.resolve(str(name))
            except Exception as e:
                _logger.error(f"Style resolve '{name}' failed (non-fatal): {e}")
                selection = None
            if selection is not None:
                selection.source = source
                _logger.info(f"Style selected from {source}: {name}")
                return selection
            _logger.warning(f"Unknown style_profile '{name}' from {source}, falling back")

        try:
            genre = (context or {}).get("novel_genre", "")
            if genre:
                plugin = self.orch.genre_plugin_registry.get(genre)
                if plugin:
                    profile = plugin.get_style_profile()
                    if profile is not None:
                        return StyleSelection(profile=profile, pack=None, source="plugin")
        except Exception as e:
            _logger.error(f"StyleEngine plugin profile failed (non-fatal): {e}")

        # Fallback must always produce a profile — a chapter written with no
        # style instructions at all is the worst outcome (test9).
        from ..writing.style_engine import StyleProfile
        return StyleSelection(profile=StyleProfile.web_novel_fast(), pack=None, source="fallback")

    def _pipeline_select_style(self, context: Dict[str, Any]) -> Optional[Any]:
        """Select StyleProfile (legacy interface; see _pipeline_style_selection)."""
        return self.orch._pipeline_style_selection(context).profile

    def _pipeline_word_band(self, context: Dict[str, Any]) -> tuple:
        """Chapter word band: style pack override > model_config > 600/1200."""
        cfg = self.orch.model_config or {}
        try:
            word_min = int(cfg.get("chapter_word_min", 600) or 600)
            word_max = int(cfg.get("chapter_word_max", 1200) or 1200)
        except (TypeError, ValueError):
            word_min, word_max = 600, 1200
        try:
            pack = self.orch._pipeline_style_selection(context).pack
            if pack is not None:
                cfg_min, cfg_max = word_min, word_max
                if pack.chapter_word_min:
                    word_min = int(pack.chapter_word_min)
                if pack.chapter_word_max:
                    word_max = int(pack.chapter_word_max)
                # test12：配置 chapter_word_min=3000 被 fanqie_scifi 的
                # 1800-2500 静默覆盖，用户看到的是"字数永远不达标"
                if (word_min, word_max) != (cfg_min, cfg_max) and (
                    cfg.get("chapter_word_min") or cfg.get("chapter_word_max")
                ):
                    _logger.warning(
                        "Style pack overrides configured word band: "
                        f"config {cfg_min}-{cfg_max} -> pack {word_min}-{word_max} "
                        f"(style={getattr(pack, 'name', '?')})"
                    )
        except Exception as e:
            _logger.error(f"Style pack word band failed (non-fatal): {e}")
        return word_min, word_max

    def _pipeline_genre_guidelines(self, context: Dict[str, Any]) -> tuple:
        """Get genre-specific writer guidelines and world rules."""
        genre_guidelines = ""
        genre_plugin = None
        try:
            genre = context.get("novel_genre", "")
            if genre and genre != "其他":
                registry = self.orch.genre_plugin_registry
                genre_plugin = registry.get(genre)
                genres = self._parse_genres(genre)
                if len(genres) > 1:
                    try:
                        from ..plugin_router import PluginRouter
                        merged = PluginRouter(registry).route(genres)
                        merged_text = merged.to_prompt_text()
                        if merged_text:
                            note = f"\n\n【多体裁融合】\n{merged.merge_notes}" if merged.merge_notes else ""
                            genre_guidelines = merged_text + note
                            self.orch._save_engine_artifact(
                                "genre_profile",
                                merged.__dict__,
                                summary=f"merged genres: {', '.join(merged.plugins_used)}",
                            )
                            _logger.info(f"PluginRouter merged: {', '.join(merged.plugins_used)}")
                    except Exception as e:
                        _logger.error(f"PluginRouter failed (non-fatal): {e}")
                if genre_plugin:
                    if not genre_guidelines:
                        genre_guidelines = genre_plugin.get_context_block()
                    if genre_guidelines:
                        self.orch._save_engine_artifact(
                            "genre_profile",
                            {
                                "genre": genre,
                                "plugin": genre_plugin.genre_name if genre_plugin else "",
                                "guidelines": genre_guidelines,
                            },
                            summary=f"genre plugin: {genre_plugin.genre_name if genre_plugin else genre}",
                        )
                        _logger.info(f"GenrePlugin '{genre_plugin.genre_name}' loaded guidelines")
                else:
                    genre_guidelines = f"【体裁约束】\n这是一部{genre}类型的小说，所有的情节、人物设定、对话风格和世界观必须符合{genre}类型的典型特征。请严格避免其他类型（如悬疑、都市、科幻）的典型元素。"
                    _logger.warning(f"No GenrePlugin for '{genre}', using fallback constraint")
        except Exception as e:
            _logger.error(f"GenrePlugin failed (non-fatal): {e}")
        return genre_guidelines, genre_plugin

    def _parse_genres(self, genre: str) -> list:
        """Parse a genre string into possible composite genre tags."""
        if not genre:
            return []
        parts = re.split(r"[+＋/、,，|｜\s]+", str(genre))
        parts = [p.strip() for p in parts if p.strip()]
        if len(parts) > 1:
            return parts
        known = ["都市", "校园", "恋爱", "言情", "修仙", "仙侠", "玄幻", "武侠",
                 "科幻", "赛博朋克", "末世", "悬疑", "推理", "刑侦", "历史", "奇幻", "魔法"]
        found = [g for g in known if g in str(genre)]
        return found or [str(genre)]

    def _pipeline_critic_dimensions(self, context: Dict[str, Any], genre_plugin) -> Dict[str, Dict[str, Any]]:
        """Collect genre critic dimensions for the writing-loop critic.

        单体裁：genre_plugin.get_critic_dimensions()；
        多体裁融合：PluginRouter 合并后的 profile.critic_dimensions（权重叠加语义）。
        这些维度此前由 plugin 定义但无任何消费方（死数据），现在注入 CriticAgent。
        """
        try:
            if genre_plugin is not None and hasattr(genre_plugin, "get_critic_dimensions"):
                dims = genre_plugin.get_critic_dimensions() or {}
                if dims:
                    return dict(dims)
            genre = (context or {}).get("novel_genre", "")
            # v7.9 P3 删除了 orch 上的 _parse_genres 桩，改调服务自身同名方法；
            # 若仍旧走 self.orch._parse_genres 会 AttributeError 被下面 except 吞掉，
            # 多体裁维度收集静默退化为 {}。
            genres = self._parse_genres(genre) if genre else []
            if len(genres) > 1:
                from ..plugin_router import PluginRouter
                merged = PluginRouter(self.orch.genre_plugin_registry).route(genres)
                dims = dict(getattr(merged, "critic_dimensions", {}) or {})
                if dims:
                    return dims
        except Exception as e:
            _logger.error(f"Critic dimensions collection failed (non-fatal): {e}")
        return {}

    def _pipeline_dialogue_plan(self, scenes_dicts, character_names: list,
                                relationships: dict, chapter_id=None) -> str:
        """Plan dialogue beats between SceneDirector and WriterAgent."""
        if not scenes_dicts:
            return ""
        try:
            from ..writing.dialogue_planner import DialoguePlanner
            planner = DialoguePlanner()
            chars = [{"name": n} for n in (character_names or [])]
            rels = list(relationships.values()) if isinstance(relationships, dict) else relationships
            plans = planner.plan_with_goals(scenes_dicts, chars)
            prompt = planner.to_writer_prompt(plans)
            if prompt:
                self.orch._save_engine_artifact(
                    "dialogue_plan",
                    {"plans": [p.to_dict() for p in plans], "prompt": prompt},
                    chapter_id=int(chapter_id) if chapter_id else None,
                    summary=f"{len(plans)} dialogue plans",
                )
                _logger.info(f"DialoguePlanner: {len(plans)} plans")
            return prompt
        except Exception as e:
            _logger.error(f"DialoguePlanner failed (non-fatal): {e}")
            return ""

    def _pipeline_genre_hooks_pre(self, genre_plugin, chapter_id, context: Dict[str, Any],
                                   selected_characters: list) -> None:
        """Call genre plugin on_pre_chapter hook."""
        try:
            if genre_plugin:
                from ..genre_plugin import PluginContext
                ctx = PluginContext(
                    chapter_id=chapter_id,
                    work_id=context.get("work_id", ""),
                    genre=context.get("novel_genre", ""),
                    characters=selected_characters,
                )
                genre_plugin.on_pre_chapter(ctx)
        except Exception as e:
            _logger.error(f"GenrePlugin.on_pre_chapter failed (non-fatal): {e}")

    def _pipeline_genre_hooks_post(self, genre_plugin, chapter_id, context: Dict[str, Any],
                                    selected_characters: list, chapter_output) -> None:
        """Call genre plugin on_post_chapter hook."""
        try:
            if genre_plugin:
                from ..genre_plugin import PluginContext
                ctx = PluginContext(
                    chapter_id=chapter_id,
                    work_id=context.get("work_id", ""),
                    genre=context.get("novel_genre", ""),
                    characters=selected_characters,
                    chapter_text=chapter_output.content if chapter_output and chapter_output.content else "",
                )
                genre_plugin.on_post_chapter(ctx)
        except Exception as e:
            _logger.error(f"GenrePlugin.on_post_chapter failed (non-fatal): {e}")
