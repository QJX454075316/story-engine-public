"""world pipeline methods for AgentOrchestrator.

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


class WorldPipelineService:
    """world domain pipeline methods（v7.8 P5b：原 PipelineWorldMixin 实现）。"""

    def __init__(self, orch: Any):
        self.orch = orch

    def _pipeline_volume_context(self, chapter_id) -> str:
        try:
            from ..world.volume_planner import VolumePlanner
            return VolumePlanner().build_context(int(chapter_id) if chapter_id else 1)
        except Exception as e:
            _logger.warning(f"Volume: {e}"); return ""


    # V5.0: Unified StoryGraph + WorkingMemory

    def _pipeline_working_memory(self) -> str:
        """V5.0: WorkingMemory — 5-chapter sliding window, always injected.

        The window is rebuilt from the work's persisted chapters each turn;
        a bare ``WorkingMemory()`` starts empty and would inject nothing
        (test9: working_memory_chars=53 across a 10-chapter work).
        """
        try:
            from ..memory.working_memory import WorkingMemory
            wm = WorkingMemory()
            for ch in self._pipeline_recent_chapters(limit=5):
                wm.add_chapter(
                    ch.get("order") or 0,
                    summary=str(ch.get("summary") or "")[:200],
                    characters=None,
                )
            return wm.build_context()
        except Exception as e:
            _logger.warning(f"WorkingMemory: {e}"); return ""

    def _pipeline_recent_chapters(self, limit: int = 5) -> list:
        """Load the most recent chapters (order asc) from the work folder."""
        import json as _json
        from pathlib import Path as _Path

        work_path = getattr(self.orch, "work_path", "") or getattr(self.orch, "project_path", "")
        if not work_path:
            return []
        chapters_dir = _Path(work_path).expanduser() / "chapters"
        if not chapters_dir.is_dir():
            return []
        rows = []
        for path in chapters_dir.glob("*.json"):
            try:
                data = _json.loads(path.read_text(encoding="utf-8"))
            except Exception:
                continue
            if isinstance(data, dict) and (data.get("summary") or data.get("content")):
                rows.append({
                    "order": int(data.get("order") or 0),
                    "title": str(data.get("title") or ""),
                    "summary": str(data.get("summary") or "")[:300],
                })
        rows.sort(key=lambda r: r["order"])
        return rows[-max(int(limit), 1):]

    def _pipeline_memory_router_context(self, query: str, chapter_id, working_memory_context: str = "") -> str:
        """Use MemoryRouter as a lightweight L0-L5 routing hint for chapter context."""
        try:
            from ..memory.memory_router import MemoryRouter
            router = MemoryRouter()
            chapter = int(chapter_id) if chapter_id else 0
            routed = router.build_context(query=query, chapter=chapter)
            budget = router.route(query=query, chapter=chapter)
            self.orch._save_engine_artifact(
                "memory_router",
                {"query": query, "chapter": chapter, "budget": budget, "context": routed},
                chapter_id=chapter,
                summary="L0-L5 memory routing budget",
            )
            parts = []
            if working_memory_context:
                parts.append(working_memory_context)
            if routed:
                parts.append(routed)
            parts.append("【记忆路由预算】" + ", ".join(f"{k}:{v}" for k, v in budget.items()))
            return "\n".join(parts)
        except Exception as e:
            _logger.error(f"MemoryRouter failed (non-fatal): {e}")
            return working_memory_context

    def _pipeline_volume_blueprint(self, chapter_id) -> str:
        try:
            from ..world.volume_os import VolumeBlueprint
            return VolumeBlueprint().build_context(int(chapter_id) if chapter_id else 1)
        except Exception: return ""

    def _pipeline_world_sim_context(self, chapter_id) -> str:
        try:
            from ..world_os.world_simulator import WorldSimulator
            work_path = getattr(self.orch, "work_path", "") or getattr(self.orch, "project_path", "")
            simulator = WorldSimulator.load(work_path) if work_path else WorldSimulator()
            snapshot = simulator.build_context()
            if snapshot:
                return snapshot
            return simulator.simulate(int(chapter_id) if chapter_id else 1).get("snapshot", "")
        except Exception: return ""
