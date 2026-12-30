"""
Runtime Loop - Phase 1 MVP.
Persistent Observe→Think→Plan→Act→Reflect loop.
The new main entry point for story operations in the Narrative OS architecture.

Replaces the single-pass intent-driven pipeline with a stateful, cyclical
process where world state drives narrative generation.
"""

import json
from typing import Dict, List, Optional, Any, Callable
from datetime import datetime
from dataclasses import dataclass, field
from ..core.logger import get_logger as _get_logger
_logger = _get_logger("task.runtime_loop")



# ============================================================
# Data Classes
# ============================================================

@dataclass
class LoopState:
    """Current state of the runtime loop."""
    work_id: str
    phase: str = "idle"          # idle, observe, think, plan, act, reflect
    iteration: int = 0
    started_at: str = ""
    last_phase_change: str = ""
    is_paused: bool = False
    auto_mode: bool = False
    metadata: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict:
        return {
            "work_id": self.work_id, "phase": self.phase,
            "iteration": self.iteration, "started_at": self.started_at,
            "last_phase_change": self.last_phase_change,
            "is_paused": self.is_paused, "auto_mode": self.auto_mode,
        }


@dataclass
class Observation:
    """Result of the Observe phase."""
    work_id: str
    world_summary: str
    character_states: List[dict]
    active_plot_arcs: List[dict]
    pending_events: List[dict]
    recent_chapters: List[dict]
    user_input: Optional[str] = None
    current_tension: int = 50
    chapter_count: int = 0
    memory_context: Dict[str, Any] = field(default_factory=dict)
    active_goals: List[Dict] = field(default_factory=list)
    active_conflicts: List[Dict] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "work_id": self.work_id,
            "world_summary_preview": self.world_summary[:200],
            "character_count": len(self.character_states),
            "active_arcs": len(self.active_plot_arcs),
            "pending_events": len(self.pending_events),
            "recent_chapters": len(self.recent_chapters),
            "current_tension": self.current_tension,
            "chapter_count": self.chapter_count,
        }


@dataclass
class StoryAnalysis:
    """Result of the Think phase."""
    situation_description: str
    story_needs: List[str]           # e.g., "raise tension", "develop character"
    tension_assessment: dict
    character_focus: List[str]       # which characters need attention
    suggested_direction: str
    risks: List[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "situation": self.situation_description[:200],
            "needs": self.story_needs,
            "tension": self.tension_assessment,
            "focus_characters": self.character_focus,
            "direction": self.suggested_direction[:200],
            "risks": self.risks,
        }


@dataclass
class ActionPlan:
    """Result of the Plan phase."""
    action_type: str                 # write_chapter, develop_character, advance_plot, etc.
    description: str
    target_arc_id: Optional[str] = None
    target_character_ids: List[str] = field(default_factory=list)
    expected_tension_change: int = 0
    beats: List[dict] = field(default_factory=list)
    context: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict:
        return {
            "action_type": self.action_type,
            "description": self.description[:200],
            "target_arc_id": self.target_arc_id,
            "target_characters": self.target_character_ids,
            "tension_change": self.expected_tension_change,
            "beat_count": len(self.beats),
        }


@dataclass
class ActionResult:
    """Result of the Act phase."""
    success: bool
    phase_completed: str = "act"
    output_text: str = ""
    output_summary: str = ""
    output_json: Optional[dict] = None
    new_events: List[dict] = field(default_factory=list)
    state_changes: dict = field(default_factory=dict)
    tokens_used: int = 0
    error: Optional[str] = None

    def to_dict(self) -> dict:
        return {
            "success": self.success,
            "phase_completed": self.phase_completed,
            "output_text_preview": self.output_text[:200] if self.output_text else "",
            "output_summary": self.output_summary[:200],
            "new_events": len(self.new_events),
            "state_changes": self.state_changes,
            "tokens_used": self.tokens_used,
            "error": self.error,
        }


@dataclass
class Reflection:
    """Result of the Reflect phase."""
    key_events_summary: str
    character_developments: List[str]
    plot_progress: str
    consistency_issues: List[str] = field(default_factory=list)
    next_suggestions: List[str] = field(default_factory=list)
    generated_at: str = ""

    def to_dict(self) -> dict:
        return {
            "events_summary": self.key_events_summary[:200],
            "character_developments": self.character_developments,
            "plot_progress": self.plot_progress,
            "consistency_issues": len(self.consistency_issues),
            "next_suggestions": self.next_suggestions,
        }


# ============================================================
# Narrative Runtime Loop
# ============================================================

