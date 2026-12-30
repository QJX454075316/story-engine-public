"""plot pipeline methods for AgentOrchestrator.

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


class PlotPipelineService:
    """plot domain pipeline methods（v7.8 P5b：原 PipelinePlotMixin 实现）。"""

    def __init__(self, orch: Any):
        self.orch = orch

    def _pipeline_drama_guidance(self, chapter_scenes) -> str:
        """Generate per-scene drama writing guidance from DramaPlanner.

        Bridges the gap: ScenePlanner's LLM picks a drama_type per scene
        (reveal/reversal/escalation/delay/misdirection), but until now no
        code converted that type into actionable writing tips for WriterAgent.
        DramaPlanner's DRAMA_WRITING_TIPS (4 expert tips per type) fills
        this gap.  Returns empty string when scenes have no drama_type or
        on any error — pure additive, never breaks existing flow.
        """
        if not chapter_scenes:
            return ""
        try:
            from ..drama_planner import DramaPlanner
            planner = DramaPlanner()
            parts = []
            for i, s in enumerate(chapter_scenes):
                dt = getattr(s, 'drama_type', '') or ''
                if dt:
                    guidance = planner.get_scene_guidance(
                        dt,
                        scene_objective=getattr(s, 'objective', '') or '',
                        scene_conflict=getattr(s, 'conflict', '') or '',
                    )
                    parts.append(f"场景{i+1}:\n{guidance}")
            result = "\n\n".join(parts) if parts else ""
            if result:
                _logger.info(f"DramaPlanner: guidance for {len(parts)}/{len(chapter_scenes)} scenes")
            return result
        except Exception as e:
            _logger.error(f"DramaPlanner failed (non-fatal): {e}")
            return ""

    def _pipeline_get_arc_progress(self) -> tuple:
        """Get arc progress and summary from ArcManager."""
        arc_progress = None
        arc_summary = ""
        try:
            from ..arc_manager import ArcManager
            arc_mgr = ArcManager(db=self.orch._get_world_db())
            arc_progress = arc_mgr.get_story_progress(self.orch.work_id)
            arc_summary = arc_mgr.get_arc_state_summary(self.orch.work_id)
            if arc_progress:
                _logger.info(f"Arc progress: {arc_progress}")
            if arc_summary:
                _logger.info(f"Arc state summary: {arc_summary[:200]}")
        except Exception as e:
            _logger.error(f"Arc progress fetch failed (non-fatal): {e}")
        return arc_progress, arc_summary

    def _pipeline_suspense_check(self, chapter_id, context: Dict[str, Any] = None) -> str:
        """Check due/overdue suspense before writing."""
        suspense_reminder = ""
        try:
            from ..world.suspense_engine import SuspenseEngine
            work_path = (context or {}).get("work_path") or (context or {}).get("project_path") or ""
            se = SuspenseEngine(db=self.orch._get_world_db(), work_path=work_path)
            se.load_from_db(self.orch.work_id)
            current_ch = int(chapter_id) if chapter_id else 1
            suspense_reminder = se.build_suspense_reminder(current_ch)
            if suspense_reminder:
                _logger.info(f"Suspense reminder: {len(se.get_due_suspense(current_ch))} due, {len(se.get_overdue_suspense(current_ch))} overdue")
        except Exception as e:
            _logger.error(f"SuspenseEngine check failed (non-fatal): {e}")
        return suspense_reminder

    # V3.2 pipeline steps

    def _pipeline_plot_arc_check(self) -> str:
        try:
            from ..world.plot_arc_engine import PlotArcEngine
            return PlotArcEngine().build_all_context()
        except Exception as e:
            _logger.warning(f"PlotArcEngine: {e}"); return ""

    def _pipeline_conflict_context(self) -> str:
        try:
            from ..conflict_engine import ConflictManager
            return ConflictManager(db=self.orch._get_world_db(), goal_manager=None).build_context(self.orch.work_id)
        except Exception as e:
            _logger.warning(f"ConflictManager: {e}"); return ""

    def _pipeline_foreshadow_check(self, chapter_id, context: Dict[str, Any] = None) -> str:
        try:
            ch = self.orch._canon_service._pipeline_chapter_number(chapter_id)
            from ..world.foreshadow_engine import ForeshadowEngine
            work_path = (context or {}).get("work_path") or (context or {}).get("project_path") or ""
            return ForeshadowEngine(work_path=work_path).build_context(ch)
        except Exception as e:
            _logger.warning(f"ForeshadowEngine: {e}"); return ""

    # V4.0 pipeline steps

    def _pipeline_chapter_goal(self, chapter_id, plot_arc_stage=None) -> str:
        try:
            from ..world.chapter_goal_engine import ChapterGoalEngine
            eng = ChapterGoalEngine()
            ch = int(chapter_id) if chapter_id else 1
            eng.derive_from_context(ch, plot_stage=plot_arc_stage or {})
            return eng.build_context(ch)
        except Exception as e:
            _logger.warning(f"ChapterGoal: {e}"); return ""

    def _pipeline_pacing_check(self, chapter_id, plot_completion: float = 0.0) -> str:
        try:
            from ..world.pacing_engine import PacingEngine
            ch = int(chapter_id) if chapter_id else 1
            r = PacingEngine().analyze(ch, plot_completion)
            return PacingEngine().build_context(r)
        except Exception as e:
            _logger.warning(f"Pacing: {e}"); return ""

    def _pipeline_tension_check(self, chapter_id) -> str:
        try:
            from ..world.narrative_tension_engine import NarrativeTensionEngine
            eng = NarrativeTensionEngine()
            return eng.build_context()
        except Exception as e:
            _logger.warning(f"Tension: {e}"); return ""

    def _pipeline_story_graph(self) -> str:
        """V6.5: StoryGraph runs PlotArc+Conflict+Foreshadow+Suspense internally."""
        try:
            self.orch._pipeline_plot_arc_check()
            self.orch._pipeline_conflict_context()
            self.orch._pipeline_foreshadow_check(0)
            self.orch._pipeline_suspense_check(0)
            from ..world.story_graph import StoryGraphEngine
            return StoryGraphEngine().build_context()
        except Exception as e:
            _logger.warning(f"StoryGraph: {e}"); return ""

    def _pipeline_update_arcs(self, chapter_id, events: list, update_result) -> None:
        """Update arc progress after chapter write."""
        try:
            from ..arc_manager import ArcManager
            arc_mgr = ArcManager(db=self.orch._get_world_db())
            event_dicts_for_arc = []
            if events:
                for e in events:
                    if hasattr(e, 'to_dict'):
                        event_dicts_for_arc.append(e.to_dict())
                    elif isinstance(e, dict):
                        event_dicts_for_arc.append(e)
            arc_updates = arc_mgr.update_arc_progress(
                self.orch.work_id, int(chapter_id) if chapter_id else 0,
                state_diffs=update_result.state_diffs if update_result else None,
                events=event_dicts_for_arc,
            )
            if arc_updates:
                _logger.info(f"Arc progress updated: {len(arc_updates)} arcs")
        except Exception as e:
            _logger.error(f"Arc progress update failed (non-fatal): {e}")
