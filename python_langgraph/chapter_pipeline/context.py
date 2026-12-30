"""Context assembly stage for chapter writing."""


def outline_allowed_names(work_path, chapter_id):
    """本章大纲 characters_involved（白名单来源）；缺失返回 None。"""
    try:
        from pathlib import Path
        from ..outline_model import OutlineDoc
        if not work_path:
            return None
        doc = OutlineDoc.load(Path(work_path) / "outline.json")
        ch = doc.find_chapter(int(chapter_id or 0))
        names = [str(n).strip() for n in (ch.characters_involved if ch else []) if str(n).strip()]
        return names or None
    except Exception:
        return None

from ..context_os import ContextAssembler
from .models import ChapterContextResult, ChapterPipelineContext


class ChapterContextPipeline:
    """Assemble OptimizedContext from preparation and planning outputs."""

    def __init__(self, orchestrator):
        self.orch = orchestrator

    async def run(self, ctx: ChapterPipelineContext) -> ChapterContextResult:
        prep = ctx.preparation
        plan = ctx.planning
        if prep is None or plan is None:
            raise ValueError("Preparation and planning results are required")

        # Ensure the assembler knows the TARGET chapter so recent-chapter
        # selection slices by order (regenerating ch2 must not see ch8-10).
        if prep.chapter_id and not ctx.raw_context.get("chapter_id"):
            ctx.raw_context["chapter_id"] = prep.chapter_id

        # F4: 出场角色静态硬卡（性别/外貌/能力边界），角色卡缺失时静默降级
        character_cards = ""
        try:
            from ..writing.character_lint import build_hard_cards
            # test12 根因：plan.character_names 来自整个角色库，白名单永远
            # 全员——硬卡白名单必须以大纲派定名单为准，角色库仅作兜底
            allowed = outline_allowed_names(
                ctx.raw_context.get("work_path"),
                ctx.raw_context.get("chapter_id"),
            )
            character_cards = build_hard_cards(
                ctx.raw_context.get("roles"),
                present_names=allowed or plan.character_names or None,
            )
        except Exception:
            character_cards = ""

        optimized_context, user_request = self.orch._pipeline_assemble_writing_context(
            ctx.raw_context,
            prep.story_state,
            prep.plot_decision,
            prep.character_decisions,
            prep.memory_context,
            prep.chapter_outline,
            prep.timeline_hint,
            plan.behavior_constraints,
            plan.scenes_dicts,
            plan.arc_progress,
            plan.arc_summary,
            plan.directed_scenes,
            plan.character_decisions,
            "",
            plan.role_section,
            story_graph_context=plan.story_graph,
            working_memory_context=prep.working_memory,
            chapter_goal_context=plan.chapter_goal,
            character_mind_context=plan.character_mind,
            world_sim_context=plan.world_snapshot,
            volume_bp_context=plan.volume_blueprint_context,
            volume_context=plan.volume_context,
            quest_context=plan.quest_context,
            genre_context=ctx.genre_context,
            canon_context=plan.canon_writer_context,
            character_cards=character_cards,
        )

        context_os_packet = self._build_context_os_packet(ctx, prep)
        self._attach_context_os(optimized_context, context_os_packet)
        result = ChapterContextResult(optimized_context=optimized_context, user_request=user_request)
        ctx.raw_context["context_os_packet"] = context_os_packet.to_dict()
        ctx.context_result = result
        self.orch._save_engine_artifact(
            "optimized_context",
            self._context_artifact(result, prep, plan, context_os_packet),
            chapter_id=prep.chapter_id,
            summary="assembled writing context",
        )
        return result

    def _build_context_os_packet(self, ctx: ChapterPipelineContext, prep):
        context = dict(ctx.raw_context or {})
        context.setdefault("chapter_id", prep.chapter_id)
        context.setdefault("next_chapter_id", prep.chapter_id)
        return ContextAssembler().build(
            stage="chapter_writing",
            user_message=ctx.user_message,
            context=context,
            model_config=ctx.model_config or {},
        )

    def _attach_context_os(self, optimized_context, context_os_packet) -> None:
        system, user, metadata = context_os_packet.to_prompt_parts()
        try:
            optimized_context.context_os_system = system
            optimized_context.context_os_prompt = user
            optimized_context.context_os_metadata = metadata
        except Exception:
            pass

    def _context_artifact(self, result: ChapterContextResult, prep, plan, context_os_packet) -> dict:
        data = (
            result.optimized_context.to_dict()
            if hasattr(result.optimized_context, "to_dict")
            else result.to_artifact()
        )
        legacy_character_states = getattr(result.optimized_context, "character_states", "")
        data["layers"] = {
            "P0": {
                "story_graph": bool(plan.story_graph),
                "working_memory": bool(prep.working_memory),
                "chapter_goal": bool(plan.chapter_goal),
                "character_mind": bool(plan.character_mind),
                "world_snapshot": bool(plan.world_snapshot),
                "canon_context": bool(plan.canon_context),
                "canon_plan": bool(getattr(plan, "canon_plan", None)),
            },
            "P1": {
                "volume_blueprint": bool(plan.volume_blueprint_context),
                "volume_context": bool(plan.volume_context),
                "scene_plan": bool(plan.scenes_dicts),
                "directed_scenes": bool(plan.directed_scenes),
                "dialogue_plan": bool(plan.dialogue_plan),
                "arc_progress": bool(plan.arc_progress or plan.arc_summary),
            },
            "Legacy": {
                "roles": bool(legacy_character_states),
                "worldview": bool(getattr(result.optimized_context, "world_constraints", "")),
                "outline": bool(prep.chapter_outline),
                "timeline": bool(prep.timeline_hint),
                "memory_context": bool(prep.memory_context),
            },
        }
        data["context_os"] = {
            "stage": context_os_packet.stage,
            "estimated_tokens": context_os_packet.estimated_tokens,
            "token_budget": context_os_packet.token_budget,
            "cache_hint": context_os_packet.cache_hint(),
            "layer_names": [layer.name for layer in context_os_packet.layers],
            "excluded_layers": list(context_os_packet.excluded_layers),
            "truncated_layers": list(context_os_packet.truncated_layers),
        }
        data["legacy_character_state_chars"] = len(legacy_character_states or "")
        return data