class NarrativeRuntimeLoop:
    """
    Persistent Observe→Think→Plan→Act→Reflect loop.
    Each tick() executes one full cycle.

    Phases:
    - Observe: Gather world state, character states, recent events
    - Think: Analyze situation, identify story needs (LLM)
    - Plan: Generate/select next narrative action (LLM)
    - Act: Execute the plan (generate text, advance state)
    - Reflect: Consolidate memories, update world state, check consistency
    """

    VALID_PHASES = ("idle", "observe", "think", "plan", "act", "reflect")

    def __init__(self, work_id: str, model_config: dict,
                 db, memory_mgr, planner, context_engine,
                 writer_agent=None, llm_fn=None):
        """
        Args:
            work_id: current work ID
            model_config: dict with provider, api_key, base_url, model, proxy
            db: WorldStateDB instance
            memory_mgr: CharacterMemoryManager instance
            planner: HierarchicalPlanner instance
            context_engine: NarrativeContextEngine instance
            writer_agent: WriterAgent instance (optional, for text generation)
            llm_fn: callable(system, user) -> str for LLM calls
        """
        self.work_id = work_id
        self.model_config = model_config
        self.db = db
        self.memory_mgr = memory_mgr
        self.planner = planner
        self.context_engine = context_engine
        self.writer_agent = writer_agent
        self.llm_fn = llm_fn

        self._state = LoopState(work_id=work_id, started_at=datetime.now().isoformat())
        self._phase_history: List[dict] = []
        self._last_observation: Optional[Observation] = None
        self._last_analysis: Optional[StoryAnalysis] = None
        self._last_plan: Optional[ActionPlan] = None
        self._last_result: Optional[ActionResult] = None
        self._last_reflection: Optional[Reflection] = None

        # Phase hooks (callbacks)
        self._hooks: Dict[str, List[Callable]] = {p: [] for p in self.VALID_PHASES}

    # ================================================================
    # Main entry point
    # ================================================================

    async def tick(self, user_input: Optional[str] = None,
                   auto_mode: bool = False) -> dict:
        """
        Execute one full Observe→Think→Plan→Act→Reflect cycle.

        Returns a combined result dict with all phase outputs.
        """
        self._state.auto_mode = auto_mode
        self._state.iteration += 1

        results: Dict[str, Any] = {
            "work_id": self.work_id,
            "iteration": self._state.iteration,
            "timestamp": datetime.now().isoformat(),
        }

        try:
            # Phase 1: Observe
            self._transition_to("observe")
            observation = await self.observe(user_input)
            self._last_observation = observation
            results["observation"] = observation.to_dict()

            # Phase 2: Think (skip if no LLM)
            self._transition_to("think")
            analysis = await self.think(observation)
            self._last_analysis = analysis
            results["analysis"] = analysis.to_dict()

            # Phase 3: Plan
            self._transition_to("plan")
            action_plan = await self.plan(observation, analysis)
            self._last_plan = action_plan
            results["action_plan"] = action_plan.to_dict()

            # Phase 4: Act
            self._transition_to("act")
            action_result = await self.act(action_plan)
            self._last_result = action_result
            results["result"] = action_result.to_dict()

            # Phase 5: Reflect
            self._transition_to("reflect")
            reflection = await self.reflect(action_result)
            self._last_reflection = reflection
            results["reflection"] = reflection.to_dict()

            results["success"] = True

        except Exception as e:
            results["success"] = False
            results["error"] = str(e)
            _logger.error(f"Cycle failed at phase '{self._state.phase}': {e}")

        self._transition_to("idle")
        results["phase"] = "idle"
        return results

    # ================================================================
    # Individual phases (callable independently)
    # ================================================================

    async def observe(self, user_input: Optional[str] = None) -> Observation:
        """Gather current state from all sources."""
        summary = self.db.get_world_summary(self.work_id)

        # Character states
        char_states = self.db.get_active_characters(self.work_id)

        # Plot arcs
        arcs = self.planner.get_active_arcs(self.work_id) if self.planner else []

        # Events
        pending = self.db.get_pending_events(self.work_id)
        pending_dicts = [e.to_dict() for e in pending]

        # Recent chapters
        chapters = self.db.get_recent_chapters(self.work_id, n=3)

        # Tension from story state
        tension = 50
        if chapters:
            tension = chapters[0].get("tension_after", tension)

        # Memory context
        mem_ctx = {}
        if self.memory_mgr and user_input:
            chars = [cs.get("character_id", "") for cs in char_states[:5] if cs.get("character_id")]
            for name in chars:
                ctx = self.memory_mgr.get_character_context(name, query=user_input)
                if ctx:
                    mem_ctx[name] = ctx

        # Goals and conflicts from orchestrator integration
        goals_list: List[Dict] = []
        conflicts_list: List[Dict] = []
        try:
            from ..character.character_goals import GoalManager
            from ..conflict_engine import ConflictManager
        except ImportError:
            pass

        return Observation(
            work_id=self.work_id,
            world_summary=json.dumps(summary, ensure_ascii=False),
            character_states=char_states,
            active_plot_arcs=arcs,
            pending_events=pending_dicts,
            recent_chapters=chapters,
            user_input=user_input,
            current_tension=tension,
            chapter_count=self.db.get_chapter_count(self.work_id),
            memory_context=mem_ctx,
            active_goals=goals_list,
            active_conflicts=conflicts_list,
        )

    async def think(self, observation: Observation) -> StoryAnalysis:
        """Analyze the current situation and identify story needs."""
        if not self.llm_fn:
            return self._default_analysis(observation)

        obs_text = self._format_observation(observation)
        goals_text = self._format_goals_and_conflicts(observation)
        system = "你是故事分析师。分析当前故事状态，判断最需要什么。考虑角色目标和冲突状态。"
        user = f"""当前故事状态：
{obs_text}

{goals_text}

用户请求：{observation.user_input or '自动续写'}

请分析：
1. 当前故事处于什么状态（1句话）
2. 故事最需要什么（列表，如：提升张力、发展角色、推进剧情、揭露信息、推进目标、解决冲突等）
3. 当前张力评估（当前值{observation.current_tension}，趋势、建议）
4. 应该关注哪些角色（角色名列表）
5. 建议的故事方向（1-2句话，考虑角色目标推进和冲突升级）
6. 需要注意的风险（可选）
只返回 JSON，不要其他内容：
{{"situation": "...", "needs": [...], "tension_assessment": {{...}}, "character_focus": [...], "direction": "...", "risks": [...]}}"""

        try:
            response = self.llm_fn(system, user)
            data = self._extract_json(response)
            if data:
                return StoryAnalysis(
                    situation_description=data.get("situation", ""),
                    story_needs=data.get("needs", ["write_chapter"]),
                    tension_assessment=data.get("tension_assessment", {}),
                    character_focus=data.get("character_focus", []),
                    suggested_direction=data.get("direction", ""),
                    risks=data.get("risks", []),
                )
        except Exception as e:
            _logger.error(f"Think phase LLM failed: {e}")

        return self._default_analysis(observation)

    async def plan(self, observation: Observation,
                   analysis: StoryAnalysis) -> ActionPlan:
        """Generate or select the next narrative action."""
        # Determine action type from analysis
        needs = analysis.story_needs
        action_type = "write_chapter"  # default

        if "develop_character" in needs or "角色发展" in str(needs):
            action_type = "develop_character"
        elif "advance_plot" in needs or "推进剧情" in str(needs):
            action_type = "advance_plot"
        elif "reveal" in str(needs) or "揭露" in str(needs):
            action_type = "reveal_information"
        elif "resolve" in str(needs) or "解决" in str(needs):
            action_type = "resolve_conflict"

        # Get beats from planner
        beats = []
        target_arc_id = None
        if self.planner:
            next_arc = self.planner.recommend_next_arc(self.work_id)
            if next_arc:
                target_arc_id = next_arc["id"]
                scene_beats = self.planner.plan_scene_beats(target_arc_id)
                beats = [b.to_dict() for b in scene_beats]

        # Build context for LLM plan generation
        description = analysis.suggested_direction or "继续写下一章"
        if analysis.character_focus:
            description += f"\n聚焦角色: {', '.join(analysis.character_focus)}"

        # If we have LLM, refine the plan
        if self.llm_fn and observation.user_input:
            obs_text = self._format_observation(observation)
            system = "你是故事策划师。基于当前状态和用户请求，制定一个具体的写作计划。"
            user = f"""当前状态：
{obs_text}

分析结果：{json.dumps(analysis.to_dict(), ensure_ascii=False)}
用户请求：{observation.user_input}

请制定一个写作计划，包括：
1. 行动类型（write_chapter/develop_character/advance_plot）
2. 具体描述（2-3句话）
3. 预期张力变化（-10到+10）
4. 场景节拍提示（可选）
只返回 JSON。"""

            try:
                response = self.llm_fn(system, user)
                data = self._extract_json(response)
                if data:
                    action_type = data.get("action_type", action_type)
                    description = data.get("description", description)
            except Exception as e:
                _logger.error(f"Plan phase LLM failed: {e}")

        return ActionPlan(
            action_type=action_type,
            description=description,
            target_arc_id=target_arc_id,
            target_character_ids=analysis.character_focus,
            expected_tension_change=analysis.tension_assessment.get("suggested_change", 0),
            beats=beats,
            context={"observation": observation.to_dict(), "analysis": analysis.to_dict()},
        )

    async def act(self, plan: ActionPlan) -> ActionResult:
        """Execute the plan — generate text, advance state."""
        if not self.writer_agent:
            return ActionResult(
                success=False, error="No WriterAgent configured",
                phase_completed="act",
            )

        try:
            # Build optimized context
            focus_chars = plan.target_character_ids
            if self.context_engine:
                optimized = self.context_engine.build_for_chapter_writing(
                    work_id=self.work_id,
                    chapter_plan={"title": plan.description, "description": plan.description},
                    user_request=plan.description,
                )
                context_text = optimized.to_prompt_string()
            else:
                context_text = ""

            # Generate using WriterAgent
            result = await self.writer_agent.write(
                context=context_text,
                genre=self._get_work_genre(),
                word_count_range=(600, 1200),
                chapter_title="",
            )

            output_text = ""
            output_summary = ""
            output_json = None

            if isinstance(result, dict):
                output_text = result.get("content", result.get("text", str(result)))
                output_summary = result.get("summary", "")
                output_json = result
            elif isinstance(result, str):
                output_text = result
            else:
                output_text = str(result)

            # Update chapter record
            chapter_count = self.db.get_chapter_count(self.work_id)
            tension_before = 50
            if self._last_observation is not None:
                tension_before = self._last_observation.current_tension
            tension_after = max(0, min(100, tension_before + plan.expected_tension_change))
            # upsert 而非纯 INSERT：order 由 chapter_count + 1 推出，删过章或
            # count 读到旧值就会重算出已存在的槽位，纯 INSERT 会留下重复行。
            self.db.upsert_chapter_record(
                work_id=self.work_id,
                title=f"第{chapter_count + 1}章",
                arc_id=plan.target_arc_id,
                summary=output_summary[:500] if output_summary else output_text[:200],
                content_preview=output_text[:500],
                word_count=len(output_text),
                tension_before=tension_before,
                tension_after=tension_after,
                chapter_order=chapter_count + 1,
            )

            return ActionResult(
                success=True,
                output_text=output_text,
                output_summary=output_summary,
                output_json=output_json,
                state_changes={"chapter_written": True},
                tokens_used=len(output_text),
            )

        except Exception as e:
            return ActionResult(
                success=False, error=str(e),
                phase_completed="act",
            )

    async def reflect(self, result: ActionResult) -> Reflection:
        """Consolidate memories, update state, check consistency."""
        char_developments: List[str] = []
        consistency_issues: List[str] = []
        next_suggestions: List[str] = []

        if result.success:
            # Consolidate short-term memories into episodic/semantic
            if self.memory_mgr:
                stats = self.memory_mgr.consolidate()
                if stats.get("episodic_stored", 0) > 0:
                    char_developments.append(
                        f"记忆整合: {stats['episodic_stored']}条情景记忆, "
                        f"{stats['semantic_stored']}条语义记忆"
                    )

            # Generate reflections for active characters
            if self.memory_mgr and self._last_plan:
                chars = self._last_plan.target_character_ids
                if chars:
                    try:
                        reflections = self.memory_mgr.reflect_all(chars)
                        for r in reflections:
                            char_developments.append(f"{r.character_id}: {r.content[:100]}")
                    except Exception as e:
                        _logger.error(f"Reflection generation failed: {e}")

            # Update arc status
            if self._last_plan and self._last_plan.target_arc_id:
                try:
                    self.planner.update_arc_status(
                        self._last_plan.target_arc_id, "completed"
                    )
                except Exception:
                    pass

            # Check consistency (basic)
            if len(result.output_text) > 100:
                if self._check_basic_consistency(result.output_text):
                    consistency_issues.append("内容长度正常")
                else:
                    consistency_issues.append("内容可能过短")

            # Suggest next
            if self.planner:
                next_arc = self.planner.recommend_next_arc(self.work_id)
                if next_arc:
                    next_suggestions.append(f"建议继续: {next_arc['title']}")

            # Check conflict escalation triggers
            try:
                from ..conflict_engine import ConflictManager
                from ..character.character_goals import GoalManager
            except ImportError:
                pass

        return Reflection(
            key_events_summary=result.output_summary[:500] if result.output_summary else result.output_text[:200],
            character_developments=char_developments,
            plot_progress=f"已完成{self.db.get_chapter_count(self.work_id)}章",
            consistency_issues=consistency_issues,
            next_suggestions=next_suggestions,
            generated_at=datetime.now().isoformat(),
        )

    # ================================================================
    # State management
    # ================================================================

    def get_state(self) -> LoopState:
        return self._state

    def pause(self) -> None:
        self._state.is_paused = True
        _logger.info(f"Paused at phase: {self._state.phase}")

    def resume(self) -> None:
        self._state.is_paused = False
        _logger.info(f"Resumed from phase: {self._state.phase}")

    def reset(self, work_id: Optional[str] = None) -> None:
        if work_id:
            self.work_id = work_id
        self._state = LoopState(work_id=self.work_id, started_at=datetime.now().isoformat())
        self._phase_history.clear()
        self._last_observation = None
        self._last_analysis = None
        self._last_plan = None
        self._last_result = None
        self._last_reflection = None

    # ================================================================
    # Auto mode
    # ================================================================

    async def run_auto(self, steps: int = 1) -> List[ActionResult]:
        """Run multiple ticks in auto mode."""
        results = []
        for i in range(steps):
            if self._state.is_paused:
                break
            _logger.info(f"Auto step {i + 1}/{steps}")
            tick_result = await self.tick(auto_mode=True)
            if not tick_result.get("success"):
                break
            if self._last_result:
                results.append(self._last_result)
        return results

    # ================================================================
    # Integration hooks
    # ================================================================

    def on_phase_change(self, phase: str, callback: Callable) -> None:
        """Register a callback for phase transitions."""
        if phase in self._hooks:
            self._hooks[phase].append(callback)

    def get_phase_history(self, n: int = 10) -> List[dict]:
        return self._phase_history[-n:] if len(self._phase_history) > n else list(self._phase_history)

    # ================================================================
    # Internal helpers
    # ================================================================

    def _transition_to(self, new_phase: str) -> None:
        old_phase = self._state.phase
        self._state.phase = new_phase
        self._state.last_phase_change = datetime.now().isoformat()
        self._phase_history.append({
            "from": old_phase, "to": new_phase,
            "at": self._state.last_phase_change,
            "iteration": self._state.iteration,
        })
        for hook in self._hooks.get(new_phase, []):
            try:
                hook(old_phase, new_phase)
            except Exception:
                pass

    def _format_observation(self, obs: Observation) -> str:
        chars = "\n".join(
            f"- {cs.get('character_id', '')}: {cs.get('emotional_state', '')} @ {cs.get('location', '')}"
            for cs in obs.character_states[:10]
        )
        chapters = "\n".join(
            f"- {ch.get('title', '')}: {ch.get('summary', '')[:200]}"
            for ch in obs.recent_chapters
        )
        return f"""世界摘要: {obs.world_summary[:500]}
角色状态:
{chars or '无'}
最近章节:
{chapters or '无'}
当前张力: {obs.current_tension}/100
章节数: {obs.chapter_count}
待处理事件: {len(obs.pending_events)}"""

    def _format_goals_and_conflicts(self, obs: Observation) -> str:
        parts = []
        if obs.active_goals:
            parts.append("【活跃角色目标】")
            for g in obs.active_goals[:10]:
                parts.append(
                    f"- [{g.get('character_id', '')}] {g.get('title', '')} "
                    f"({g.get('progress', 0) * 100:.0f}%) [{g.get('status', '')}]"
                )
        if obs.active_conflicts:
            parts.append("【活跃冲突】")
            for c in obs.active_conflicts[:5]:
                parts.append(
                    f"- {c.get('title', '')} [{c.get('status', '')}] "
                    f"升级: {c.get('escalation_level', 0)}/10 "
                    f"参与者: {', '.join(c.get('participant_ids', []))}"
                )
        return "\n".join(parts)

    def _default_analysis(self, obs: Observation) -> StoryAnalysis:
        chars = [cs.get("character_id", "") for cs in obs.character_states[:3]]
        return StoryAnalysis(
            situation_description=f"当前已写{obs.chapter_count}章, 张力{obs.current_tension}",
            story_needs=["write_chapter"],
            tension_assessment={"current": obs.current_tension, "trend": "stable", "suggested_change": 0},
            character_focus=chars,
            suggested_direction="继续写下一章",
        )

    def _get_work_genre(self) -> str:
        work = self.db.get_work(self.work_id)
        return work.get("genre", "其他") if work else "其他"

    def _extract_json(self, text: str) -> Optional[dict]:
        from ..core.json_utils import extract_json
        return extract_json(text)

    def _check_basic_consistency(self, text: str) -> bool:
        return len(text.strip()) > 50


