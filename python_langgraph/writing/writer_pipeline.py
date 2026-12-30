"""
WriterPipelineExecutor — v6.5: Enforces ordered Writer Pipeline execution

Pipeline: ScenePlanner → SceneDirector → CharacterBrain → NarrativeSimulator → StyleEngine → WriterAgent
"""

from dataclasses import dataclass, field
from typing import Dict, List, Optional, Any
import time


@dataclass
class PipelineContext:
    work_id: str = ""
    chapter_id: int = 0
    user_input: str = ""
    genre_profile: Optional[Any] = None
    characters: List[Dict] = field(default_factory=list)
    previous_chapters: List[Dict] = field(default_factory=list)
    outline_context: str = ""
    scene_plan: Optional[Any] = None
    scene_direction: Optional[Any] = None
    character_decisions: List[Dict] = field(default_factory=list)
    simulation_result: Optional[Any] = None
    style_profile: Optional[Any] = None
    chapter_text: str = ""
    pipeline_duration_ms: int = 0
    stage_durations: Dict[str, int] = field(default_factory=dict)
    errors: List[str] = field(default_factory=list)


class WriterPipelineExecutor:
    """v6.5: Enforces ScenePlanner→SceneDirector→CharacterBrain→NarrativeSimulator→StyleEngine→WriterAgent"""

    def __init__(self, orchestrator=None):
        self._orch = orchestrator

    async def execute(self, ctx: PipelineContext, model_config=None, llm_fn=None) -> PipelineContext:
        t0 = time.time()
        ctx = await self._stage_scene_plan(ctx, llm_fn)
        ctx = await self._stage_direct(ctx, llm_fn)
        ctx = await self._stage_character_decisions(ctx, llm_fn)
        ctx = await self._stage_simulate(ctx, llm_fn)
        ctx = await self._stage_style(ctx)
        ctx = await self._stage_write(ctx, model_config)
        ctx.pipeline_duration_ms = int((time.time() - t0) * 1000)
        return ctx

    async def _stage_scene_plan(self, ctx, llm_fn=None):
        t0 = time.time()
        try:
            from .scene_planner import ScenePlanner
            planner = ScenePlanner()
            if llm_fn:
                ctx.scene_plan = await planner.plan_scenes_with_llm(
                    ctx.outline_context or ctx.user_input, llm_fn=llm_fn)
        except Exception as e:
            ctx.errors.append(f"ScenePlanner: {e}")
        ctx.stage_durations["scene_plan"] = int((time.time() - t0) * 1000)
        return ctx

    async def _stage_direct(self, ctx, llm_fn=None):
        t0 = time.time()
        try:
            from .scene_director import SceneDirector
            director = SceneDirector()
            scene_ctx = ctx.scene_plan.to_prompt_text() if hasattr(ctx.scene_plan, 'to_prompt_text') else str(ctx.scene_plan or "")
            if llm_fn:
                ctx.scene_direction = await director.direct_with_llm(scene_ctx, llm_fn=llm_fn)
        except Exception as e:
            ctx.errors.append(f"SceneDirector: {e}")
        ctx.stage_durations["scene_direct"] = int((time.time() - t0) * 1000)
        return ctx

    async def _stage_character_decisions(self, ctx, llm_fn=None):
        t0 = time.time()
        if not ctx.characters:
            ctx.stage_durations["character_decisions"] = 0
            return ctx
        try:
            if self._orch and hasattr(self._orch, 'character_brain'):
                brain = self._orch.character_brain
                for char in ctx.characters[:3]:
                    try:
                        decision = brain.decide_action(char, {}, ctx.work_id) if hasattr(brain, 'decide_action') else None
                        if decision:
                            ctx.character_decisions.append(decision)
                    except Exception:
                        pass
        except Exception as e:
            ctx.errors.append(f"CharacterBrain: {e}")
        ctx.stage_durations["character_decisions"] = int((time.time() - t0) * 1000)
        return ctx

    async def _stage_simulate(self, ctx, llm_fn=None):
        t0 = time.time()
        try:
            from .narrative_simulator import NarrativeSimulator
            sim = NarrativeSimulator()
            scene_text = ctx.scene_direction.to_prompt_text() if hasattr(ctx.scene_direction, 'to_prompt_text') else str(ctx.scene_direction or ctx.user_input)
            if llm_fn:
                ctx.simulation_result = await sim.simulate_with_llm(scene_text, characters=ctx.characters, llm_fn=llm_fn)
        except Exception as e:
            ctx.errors.append(f"NarrativeSimulator: {e}")
        ctx.stage_durations["simulate"] = int((time.time() - t0) * 1000)
        return ctx

    async def _stage_style(self, ctx):
        t0 = time.time()
        try:
            from .style_engine import StyleEngine
            engine = StyleEngine()
            if ctx.genre_profile and hasattr(ctx.genre_profile, 'primary_genre'):
                ctx.style_profile = engine.get_profile_for_genre(ctx.genre_profile.primary_genre)
            else:
                ctx.style_profile = engine.get_preset("web_novel_fast")
        except Exception as e:
            ctx.errors.append(f"StyleEngine: {e}")
        ctx.stage_durations["style"] = int((time.time() - t0) * 1000)
        return ctx

    async def _stage_write(self, ctx, model_config=None):
        t0 = time.time()
        try:
            from .writer_agent import WriterAgent
            from ..core.llm import get_llm_fn
            writer = WriterAgent()
            prompt_parts = [ctx.user_input]
            if ctx.scene_direction and hasattr(ctx.scene_direction, 'to_chapter_prompt'):
                prompt_parts.append(ctx.scene_direction.to_chapter_prompt())
            if ctx.character_decisions:
                dec_text = "\n".join(f"{d.get('action', '')}: {d.get('dialogue', '')}" for d in ctx.character_decisions)
                prompt_parts.append(f"角色决策:\n{dec_text}")
            if ctx.simulation_result and hasattr(ctx.simulation_result, 'to_chapter_prompt'):
                prompt_parts.append(ctx.simulation_result.to_chapter_prompt())
            if ctx.style_profile and hasattr(ctx.style_profile, 'to_prompt'):
                prompt_parts.append(ctx.style_profile.to_prompt())
            if ctx.genre_profile and hasattr(ctx.genre_profile, 'to_prompt_text'):
                prompt_parts.append(ctx.genre_profile.to_prompt_text())
            combined = "\n\n".join(prompt_parts).strip()
            llm_fn = get_llm_fn(model_config) if model_config else None
            result = await writer.write(combined, llm_fn=llm_fn)
            ctx.chapter_text = result.get("content", result.get("text", str(result))) if isinstance(result, dict) else str(result)
        except Exception as e:
            ctx.errors.append(f"WriterAgent: {e}")
        ctx.stage_durations["write"] = int((time.time() - t0) * 1000)
        return ctx

    def build_context(self, work_id="", chapter_id=0, user_input="", genre_profile=None,
                      characters=None, previous_chapters=None, outline_context="") -> PipelineContext:
        return PipelineContext(work_id=work_id, chapter_id=chapter_id, user_input=user_input,
                              genre_profile=genre_profile, characters=characters or [],
                              previous_chapters=previous_chapters or [], outline_context=outline_context)



