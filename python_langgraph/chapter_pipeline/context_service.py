"""Chapter writing-context assembly service（v7.8 P6：从 AgentOrchestrator 迁出）。

职责：把 legacy 对象（StoryState / PlotDecision / CharacterDecision /
WorldAgent）格式化为文本块，再交给 NarrativeContextEngine 组装写作上下文。

- 持有 orchestrator 引用；组件（context_builder / narrative_context_engine）
  经 self.orch.* 访问（P2 注册表解析）。
- 消费方：chapter_pipeline/writing_service.py 经
  ``orch._build_chapter_writing_context`` 委托桩调用。
"""

from typing import Any, Optional

from ..world.context_builder import WorldConstraints


class ContextService:
    """章节写作上下文组装服务。"""

    def __init__(self, orch: Any):
        self.orch = orch

    def build_chapter_writing_context(
        self, work_id: str, novel_title: str, novel_genre: str,
        story_state, plot_decision, character_decisions,
        world_agent=None, memory_context: str = "",
        recent_chapters: list = None, current_chapter_title: str = "",
        current_chapter_excerpt: str = "", user_request: str = "",
        chapter_outline: str = "", chapter_key_events: str = "",
        chapter_characters: str = "", behavior_constraints: str = "",
        timeline_context: str = "", budget: int = 8000,
        scenes: list = None, arc_progress: dict = None, arc_summary: str = "",
        # V6 Simplified: 8 key blocks
        story_graph_context: str = "", working_memory_context: str = "",
        chapter_goal_context: str = "", character_mind_context: str = "",
        world_sim_context: str = "",
        volume_bp_context: str = "", volume_context: str = "",
        # v5 Context OS: chapter type drives per-category budget allocation
        chapter_type: str = "default",
        # OPT-02: genre plugin constraint block (injected as P0)
        genre_context: str = "",
        # F1: Canon 既定事实段（权威度 既定事实 > 大纲 > 近文）
        canon_context: str = "",
        # F4: 出场角色静态硬卡段
        character_cards: str = "",
    ):
        """Build writing context via NarrativeContextEngine with legacy object formatting."""
        cb = self.orch.context_builder

        # Format legacy objects into strings
        character_states_text = cb._format_character_states(story_state, character_decisions)
        plot_context_text = cb._format_plot_context(plot_decision, story_state)

        world_constraints_obj = None
        if world_agent:
            world_constraints_obj = WorldConstraints(
                power_limitations=[],
                taboos=world_agent.taboos[:5] if hasattr(world_agent, 'taboos') else [],
                faction_rules=[], geography_notes=[],
            )
        world_constraints_text = cb._format_world_constraints(world_constraints_obj, story_state)
        recent_chapters_text = cb._format_recent_chapters(recent_chapters or [])
        style_guide = cb._get_style_guide(novel_genre, story_state)

        tension_target = 50
        if plot_decision and hasattr(plot_decision, 'tension_target'):
            tension_target = plot_decision.tension_target
        elif story_state and hasattr(story_state, 'tension'):
            tension_target = story_state.tension

        return self.orch.narrative_context_engine.build_for_chapter_writing(
            work_id=work_id,
            user_request=user_request,
            budget=budget,
            behavior_constraints=behavior_constraints,
            timeline_context=timeline_context,
            novel_title=novel_title,
            novel_genre=novel_genre,
            tension_target=tension_target,
            current_chapter_title=current_chapter_title,
            current_chapter_excerpt=current_chapter_excerpt,
            chapter_outline=chapter_outline,
            chapter_key_events=chapter_key_events,
            chapter_characters=chapter_characters,
            character_states=character_states_text,
            recent_chapters=recent_chapters_text,
            memory_context=memory_context,
            style_guide=style_guide,
            plot_context=plot_context_text,
            world_constraints=world_constraints_text,
            scenes=scenes,
            arc_progress=arc_progress,
            arc_summary=arc_summary,
            # v5 Context OS bugfix: previously these 8 V6 blocks were hardcoded
            # to "" here, silently discarding the values the pipeline computed.
            # Now they flow through to the engine (which consumes them at
            # narrative_context_engine.py build_for_chapter_writing).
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
