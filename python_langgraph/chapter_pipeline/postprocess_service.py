"""postprocess pipeline methods for AgentOrchestrator.

Split from pipeline_mixin.py (OPT-03) by domain. Method names and signatures
are unchanged; the aggregator PipelineMethodsMixin combines all domain mixins.
"""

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


class PostprocessPipelineService:
    """postprocess domain pipeline methods（v7.8 P5b：原 PipelinePostprocessMixin 实现）。"""

    def __init__(self, orch: Any):
        self.orch = orch

    def _pipeline_extract_events(self, chapter_output, chapter_id, character_names: list,
                                  states: dict, relationships: dict) -> tuple:
        """Extract character events and update states after writing."""
        events = []
        update_result = None
        if not character_names or not self.orch._event_extractor:
            return events, update_result
        try:
            events = self.orch._event_extractor.extract_chapter_events(
                chapter_output.content, character_names,
                int(chapter_id) if chapter_id else 0, self.orch.model_config
            )
            if events:
                _logger.info(f"Extracted {len(events)} character events from chapter")
                update_result = self.orch._state_updater_factory.updater.apply_chapter_events(
                    self.orch.work_id, int(chapter_id) if chapter_id else 0,
                    events, states, relationships
                )
                _logger.info(f"State update: {update_result.summary}")
        except Exception as e:
            _logger.error(f"Character-driven post failed (non-fatal): {e}")
        return events, update_result

    async def _pipeline_extract_events_async(self, chapter_output, chapter_id, character_names: list,
                                             states: dict, relationships: dict) -> tuple:
        """Async variant of character event extraction and state update."""
        events = []
        update_result = None
        if not character_names or not self.orch._event_extractor:
            return events, update_result
        try:
            events = await self.orch._event_extractor.extract_chapter_events_async(
                chapter_output.content, character_names,
                int(chapter_id) if chapter_id else 0, self.orch.model_config
            )
            if events:
                _logger.info(f"Extracted {len(events)} character events from chapter")
                update_result = self.orch._state_updater_factory.updater.apply_chapter_events(
                    self.orch.work_id, int(chapter_id) if chapter_id else 0,
                    events, states, relationships
                )
                _logger.info(f"State update: {update_result.summary}")
        except Exception as e:
            _logger.error(f"Character-driven post failed (non-fatal): {e}")
        return events, update_result

    def _pipeline_update_facts(self, chapter_output, chapter_id, character_names: list) -> None:
        """Extract facts and update FactMemory + FactGraph."""
        if not character_names or not chapter_output.content:
            return
        try:
            from ..memory.fact_memory import FactMemory
            fact_memory = FactMemory(db=self.orch._get_world_db(), llm_fn=self.orch._simple_llm)
            facts = fact_memory.extract_facts(
                chapter_output.content, int(chapter_id) if chapter_id else 0, character_names
            )
            if facts:
                _logger.info(f"Extracted {len(facts)} facts from chapter")
                try:
                    from ..memory.fact_graph import FactGraph
                    fg = FactGraph(db=self.orch._get_world_db())
                    fg.load_from_db(self.orch.work_id)
                    fg.load_from_facts(facts)
                    fg.save_to_db(self.orch.work_id)
                    _logger.info(f"FactGraph: {fg.get_node_count()} nodes, {fg.get_edge_count()} edges")
                except Exception:
                    pass
        except Exception as e:
            _logger.error(f"Fact extraction failed (non-fatal): {e}")

    async def _pipeline_update_facts_async(self, chapter_output, chapter_id, character_names: list) -> None:
        """Async variant of fact extraction and graph update."""
        if not character_names or not chapter_output.content:
            return
        try:
            from ..memory.fact_memory import FactMemory
            fact_memory = FactMemory(
                db=self.orch._get_world_db(),
                llm_fn=self.orch._simple_llm,
                async_llm_fn=getattr(self.orch, "_simple_async_llm", None),
            )
            facts = await fact_memory.extract_facts_async(
                chapter_output.content, int(chapter_id) if chapter_id else 0, character_names
            )
            if facts:
                _logger.info(f"Extracted {len(facts)} facts from chapter")
                try:
                    from ..memory.fact_graph import FactGraph
                    fg = FactGraph(db=self.orch._get_world_db())
                    fg.load_from_db(self.orch.work_id)
                    fg.load_from_facts(facts)
                    fg.save_to_db(self.orch.work_id)
                    _logger.info(f"FactGraph: {fg.get_node_count()} nodes, {fg.get_edge_count()} edges")
                except Exception:
                    pass
        except Exception as e:
            _logger.error(f"Fact extraction failed (non-fatal): {e}")

    def _pipeline_critic_eval(self, chapter_output, chapter_id, scenes_dicts, behavior_constraints: str,
                              genre_plugin=None) -> None:
        """Run critic evaluation on the generated chapter."""
        if not chapter_output.content:
            return
        try:
            from ..critic_agent import CriticAgent
            critic = CriticAgent(llm_fn=self.orch._simple_llm, db=self.orch._get_world_db())
            score = critic.evaluate(
                chapter_output.content,
                scenes=scenes_dicts,
                behavior_constraints=behavior_constraints,
                extra_dimensions=self._critic_dimensions(genre_plugin),
            )
            self.orch._get_world_db().save_critic_score(
                self.orch.work_id, int(chapter_id) if chapter_id else 0, score.to_dict()
            )
            _logger.info(f"Critic score: {score.overall_score}/100 (passed={score.is_passed})")
        except Exception as e:
            _logger.error(f"Critic evaluation failed (non-fatal): {e}")

    async def _pipeline_critic_eval_async(self, chapter_output, chapter_id, scenes_dicts, behavior_constraints: str,
                                          genre_plugin=None) -> None:
        """Async variant of critic evaluation."""
        if not chapter_output.content:
            return
        try:
            from ..critic_agent import CriticAgent
            critic = CriticAgent(
                llm_fn=self.orch._simple_llm,
                db=self.orch._get_world_db(),
                async_llm_fn=getattr(self.orch, "_simple_async_llm", None),
            )
            score = await critic.evaluate_async(
                chapter_output.content,
                scenes=scenes_dicts,
                behavior_constraints=behavior_constraints,
                extra_dimensions=self._critic_dimensions(genre_plugin),
            )
            self.orch._get_world_db().save_critic_score(
                self.orch.work_id, int(chapter_id) if chapter_id else 0, score.to_dict()
            )
            _logger.info(f"Critic score: {score.overall_score}/100 (passed={score.is_passed})")
        except Exception as e:
            _logger.error(f"Critic evaluation failed (non-fatal): {e}")

    def _critic_dimensions(self, genre_plugin) -> dict:
        """Genre critic dimensions for post-write evaluation (best-effort)."""
        try:
            if genre_plugin is not None and hasattr(genre_plugin, "get_critic_dimensions"):
                return dict(genre_plugin.get_critic_dimensions() or {})
        except Exception:
            pass
        return {}

    def _pipeline_narrative_check_post(self, chapter_output, chapter_id=None, chapter_goal_context: str = "",
                                       foreshadow_context: str = "") -> None:
        """Run zero-LLM narrative checks after generation."""
        if not chapter_output or not chapter_output.content:
            return
        try:
            from ..writing.narrative_check import NarrativeCheck
            goal = {}
            if chapter_goal_context:
                goal["required_events"] = [
                    line.strip("- ").strip()
                    for line in chapter_goal_context.splitlines()
                    if line.strip().startswith("-")
                ][:5]
            result = NarrativeCheck().check(
                chapter_output.content,
                chapter_goal=goal if goal else None,
                foreshadow_due=[],
            )
            self.orch._save_engine_artifact(
                "narrative_check",
                result,
                chapter_id=int(chapter_id) if chapter_id else None,
                summary=f"score={result.get('score', 0)} passed={result.get('passed', False)}",
            )
            if result.get("issues"):
                _logger.info(f"NarrativeCheck: {result.get('score', 0)}/100 {result.get('issues')}")
        except Exception as e:
            _logger.error(f"NarrativeCheck failed (non-fatal): {e}")

    def _pipeline_analytics_post(self, context: Dict[str, Any], chapter_output, chapter_id,
                                 character_names: list) -> None:
        """Update story analytics after a chapter is generated."""
        if not chapter_output or not chapter_output.content:
            return
        try:
            from ..analytics import AnalyticsEngine
            chapters = []
            for i, ch in enumerate(context.get("chapters", []) or [], start=1):
                if isinstance(ch, dict):
                    chapters.append((int(ch.get("order") or i), ch.get("content", "")))
            chapters.append((int(chapter_id) if chapter_id else len(chapters) + 1, chapter_output.content))
            analytics = AnalyticsEngine().compute_story_analytics(self.orch.work_id, chapters, character_names)
            self.orch._save_engine_artifact(
                "analytics",
                analytics.__dict__,
                chapter_id=int(chapter_id) if chapter_id else None,
                summary=f"chapters={analytics.total_chapters} words={analytics.total_words}",
            )
            if analytics.warnings:
                _logger.info(f"Analytics warnings: {'; '.join(analytics.warnings[:3])}")
        except Exception as e:
            _logger.error(f"Analytics failed (non-fatal): {e}")
