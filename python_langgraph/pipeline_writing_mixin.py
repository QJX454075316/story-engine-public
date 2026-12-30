"""Writing-domain pipeline delegation mixin for AgentOrchestrator.

v7.8 P5a: the implementation (~630 lines) moved verbatim to
``chapter_pipeline/writing_service.WritingPipelineService``. This mixin keeps
same-name delegates because:

- chapter_pipeline stages consume these via ``self.orch._pipeline_*``;
- tests call ``PipelineWritingMixin._select_recent_chapters(ctx)`` /
  ``PipelineWritingMixin._previous_chapter_handoff(ctx, ...)`` directly on the
  class (unbound) — the staticmethod/classmethod shapes must stay;
- v7.9 P3: 3 个仅服务内部回调的桩（_pipeline_persist_scenes / _in_worker / _parse_genres）
  已删并改为 self.<name>；其余 15 个保留（含 v7.9 合并后新增的 _pipeline_critic_dimensions）——
  chapter_pipeline 测试的 fake orchestrator 直接实现同名方法，或测试在类上未绑定调用。

移除某个委托前，先把调用点迁到 ``orch._writing_service.<name>``。
"""

from typing import Any, Optional


class PipelineWritingMixin:
    """writing domain _pipeline_* delegates（实现见 chapter_pipeline/writing_service.py）。"""

    @property
    def _writing_service(self):
        if getattr(self, "_writing_service_inst", None) is None:
            from .chapter_pipeline.writing_service import WritingPipelineService
            self._writing_service_inst = WritingPipelineService(self)
        return self._writing_service_inst

    def _pipeline_plan_scenes(self, chapter_id, chapter_outline: str, timeline_hint: str,
                              states: dict, relationships: dict,
                              character_arc_context: str = "",
                              min_scenes: int = 2,
                              max_scenes: int = 5) -> Optional[list]:
        return self._writing_service._pipeline_plan_scenes(
            chapter_id, chapter_outline, timeline_hint, states, relationships,
            character_arc_context=character_arc_context,
            min_scenes=min_scenes, max_scenes=max_scenes,
        )

    async def _pipeline_plan_scenes_async(self, chapter_id, chapter_outline: str,
                                          timeline_hint: str, states: dict,
                                          relationships: dict,
                                          character_arc_context: str = "",
                                          min_scenes: int = 2,
                                          max_scenes: int = 5) -> Optional[list]:
        return await self._writing_service._pipeline_plan_scenes_async(
            chapter_id, chapter_outline, timeline_hint, states, relationships,
            character_arc_context=character_arc_context,
            min_scenes=min_scenes, max_scenes=max_scenes,
        )

    def _pipeline_direct_scenes(self, chapter_scenes, chapter_outline: str, timeline_hint: str) -> str:
        return self._writing_service._pipeline_direct_scenes(chapter_scenes, chapter_outline, timeline_hint)

    async def _pipeline_direct_scenes_async(self, chapter_scenes, chapter_outline: str,
                                            timeline_hint: str) -> str:
        return await self._writing_service._pipeline_direct_scenes_async(
            chapter_scenes, chapter_outline, timeline_hint)

    def _pipeline_compress_context(self, chapter_id, context) -> None:
        return self._writing_service._pipeline_compress_context(chapter_id, context)

    @staticmethod
    def _select_recent_chapters(context: dict) -> list:
        from .chapter_pipeline.writing_service import WritingPipelineService
        return WritingPipelineService._select_recent_chapters(context)

    @classmethod
    def _previous_chapter_handoff(cls, context: dict, target=None) -> str:
        from .chapter_pipeline.writing_service import WritingPipelineService
        return WritingPipelineService._previous_chapter_handoff(context, target)

    def _pipeline_assemble_writing_context(self, context: dict, state, plot_decision, character_decisions,
                                           memory_context, chapter_outline: str, timeline_hint: str,
                                           behavior_constraints: str, scenes_dicts, arc_progress, arc_summary: str,
                                           directed_scenes_prompt: str, character_decisions_text: str,
                                           suspense_reminder: str, role_section: str,
                                           story_graph_context: str = "", working_memory_context: str = "",
                                           chapter_goal_context: str = "", character_mind_context: str = "",
                                           world_sim_context: str = "",
                                           volume_bp_context: str = "", volume_context: str = "",
                                           director_ctx: str = "",
                                           quest_context: str = "",
                                           genre_context: str = "",
                                           canon_context: str = "",
                                           character_cards: str = "") -> tuple:
        return self._writing_service._pipeline_assemble_writing_context(
            context, state, plot_decision, character_decisions,
            memory_context, chapter_outline, timeline_hint,
            behavior_constraints, scenes_dicts, arc_progress, arc_summary,
            directed_scenes_prompt, character_decisions_text,
            suspense_reminder, role_section,
            story_graph_context=story_graph_context,
            working_memory_context=working_memory_context,
            chapter_goal_context=chapter_goal_context,
            character_mind_context=character_mind_context,
            world_sim_context=world_sim_context,
            volume_bp_context=volume_bp_context,
            volume_context=volume_context,
            director_ctx=director_ctx,
            quest_context=quest_context,
            genre_context=genre_context,
            canon_context=canon_context,
            character_cards=character_cards,
        )

    def _pipeline_simulate(self, chapter_scenes, character_names: list, states: dict, _user_request: str) -> tuple:
        return self._writing_service._pipeline_simulate(chapter_scenes, character_names, states, _user_request)

    def _pipeline_style_selection(self, context) -> Any:
        return self._writing_service._pipeline_style_selection(context)

    def _pipeline_select_style(self, context) -> Optional[Any]:
        return self._writing_service._pipeline_select_style(context)

    def _pipeline_word_band(self, context) -> tuple:
        return self._writing_service._pipeline_word_band(context)

    def _pipeline_genre_guidelines(self, context) -> tuple:
        return self._writing_service._pipeline_genre_guidelines(context)

    def _pipeline_critic_dimensions(self, context, genre_plugin=None) -> dict:
        return self._writing_service._pipeline_critic_dimensions(context, genre_plugin)

    def _pipeline_dialogue_plan(self, scenes_dicts, character_names: list,
                                relationships: dict, chapter_id=None) -> str:
        return self._writing_service._pipeline_dialogue_plan(
            scenes_dicts, character_names, relationships, chapter_id)

    def _pipeline_genre_hooks_pre(self, genre_plugin, chapter_id, context,
                                  selected_characters: list) -> None:
        return self._writing_service._pipeline_genre_hooks_pre(
            genre_plugin, chapter_id, context, selected_characters)

    def _pipeline_genre_hooks_post(self, genre_plugin, chapter_id, context,
                                   selected_characters: list, chapter_output) -> None:
        return self._writing_service._pipeline_genre_hooks_post(
            genre_plugin, chapter_id, context, selected_characters, chapter_output)
