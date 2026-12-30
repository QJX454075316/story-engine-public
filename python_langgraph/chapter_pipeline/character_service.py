"""character pipeline methods for AgentOrchestrator.

Split from pipeline_mixin.py (OPT-03) by domain. Method names and signatures
are unchanged; the aggregator PipelineMethodsMixin combines all domain mixins.
"""

import asyncio
import json
import re
from dataclasses import asdict, is_dataclass
from typing import Dict, List, Optional, Any
from ..character.character_profile import CharacterProfile
from ..core.chapter_number import parse_chapter_number, parse_explicit_chapter_number
from ..core.logger import get_logger as _get_logger
from ..outline_guard import ensure_chapter_plan
from ..world.context_builder import CharacterDecision
from ..world.plot_engine import PlotDecision

_logger = _get_logger("orchestrator.pipeline")



def _safe_chapter_no(value) -> int:
    """Coerce a context chapter id to a positive int, else 0."""
    try:
        no = int(value)
        return no if no > 0 else 0
    except (TypeError, ValueError):
        return 0

class CharacterPipelineService:
    """character domain pipeline methods（v7.8 P5b：原 PipelineCharacterMixin 实现）。"""

    def __init__(self, orch: Any):
        self.orch = orch

    def _pipeline_extract_previous_results(self, previous_results: Dict[str, Any]) -> tuple:
        """Extract plot_decision and character_decisions from previous task results."""
        plot_decision = None
        character_decisions = []
        try:
            for result in previous_results.values():
                if not isinstance(result, dict):
                    continue
                output = result.get("output", {})
                if output.get("plot_id"):
                    plot_decision = PlotDecision(**output)
                if output.get("decisions"):
                    character_decisions = [CharacterDecision(**d) for d in output["decisions"]]
        except Exception as e:
            _logger.warning(f"extract_previous_results failed (non-fatal): {e}")
        return plot_decision, character_decisions

    def _pipeline_extract_chapter_info(self, context: Dict[str, Any], user_input: str) -> tuple:
        """Extract chapter metadata: id, outline, timeline hint."""
        context = context or {}
        explicit_chapter_id = parse_explicit_chapter_number(user_input)
        chapter_id = (
            explicit_chapter_id
            or context.get("chapter_id")
            or context.get("chapter_index")
            or context.get("next_chapter_id")
            or (int(context.get("_outline_item_index")) + 1 if str(context.get("_outline_item_index", "")).lstrip("-").isdigit() and int(context.get("_outline_item_index")) >= 0 else 0)
            or parse_chapter_number(context.get("chapter_title"))
            or 0
        )
        chapter_outline = context.get("chapter_outline", "")
        chapter_timeline_events = context.get("chapter_timeline_events", [])
        entries = list(chapter_timeline_events or [])
        if not entries:
            # F5: 无绑定 events 时回退到 plot_timeline（章级时间唯一真相源）
            work_path = context.get("work_path") or context.get("project_path") or ""
            if work_path and chapter_id:
                try:
                    from ..world.timeline_truth import load_chapter_plot_entries
                    entries = load_chapter_plot_entries(work_path, chapter_id)
                except Exception:
                    entries = []
        timeline_hint = ""
        if entries:
            tl_lines = []
            times = [str(ev.get("time") or "").strip() for ev in entries]
            times = [t for t in times if t]
            if times:
                tl_lines.append(f"本章时间：{times[0]}")
            tl_lines.append("时间线事件：")
            for ev in entries:
                # plot_timeline 条目用 event 字段；legacy events 用 title/description
                desc = str(ev.get("title") or ev.get("event") or "").strip()
                detail = str(ev.get("description") or "").strip()
                line = f"- [{ev.get('time', '?')}] {desc}"
                if detail:
                    line += f"：{detail}"
                tl_lines.append(line)
            # test12 根因：这里原本写死"日期/倒数/季节节点"，诱导模型在
            # 潮汐纪年的世界里写出"第3日04:17"。时间锚措辞改为从时间线
            # 自身的 time 字段派生，锁死世界观既有的时间体系。
            if times:
                tl_lines.append(
                    f"正文应至少出现一次可感知的时间锚，且必须沿用时间线的时间体系"
                    f"（如「{times[0]}」的措辞）；禁止引入其它纪年、公历日期或钟点表述。"
                )
            else:
                tl_lines.append("正文应至少出现一次可感知的时间锚，措辞须与世界观既有时间体系一致。")
            timeline_hint = "\n".join(tl_lines)
        return chapter_id, chapter_outline, timeline_hint

    def _pipeline_prep_characters(self, context: Dict[str, Any], chapter_id) -> tuple:
        """Load character states, relationships, and behavior constraints."""
        character_names = self.orch._extract_character_names(context)
        states = {}
        relationships = {}
        behavior_constraints = ""
        selected_characters = []
        if character_names:
            try:
                self.orch._generation_service._init_character_driven_components()
                characters = self.orch._get_characters_from_context(context)
                if characters:
                    states, relationships, behavior_constraints = self.orch._state_updater_factory.prepare_for_chapter(
                        characters, int(chapter_id) if chapter_id else 0
                    )
                    selected_characters = [
                        {"name": c.get("name", ""), "id": c.get("id", "")}
                        for c in characters if isinstance(c, dict)
                    ]
                    if behavior_constraints:
                        _logger.info(f"Character-driven: loaded {len(states)} states, {len(relationships)} relationships")
            except Exception as e:
                _logger.error(f"Character-driven prep failed (non-fatal): {e}")
        return character_names, states, relationships, behavior_constraints, selected_characters

    def _pipeline_decide_characters(self, character_names: list, states: dict, chapter_outline: str) -> str:
        """Pre-decide character actions via DecisionModel."""
        character_decisions_text = ""
        if not character_names or not states:
            return character_decisions_text
        try:
            profiles = self.orch._pipeline_character_profiles(character_names, states)
            if profiles:
                decisions = self.orch.decision_model.decide_all(
                    profiles,
                    situation=f"章节目标: {chapter_outline}",
                    context={"other_characters": character_names},
                )
                character_decisions_text = self.orch.decision_model.to_prompt_block(decisions)
                _logger.info(f"DecisionModel: {len(decisions)} character decisions made")
        except Exception as e:
            _logger.error(f"DecisionModel failed (non-fatal): {e}")
        return character_decisions_text

    async def _pipeline_decide_characters_async(
        self,
        character_names: list,
        states: dict,
        chapter_outline: str,
    ) -> str:
        if not character_names or not states:
            return ""
        try:
            profiles = self.orch._pipeline_character_profiles(character_names, states)
            if not profiles:
                return ""
            adecide_all = getattr(self.orch.decision_model, "adecide_all", None)
            if callable(adecide_all):
                decisions = await adecide_all(
                    profiles,
                    situation=f"章节目标: {chapter_outline}",
                    context={"other_characters": character_names},
                )
            else:
                decisions = await asyncio.to_thread(
                    self.orch.decision_model.decide_all,
                    profiles,
                    f"章节目标: {chapter_outline}",
                    {"other_characters": character_names},
                )
            _logger.info(f"DecisionModel: {len(decisions)} async character decisions made")
            return self.orch.decision_model.to_prompt_block(decisions)
        except Exception as e:
            _logger.error(f"Async DecisionModel failed (non-fatal): {e}")
            return ""

    @staticmethod
    def _pipeline_character_profiles(character_names: list, states: dict) -> list:
        profiles = []
        for name in character_names[:5]:
            state = states.get(name)
            if state:
                profiles.append(CharacterProfile(
                    name=name,
                    values=getattr(state, 'values', []) or [],
                    fears=getattr(state, 'fears', []) or [],
                    desires=getattr(state, 'desires', []) or [],
                    weaknesses=getattr(state, 'weaknesses', []) or [],
                    habits=getattr(state, 'habits', []) or [],
                ))
        return profiles

    def _pipeline_character_long_arc_post(self, chapter_id, character_names: list,
                                          relationships: dict, events: list) -> None:
        """Lightly wire destiny and relationship-evolution engines after chapter events."""
        events_for_engines = [
            ev.to_dict() if hasattr(ev, "to_dict") and callable(ev.to_dict) else ev
            for ev in (events or [])
        ]
        try:
            from ..character.character_destiny import CharacterDestinyPlanner
            destiny = CharacterDestinyPlanner()
            for name in (character_names or [])[:5]:
                destiny.get_or_create_destiny(name, tier="B", name=name)
                fork = destiny.evaluate_fork(name, int(chapter_id) if chapter_id else 0, events_for_engines)
                if fork:
                    _logger.info(f"Destiny fork: {name} {fork.get('trigger')}")
            self.orch._save_engine_artifact(
                "character_destiny",
                {"destinies": destiny.get_destiny_summary()},
                chapter_id=int(chapter_id) if chapter_id else None,
                summary=f"{len(character_names or [])} character destinies",
            )
        except Exception as e:
            _logger.error(f"Destiny planner failed (non-fatal): {e}")
        try:
            from ..character.relationship_evolution import RelationshipEvolutionEngine
            eng = RelationshipEvolutionEngine()
            evolution_results = []
            rel_values = relationships.values() if isinstance(relationships, dict) else (relationships or [])
            for rel in list(rel_values)[:5]:
                src = getattr(rel, "source_id", "") or getattr(rel, "source", "")
                tgt = getattr(rel, "target_id", "") or getattr(rel, "target", "")
                dims = getattr(rel, "dimensions", None) or {}
                if isinstance(rel, dict):
                    src = rel.get("source_id") or rel.get("source") or src
                    tgt = rel.get("target_id") or rel.get("target") or tgt
                    dims = rel.get("dimensions", dims)
                if src and tgt:
                    result = eng.evaluate_evolution(src, tgt, dims or {}, int(chapter_id) if chapter_id else 0, events_for_engines)
                    evolution_results.append({"source": src, "target": tgt, "result": result})
                    if result.get("evolved"):
                        _logger.info(f"Relationship evolved: {src}->{tgt} {result.get('new_stage')}")
            self.orch._save_engine_artifact(
                "relationship_evolution",
                {"results": evolution_results, "trajectories": eng.to_dict()},
                chapter_id=int(chapter_id) if chapter_id else None,
                summary=f"{len(evolution_results)} relationship evaluations",
            )
        except Exception as e:
            _logger.error(f"RelationshipEvolution failed (non-fatal): {e}")

    # ═══════════════════════════════════════════════════════════════
    # _task_write_chapter — thin orchestrator calling pipeline methods
    # ═══════════════════════════════════════════════════════════════

    async def _task_write_chapter(self, user_input: str, context: Dict[str, Any], previous_results: Dict[str, Any]) -> Dict[str, Any]:
        """章节写作主入口：委托给 ChapterPipelineExecutor。"""
        from ..chapter_pipeline import ChapterPipelineContext

        context = dict(context or {})
        # V1/GoalRunner 路径没有 SmartLoop 的大纲注入：不绑定具体大纲条目时，
        # 模型只能从整包大纲猜「下一章」，会写偏或复写前章（test11 第3章根因）。
        if not context.get("chapter_outline"):
            from ..task.smart_loop_outline import bind_chapter_outline

            chapter_no = (
                parse_explicit_chapter_number(user_input)
                or _safe_chapter_no(context.get("chapter_id"))
                or _safe_chapter_no(context.get("chapter_index"))
                or _safe_chapter_no(context.get("next_chapter_id"))
            )
            if chapter_no:
                bind_chapter_outline(context, chapter_no)
        await self.orch._shared_service._aensure_chapter_plan_before_write(context)
        pipeline_context = ChapterPipelineContext(
            work_id=self.orch.work_id,
            user_message=user_input,
            model_config=self.orch.model_config,
            raw_context=context,
            previous_results=previous_results or {},
        )
        return await self.orch.chapter_pipeline.execute(pipeline_context)
